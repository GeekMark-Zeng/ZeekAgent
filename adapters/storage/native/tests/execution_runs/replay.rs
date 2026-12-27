use super::*;

fn retry(svc: &Fixture<'_>, source: &Value) -> Call {
    let mut cmd = svc.command("retryTurn");
    cmd.path.insert(
        "turn_id".into(),
        source["run"]["turn_id"].as_str().unwrap().to_string(),
    );
    cmd.body = json!({"retry_of_run_id":source["run"]["run_id"]});
    cmd
}

async fn stop(svc: &Fixture<'_>, source: &Value) -> Result<Value> {
    let initial = svc
        .get_run(source["run"]["run_id"].as_str().unwrap())
        .await?;
    let req = svc.command_for(&initial, "cancelRun", json!({"reason":"Stop now"}));
    svc.post(req, "cancel").await?;
    svc.get_run(initial["id"].as_str().unwrap()).await
}

#[tokio::test]
async fn retry_reuses_one_original_turn_with_a_new_run_and_no_duplicate_prompt() {
    setup(async |svc| {
        let first = svc.start("Retry this", None, true).await?;
        let original = stop(svc, &first).await?;
        let retry = svc.post(retry(svc, &first), "retry").await?.body;
        assert_ne!(retry["run_id"], original["id"]);
        assert_eq!(retry["turn_id"], original["turn_id"]);
        let lease = svc.lease().await?;
        assert_eq!(lease.run["retry_of_run_id"], original["id"]);
        assert_eq!(
            lease.configuration["verification_policy"]["strategy"],
            "goal"
        );
        assert_eq!(lease.run["development_id"], original["development_id"]);
        assert_eq!(lease.run["pending_approval_ids"], json!([]));
        svc.write(move |db, _| {
            let counts: (i64, i64, i64) = db.query_row(
                "SELECT (SELECT count(*) FROM zeek_turns),
               (SELECT count(*) FROM zeek_messages),(SELECT count(*) FROM zeek_runs)",
                [],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )?;
            assert_eq!(counts, (1, 1, 2));
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn retry_never_takes_another_turn_or_supersedes_live_work() {
    setup(async |svc| {
        let first = svc.start("Busy", None, false).await?;
        let second = svc.start("Other", None, false).await?;
        assert_eq!(
            svc.post(retry(svc, &first), "busy")
                .await
                .unwrap_err()
                .status,
            409
        );
        let mut other = retry(svc, &first);
        other.body["retry_of_run_id"] = second["run"]["run_id"].clone();
        assert_eq!(svc.post(other, "other").await.unwrap_err().status, 422);
        Ok(())
    })
    .await
}

use zeekagent_runtime::Cursor;
use zeekagent_storage::execution::{AttemptSpec, InvocationSpec};

async fn recorded(svc: &Fixture<'_>, workspace: Option<&str>) -> Result<(Value, Value)> {
    svc.start("Replay this", workspace, false).await?;
    if workspace.is_some() {
        let (job, target) = copies::capture(svc).await?;
        copies::close(svc, job, copies::empty(svc, target).await?).await?;
    }
    let lease = svc.lease().await?;
    let current = lease.clone();
    let saved = svc
        .write(move |db, req| {
            let called = execution::begin_invocation(
                db,
                req,
                &current,
                &InvocationSpec::main("historical", "fixture/model"),
            )?;
            let actor = called.snapshot["id"].as_str().unwrap();
            let cursor = Cursor::start(&current.run_id, current.generation, actor, false).unwrap();
            let mut retained = None;
            for (key, text) in [("early", "Before checkpoint"), ("late", "After checkpoint")] {
                let created = execution::begin_attempt(
                    db,
                    req,
                    &current,
                    &AttemptSpec::model(actor, key, "fixture/model"),
                )?;
                let attempt = created.snapshot["id"].as_str().unwrap();
                execution::complete_assistant(db, req, &current, attempt, text, "", &[])?;
                execution::finish_attempt(db, req, &current, attempt, "succeeded", None, None)?;
                let record =
                    execution::save_checkpoint(db, req, &current, cursor.checkpoint().unwrap())?;
                if key == "early" {
                    retained = Some(record);
                }
            }
            execution::finish_invocation(
                db,
                req,
                &current,
                actor,
                "succeeded",
                Some("After checkpoint"),
                None,
            )?;
            execution::record_disposition(
                db,
                req,
                &current,
                "not_required",
                "intent:chat",
                json!({"kind":"question"}),
            )?;
            Ok(retained.unwrap())
        })
        .await?;
    let ended = svc.apply(&lease, finish(Outcome::Succeeded)).await?;
    Ok((ended, saved))
}

async fn call_history(
    svc: &Fixture<'_>,
    run: &Value,
    record: &Value,
    operation: &str,
    token: &str,
    preview: Option<&Value>,
) -> Result<Value> {
    let mut req = svc.command_for(
        run,
        operation,
        json!({"checkpoint_ref":record["reference"]}),
    );
    if let Some(item) = preview {
        req.body["preview_id"] = item["id"].clone();
        req.body["action"] = json!("replay");
        req.body["impact_digest"] = item["impact_digest"].clone();
    } else {
        req.body.as_object_mut().unwrap().remove("expected_version");
    }
    let key = RequestKey::new(
        "POST",
        &format!("/api/v1/runs/{}/{}", run["id"].as_str().unwrap(), operation),
        token,
        &req,
    )?;
    Ok(execution::replay_request(svc.store, req, key).await?.body)
}

async fn reviewed(svc: &Fixture<'_>, workspace: Option<&str>) -> Result<(Lease, Value)> {
    let (source, snapshot) = recorded(svc, workspace).await?;
    let preview = call_history(svc, &source, &snapshot, "previewResume", "preview", None).await?;
    let result = call_history(
        svc,
        &source,
        &snapshot,
        "resumeRun",
        "publish",
        Some(&preview),
    )
    .await?;
    assert_eq!(
        call_history(
            svc,
            &source,
            &snapshot,
            "resumeRun",
            "publish",
            Some(&preview)
        )
        .await?,
        result
    );
    let lease = svc.lease().await?;
    assert_eq!(lease.run["origin_run_id"], source["id"]);
    assert_ne!(lease.run["turn_id"], source["turn_id"]);
    assert_ne!(lease.run["thread_id"], source["thread_id"]);
    assert_eq!(lease.run["pending_approval_ids"], json!([]));
    Ok((lease, snapshot))
}

#[tokio::test]
async fn the_projected_input_ends_at_the_selected_boundary() {
    setup(async |svc| {
        use zeekagent_context::{State, Window};
        use zeekagent_storage::inference::{context, run};
        let (lease, checkpoint) = reviewed(svc, None).await?;
        let owner = lease.clone();
        let actor = svc
            .write(move |db, req| {
                let start = execution::begin_invocation(
                    db,
                    req,
                    &owner,
                    &InvocationSpec::main("new", "fixture/model"),
                )?;
                let id = start.snapshot["id"].as_str().unwrap().to_string();
                let source = execution::replay_source(db, req, &owner)?.unwrap();
                assert_eq!(source, checkpoint);
                let cursor = Cursor::replay(
                    &source,
                    &owner.run_id,
                    owner.generation,
                    &id,
                    zeekagent_runtime::ReviewPolicy::Adaptive,
                )
                .unwrap();
                assert_eq!(cursor.calls_remaining(), 0);
                Ok(id)
            })
            .await?;
        let projected = context::working_view(
            svc.store,
            std::sync::Arc::new(lease.clone()),
            &actor,
            State::default(),
        )
        .await?;
        let binding = svc
            .store
            .read(move |db| run::run_binding(db, &lease))
            .await?;
        let window = Window::for_model(binding.model().unwrap(), 0, true).unwrap();
        let messages = projected.view.project(window).unwrap().messages;
        let wire = zeekagent_models::payload::prepare(
            &binding,
            &zeekagent_models::ModelRequest::chat(messages),
        )
        .unwrap();
        let body = wire.body().to_string();
        assert!(body.contains("Before checkpoint"));
        assert!(!body.contains("After checkpoint"));
        assert_eq!(body.matches("Replay this").count(), 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_renamed_replay_reference_cannot_admit_future_messages() {
    setup(async |svc| {
        let (owner, _) = reviewed(svc, None).await?;
        svc.write(move |db, req| {
            db.execute("UPDATE zeek_replay_sources SET digest='tampered'", [])?;
            assert_eq!(
                execution::replay_source(db, req, &owner)
                    .unwrap_err()
                    .status,
                409
            );
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn permission_changes_invalidate_an_already_reviewed_checkpoint() {
    setup(async |svc| {
        let (source, checkpoint) = recorded(svc, None).await?;
        let preview =
            call_history(svc, &source, &checkpoint, "previewResume", "snapshot", None).await?;
        svc.write(|db, _| {
            db.execute(
                "UPDATE zeek_sessions SET permission_level='workspace_readonly',version=version+1",
                [],
            )?;
            Ok(())
        })
        .await?;
        let err = call_history(
            svc,
            &source,
            &checkpoint,
            "resumeRun",
            "consent",
            Some(&preview),
        )
        .await
        .unwrap_err();
        assert_eq!(err.status, 409);
        assert!(svc.take(1).await?.is_none());
        Ok(())
    })
    .await
}

#[cfg(windows)]
#[tokio::test]
async fn historical_comparison_never_rewinds_an_explicitly_changed_directory() {
    setup(async |svc| {
        let root = svc.projects.join("Replay");
        std::fs::create_dir(&root).unwrap();
        let mut create = svc.command("createWorkspace");
        create.body = json!({"root_path":root});
        let workspace = svc.post(create, "workspace").await?.body;
        let (source, snapshot) = recorded(svc, workspace["id"].as_str()).await?;
        let path = root.join("kept.md");
        std::fs::write(&path, "first").unwrap();
        let preview =
            call_history(svc, &source, &snapshot, "previewResume", "preview", None).await?;
        assert_eq!(preview["changed_paths"], json!(["kept.md"]));
        assert_eq!(preview["comparison_kind"], "copy_baseline");
        std::fs::write(&path, "changed").unwrap();
        let blocked = call_history(
            svc,
            &source,
            &snapshot,
            "resumeRun",
            "replay",
            Some(&preview),
        )
        .await
        .unwrap_err();
        assert_eq!(blocked.status, 409);
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "changed");
        assert!(svc.take(1).await?.is_none());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn retry_does_not_acquire_new_project_commands_or_relax_the_source_limit() {
    setup(async |svc| {
        svc.write(|db,_| {
            db.execute("UPDATE zeek_settings SET body=json_set(body,'$.pipeline.verification.max_repairs',0)",[])?;
            Ok(())
        }).await?;
        let first=svc.start("Keep the original checks",None,false).await?;
        stop(svc,&first).await?;
        svc.write(|db,_| {
            let checks=json!([{"name":"new_check","instructions":"Added after the original request.",
                "executor":"command","stage":"test","command":{"program":"node","argv":["--test"]}}]);
            db.execute("UPDATE zeek_settings SET body=json_set(body,'$.pipeline.verification.max_repairs',3,
                '$.pipeline.verification.checks',json(?))",[checks.to_string()])?;
            Ok(())
        }).await?;
        svc.post(retry(svc,&first),"retry").await?;
        let lease=svc.lease().await?;
        let prior=&lease.configuration["pipeline"]["verification"];
        assert_eq!(prior["checks"],json!([]));
        assert_eq!(prior["max_repairs"],0);
        assert!(lease.configuration.get("verification_templates").is_none());
        Ok(())
    }).await
}
