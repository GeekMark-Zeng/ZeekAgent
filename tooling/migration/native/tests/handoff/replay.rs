use super::*;
use serde_json::json;
use zeekagent_storage::{Call, RequestKey, execution};

async fn historical(case: &Case) -> (Store, Value, Value) {
    let meta = case.import();
    assert_eq!(meta["review"]["blockers"], json!([]));
    history::activate(&case.target, meta["review_sha256"].as_str().unwrap()).unwrap();
    let app = Store::open(case.target.clone()).await.unwrap();
    let run = app
        .read(|db| {
            let raw: String = db.query_row(
                "SELECT snapshot_json FROM zeek_runs WHERE status='succeeded'",
                [],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str::<Value>(&raw)?)
        })
        .await
        .unwrap();
    let list = ask(
        "listCheckpoints",
        run["session_id"].as_str().unwrap(),
        "session_id",
    );
    let item = app
        .read(move |db| Ok(execution::handle(db, &list)?.body["items"][0].clone()))
        .await
        .unwrap();
    assert_eq!(item["source_run_id"], run["id"]);
    (app, run, item)
}

async fn replay(
    app: &Store,
    run: &Value,
    item: &Value,
    preview: Option<&Value>,
) -> zeekagent_storage::Result<Value> {
    let op = if preview.is_some() {
        "resumeRun"
    } else {
        "previewResume"
    };
    let mut req = ask(op, run["id"].as_str().unwrap(), "run_id");
    req.version = run["version"].as_i64();
    req.body =
        json!({"checkpoint_ref":item["checkpoint_ref"],"expected_generation":run["generation"]});
    if let Some(preview) = preview {
        req.body["expected_version"] = run["version"].clone();
        req.body["preview_id"] = preview["id"].clone();
        req.body["action"] = json!("replay");
        req.body["impact_digest"] = preview["impact_digest"].clone();
    }
    let key = RequestKey::new("POST", op, "reviewed", &req)?;
    Ok(execution::replay_request(app, req, key).await?.body)
}

#[tokio::test]
async fn a_confirmed_legacy_checkpoint_is_available_for_a_new_explicit_preview() {
    let case = Case::build(true);
    let (db, _, record) = historical(&case).await;
    assert_eq!(record["recoverable"], true);
    assert!(record["reason"].is_null());
    db.shutdown().await.unwrap();
}

#[tokio::test]
async fn preview_of_a_retained_baseline_never_treats_profile_metadata_as_a_file_deletion() {
    let case = Case::boundary("metadata");
    let (db, run, item) = historical(&case).await;
    fs::write(case.source.join("project/extra.txt"), "public").unwrap();
    let summary = replay(&db, &run, &item, None)
        .await
        .expect("preview retained files");
    assert_eq!(summary["changed_paths"], json!(["extra.txt"]));
    assert!(!summary.to_string().contains("old-note.txt"));
    db.shutdown().await.unwrap();
}

#[tokio::test]
async fn reviewing_an_old_conversation_never_reissues_prior_work_or_inherits_a_worker() {
    let case = Case::build(true);
    let (db, run, item) = historical(&case).await;
    let summary = replay(&db, &run, &item, None)
        .await
        .expect("preview retained conversation");
    let result = replay(&db, &run, &item, Some(&summary))
        .await
        .expect("fresh owner");
    assert_ne!(result["run_id"], run["id"]);
    assert_eq!(
        result,
        replay(&db, &run, &item, Some(&summary)).await.unwrap()
    );
    let mut check = Call::new("claim");
    check.epoch = db.epoch().into();
    db.write(move |conn| {
        let job =
            execution::claim(conn, &check, "owner", execution::Limits::new(1))?.expect("new owner");
        assert_eq!(job.run_id, result["run_id"]);
        let original = execution::replay_source(conn, &check, &job)?.unwrap();
        assert_eq!(original["reference"], item["checkpoint_ref"]);
        assert_eq!(job.run["pending_approval_ids"], json!([]));
        assert_eq!(job.run["pending_input_ids"], json!([]));
        assert!(job.configuration["historical_boundary"]["approval_id"].is_null());
        assert_eq!(
            conn.query_row(
                "SELECT count(*) FROM zeek_operations WHERE run_id=?",
                [job.run_id],
                |row| row.get::<_, i64>(0)
            )?,
            0
        );
        Ok(())
    })
    .await
    .unwrap();
    db.shutdown().await.unwrap();
}

async fn retried(case: &Case) -> (Value, Value) {
    use zeekagent_storage::conversations;
    let (store, source, item) = historical(case).await;
    let preview = replay(&store, &source, &item, None).await.unwrap();
    let result = replay(&store, &source, &item, Some(&preview))
        .await
        .unwrap();
    let mut request = Call::new("worker");
    request.epoch = store.epoch().to_owned();
    let original = store
        .write(move |db| {
            let lease =
                execution::claim(db, &request, "first", execution::Limits::new(1))?.unwrap();
            assert_eq!(
                lease.configuration["permission_level"],
                "workspace_readonly"
            );
            execution::apply(
                db,
                &request,
                &lease,
                execution::Action::Finish {
                    outcome: execution::Outcome::Failed,
                    reason: Some("No external action.".into()),
                },
            )?;
            Ok(lease)
        })
        .await
        .unwrap();
    let session = original.session_id.clone();
    let version = store
        .read(move |db| {
            Ok(db.query_row(
                "SELECT version FROM zeek_sessions WHERE id=?",
                [session],
                |r| r.get::<_, i64>(0),
            )?)
        })
        .await
        .unwrap();
    let mut patch = ask("patchSession", &original.session_id, "session_id");
    patch.version = Some(version);
    patch.body = json!({"permission_level":"workspace_full"});
    let key = RequestKey::new("PATCH", "session", "set", &patch).unwrap();
    store
        .mutate(patch, key, conversations::prepare, conversations::handle)
        .await
        .unwrap();
    let mut retry = ask("retryTurn", &original.turn_id, "turn_id");
    retry.body = json!({"retry_of_run_id":result["run_id"]});
    let key = RequestKey::new("POST", "retryTurn", "retry", &retry).unwrap();
    store
        .mutate(retry, key, conversations::prepare, conversations::handle)
        .await
        .unwrap();
    let mut claim = Call::new("worker");
    claim.epoch = store.epoch().to_string();
    let next = store
        .write(move |db| execution::claim(db, &claim, "next", execution::Limits::new(1)))
        .await
        .unwrap()
        .unwrap();
    store.shutdown().await.unwrap();
    (original.configuration, next.configuration)
}

#[tokio::test]
async fn retry_of_an_unfinished_replay_preserves_the_effective_old_read_only_ceiling() {
    let (original, next) = retried(&Case::boundary("metadata")).await;
    assert_eq!(next["permission_level"], "workspace_readonly");
    assert_eq!(
        next["historical_boundary"]["allowed_tools"],
        original["historical_boundary"]["allowed_tools"]
    );
    assert!(next["historical_boundary"]["approval_id"].is_null());
    assert!(next["historical_boundary"]["actor"].is_null());
}

#[tokio::test]
async fn pre_harness_development_keeps_the_same_legacy_mode_on_retry() {
    let (first, next) = retried(&Case::boundary("pre-harness")).await;
    assert_eq!(
        first["harness"],
        json!({"mode":"standard","source":"default","version":1})
    );
    assert_eq!(next["harness"], first["harness"]);
}

#[tokio::test]
async fn legacy_replay_never_pins_a_later_message_from_the_same_millisecond() {
    use zeekagent_storage::conversations::{NewMessage, append_message};
    let case = Case::build(true);
    let (store, run, item) = historical(&case).await;
    let saved = item["saved_at"].as_str().unwrap();
    let utc = saved.trim_end_matches("+00:00").trim_end_matches('Z');
    let later = if utc.contains('.') {
        format!("{utc}1Z")
    } else {
        format!("{utc}.0000001Z")
    };
    let seen = saved.to_owned();
    let source = run.clone();
    let ids = store
        .write(move |db| {
            [seen, later]
                .map(|at| {
                    let mut req = Call::new("append");
                    req.now = at;
                    let record = append_message(
                        db,
                        &req,
                        NewMessage {
                            session_id: source["session_id"].as_str().unwrap(),
                            turn_id: source["turn_id"].as_str(),
                            invocation_id: None,
                            attempt_id: None,
                            role: "assistant",
                            agent_name: None,
                            status: "completed",
                            blocks: vec![json!({"type":"text","text":"Separate version."})],
                            source_ids: vec![],
                        },
                    )?;
                    Ok(record["id"].as_str().unwrap().to_owned())
                })
                .into_iter()
                .collect::<zeekagent_storage::Result<Vec<_>>>()
        })
        .await
        .unwrap();
    let summary = replay(&store, &run, &item, None).await.unwrap();
    let included = store
        .read(move |db| {
            let mut rows =
                db.prepare("SELECT message_id FROM zeek_replay_sources WHERE preview_id=?")?;
            let saved = rows
                .query_map([summary["id"].as_str()], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            Ok(ids.iter().map(|id| saved.contains(id)).collect::<Vec<_>>())
        })
        .await
        .unwrap();
    assert_eq!(included, [true, false]);
    store.shutdown().await.unwrap();
}

#[tokio::test]
async fn managed_legacy_replay_requires_the_reviewed_owner_and_a_new_grant() {
    let case = Case::boundary("managed");
    let (db, run, item) = historical(&case).await;
    let preview = replay(&db, &run, &item, None).await.unwrap();
    let accepted = replay(&db, &run, &item, Some(&preview))
        .await
        .expect("issued current grant");
    let mut check = Call::new("claim");
    check.epoch = db.epoch().into();
    db.write(move |conn| {
        let lease = execution::claim(conn, &check, "test", execution::Limits::new(1))?
            .expect("controlled continuation");
        assert_eq!(accepted["run_id"], lease.run_id);
        let before = &run["execution_limit"];
        let live = &lease.run["execution_limit"];
        assert_eq!(live["work_item_id"], before["work_item_id"]);
        assert_ne!(live["id"], before["id"]);
        assert_ne!(live["mandate_id"], before["mandate_id"]);
        assert_eq!(
            lease.configuration["permission_level"],
            "workspace_readonly"
        );
        assert_eq!(lease.run["pending_approval_ids"], json!([]));
        assert_eq!(
            lease.configuration["mandate"]["source_passages"]
                .as_array()
                .unwrap()
                .len(),
            1
        );
        assert_eq!(lease.configuration["mandate"]["id"], live["mandate_id"]);
        assert_eq!(
            execution::replay_source(conn, &check, &lease)?.unwrap()["reference"],
            item["checkpoint_ref"]
        );
        Ok(())
    })
    .await
    .unwrap();
    db.shutdown().await.unwrap();
}

#[tokio::test]
async fn managed_legacy_replay_rejects_a_task_still_marked_for_restore_review() {
    let case = Case::boundary("managed-open");
    let (app, run, record) = historical(&case).await;
    let preview = replay(&app, &run, &record, None).await.unwrap();
    let refusal = replay(&app, &run, &record, Some(&preview))
        .await
        .unwrap_err();
    assert_eq!(refusal.status, 409);
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn adopted_legacy_replay_retains_the_exact_coordinator_instruction_and_the_narrower_limit() {
    let case = Case::boundary("adopted");
    let (app, run, item) = historical(&case).await;
    let preview = replay(&app, &run, &item, None).await.unwrap();
    let result = replay(&app, &run, &item, Some(&preview))
        .await
        .expect("active reviewed adoption");
    let mut request = Call::new("claim");
    request.epoch = app.epoch().to_owned();
    app.write(move |db| {
        let lease = execution::claim(db, &request, "restored", execution::Limits::new(1))?.unwrap();
        assert_eq!(result["run_id"], lease.run_id);
        assert_ne!(
            run["execution_limit"]["id"],
            lease.run["execution_limit"]["id"]
        );
        assert_eq!(
            run["execution_limit"]["work_item_id"],
            lease.run["execution_limit"]["work_item_id"]
        );
        assert_eq!(
            lease.configuration["permission_level"],
            "workspace_readonly"
        );
        assert_eq!(
            lease.run["execution_limit"]["permission_level"],
            "workspace_readonly"
        );
        assert_eq!(
            lease.run["execution_limit"]["authorized_permission"],
            "workspace_readonly"
        );
        let input: String = db.query_row(
            "SELECT json_extract(input_json,'$.content_blocks') FROM zeek_turns WHERE id=?",
            [&lease.turn_id],
            |r| r.get(0),
        )?;
        let blocks: Value = serde_json::from_str(&input)?;
        let texts = blocks
            .as_array()
            .unwrap()
            .iter()
            .map(|b| b["text"].as_str().unwrap())
            .collect::<Vec<_>>();
        assert_eq!(
            texts,
            [
                "Check the current inventory.",
                "Review release.txt and cite its contents for acceptance."
            ]
        );
        Ok(())
    })
    .await
    .unwrap();
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_pre_adoption_checkpoint_cannot_receive_later_coordinator_authority() {
    let case = Case::boundary("adopted");
    let (app, run, _) = historical(&case).await;
    let private = app
        .read(|db| {
            let raw: String = db.query_row(
                "SELECT json_extract(snapshot_json,'$.reference') FROM zeek_run_checkpoints
                WHERE generation=1 ORDER BY created_at DESC LIMIT 1",
                [],
                |r| r.get(0),
            )?;
            Ok(json!({"checkpoint_ref": serde_json::from_str::<Value>(&raw)?}))
        })
        .await
        .unwrap();
    let preview = replay(&app, &run, &private, None).await.unwrap();
    let denied = replay(&app, &run, &private, Some(&preview))
        .await
        .unwrap_err();
    assert_eq!(denied.status, 409);
    let count = app
        .read(|db| {
            Ok(db.query_row("SELECT count(*) FROM zeek_runs", [], |r| {
                r.get::<_, usize>(0)
            })?)
        })
        .await
        .unwrap();
    assert_eq!(count, 1);
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_lost_adoption_receipt_cannot_be_replaced_with_the_original_private_grant() {
    let case = Case::boundary("adopted");
    let (app, run, item) = historical(&case).await;
    let preview = replay(&app, &run, &item, None).await.unwrap();
    app.write(|db| {
        assert_eq!(
            db.execute(
                "DELETE FROM zeek_history_rows WHERE table_name='zeek_hyper_run_grants'",
                []
            )?,
            1
        );
        Ok(())
    })
    .await
    .unwrap();
    let rejection = replay(&app, &run, &item, Some(&preview)).await.unwrap_err();
    assert_eq!(rejection.status, 403);
    app.read(|db| {
        assert_eq!(
            db.query_row("SELECT count(*) FROM zeek_runs", [], |r| r
                .get::<_, usize>(0))?,
            1
        );
        assert_eq!(
            db.query_row("SELECT count(*) FROM zeek_hyper_instructions", [], |r| {
                r.get::<_, usize>(0)
            })?,
            1
        );
        Ok(())
    })
    .await
    .unwrap();
    app.shutdown().await.unwrap();
}
