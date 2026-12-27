use super::*;
use zeekagent_storage::execution::{
    AttemptSpec, InvocationSpec, begin_attempt, begin_invocation, finish_attempt,
    finish_invocation, get_attempt, get_invocation,
};

fn identity(value: &Value) -> &str {
    value["id"].as_str().unwrap()
}
fn start(db: &Connection, req: &Call, lease: &Lease) -> Result<String> {
    let registration = begin_invocation(
        db,
        req,
        lease,
        &InvocationSpec::main("main", "fixture/model"),
    )?;
    Ok(identity(&registration.snapshot).to_owned())
}
fn usage(n: u64) -> Value {
    json!({"estimated":false,"source":"provider","input_tokens":n,"cache_read_tokens":n,
        "output_tokens":8,"reasoning_tokens":4,"total_tokens":n+8})
}
fn count(db: &Connection, id: &str) -> Result<i64> {
    Ok(db.query_row(
        "SELECT count(*) FROM zeek_usage_records WHERE run_id=?",
        [id],
        |r| r.get(0),
    )?)
}

#[tokio::test]
async fn a_single_developer_cannot_be_registered_twice_under_another_key() {
    setup(async |svc| {
        svc.start("Autonomous task", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = start(db, req, &lease)?;
            assert_eq!(id, start(db, req, &lease)?);
            let spec = InvocationSpec::main("second", "fixture/model");
            let result = begin_invocation(db, req, &lease, &spec);
            assert!(matches!(result,Err(ref e) if e.status == 403));
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn usage_receipt_replay_is_exactly_once() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        let lease = svc.lease().await?;
        let owned = lease.clone();
        svc.write(move |db, req| {
            let id = start(db, req, &owned)?;
            let spec = AttemptSpec::model(&id, "model-1", "fixture/model");
            let first = begin_attempt(db, req, &owned, &spec)?;
            assert!(first.created);
            let attempt = identity(&first.snapshot);
            let finish =
                |n| finish_attempt(db, req, &owned, attempt, "succeeded", Some(usage(n)), None);
            let saved = finish(15)?;
            assert_eq!(finish(15)?, saved);
            assert_eq!(finish(16).unwrap_err().status, 409);
            let existing = begin_attempt(db, req, &owned, &spec)?;
            assert!(!existing.created);
            assert_eq!(existing.snapshot, saved);
            assert_eq!(count(db, &owned.run_id)?, 1);
            assert_eq!(get_attempt(db, attempt)?["status"], "succeeded");
            let cumulative = get_invocation(db, &id)?["usage"].clone();
            assert_eq!(cumulative["cache_read_tokens"], 15);
            assert_eq!(cumulative["total_tokens"], 23);
            finish_invocation(db, req, &owned, &id, "succeeded", Some("Complete"), None)?;
            Ok(())
        })
        .await?;
        let run = svc.get_run(&lease.run_id).await?;
        assert_eq!(run["usage"]["total_tokens"], 23);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn missing_usage_never_becomes_a_zero_or_a_partial_total() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = start(db, req, &lease)?;
            for (index, measured) in [None, Some(usage(15))].into_iter().enumerate() {
                let model = AttemptSpec::model(&id, &format!("m{index}"), "fixture/model");
                let item = begin_attempt(db, req, &lease, &model)?;
                finish_attempt(
                    db,
                    req,
                    &lease,
                    identity(&item.snapshot),
                    "succeeded",
                    measured,
                    None,
                )?;
            }
            let total = get_invocation(db, &id)?["usage"].clone();
            assert_eq!(total["source"], "unavailable");
            assert!(total["total_tokens"].is_null());
            assert_eq!(count(db, &lease.run_id)?, 2);
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn same_request_key_cannot_change_invocation_or_attempt_binding() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let first = start(db, req, &lease)?;
            let mut changed = InvocationSpec::main("main", "fixture/model");
            changed.title = Some("Replacement".into());
            assert!(begin_invocation(db, req, &lease, &changed).is_err());
            let id = begin_attempt(db, req, &lease, &AttemptSpec::tool(&first, "request"))?;
            assert!(id.created);
            let alternate = AttemptSpec::model(&first, "request", "fixture/model");
            assert!(begin_attempt(db, req, &lease, &alternate).is_err());
            assert!(finish_invocation(db, req, &lease, &first, "succeeded", None, None).is_err());
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn sim_blocks_development_children() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = start(db, req, &lease)?;
            let mut spec = InvocationSpec::main("child", "fixture/model");
            spec.kind = "subagent".into();
            spec.parent_id = Some(id);
            assert_eq!(
                begin_invocation(db, req, &lease, &spec)
                    .err()
                    .unwrap()
                    .status,
                403
            );
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn a_sibling_run_cannot_claim_or_settle_another_attempt() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        svc.start("Second", None, false).await?;
        let first = svc.lease().await?;
        let second = svc.lease().await?;
        svc.write(move |db, req| {
            let id = start(db, req, &first)?;
            let tool = AttemptSpec::tool(&id, "tool");
            let a = begin_attempt(db, req, &first, &tool)?;
            assert!(begin_attempt(db, req, &second, &tool).is_err());
            assert!(
                finish_attempt(
                    db,
                    req,
                    &second,
                    identity(&a.snapshot),
                    "succeeded",
                    None,
                    None
                )
                .is_err()
            );
            assert_eq!(get_attempt(db, identity(&a.snapshot))?["status"], "running");
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn attempt_page_freezes_the_version_before_settlement() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = start(db, req, &lease)?;
            let a = begin_attempt(db, req, &lease, &AttemptSpec::tool(&id, "first"))?;
            let mut lookup = Call::new("listAttempts");
            lookup.path.insert("run_id".into(), lease.run_id.clone());
            let page = execution::handle(db, &lookup)?.body;
            finish_attempt(
                db,
                req,
                &lease,
                identity(&a.snapshot),
                "succeeded",
                None,
                None,
            )?;
            assert_eq!(
                execution::handle(db, &lookup)?.body["items"][0]["status"],
                "succeeded"
            );
            lookup.query.insert(
                "snapshot_cursor".into(),
                page["snapshot_cursor"].as_str().unwrap().into(),
            );
            assert_eq!(execution::handle(db, &lookup)?.body["items"], page["items"]);
            Ok(())
        })
        .await
    })
    .await
}

async fn completed_batch(svc: &Fixture<'_>) -> Result<(Lease, String, String)> {
    svc.start("Batch", None, false).await?;
    let lease = svc.lease().await?;
    let own = lease.clone();
    let (invocation, attempt) = svc
        .write(move |db, req| {
            let id = start(db, req, &own)?;
            let reg = begin_attempt(
                db,
                req,
                &own,
                &AttemptSpec::model(&id, "exchange-A", "fixture/model"),
            )?;
            let attempt = identity(&reg.snapshot).to_owned();
            finish_attempt(db, req, &own, &attempt, "succeeded", Some(usage(16)), None)?;
            Ok((id, attempt))
        })
        .await?;
    svc.checkpoint(&lease, "finished-exchange").await?;
    Ok((lease, invocation, attempt))
}

#[tokio::test]
async fn cancelling_a_paused_job_settles_its_idle_invocation() {
    setup(async |svc| {
        let (lease, id, attempt) = completed_batch(svc).await?;
        let paused = svc
            .apply(
                &lease,
                Action::Pause {
                    reason: "Check details".into(),
                },
            )
            .await?;
        let reply = svc
            .post(svc.command_for(&paused, "cancelRun", json!({})), "stop")
            .await?;
        assert_eq!(reply.body["status"], "cancelled");
        svc.store
            .read(move |db| {
                assert_eq!(get_invocation(db, &id)?["status"], "cancelled");
                assert_eq!(get_attempt(db, &attempt)?["status"], "succeeded");
                assert_eq!(count(db, &lease.run_id)?, 1);
                Ok(())
            })
            .await
    })
    .await;
}

#[tokio::test]
async fn cancelling_an_unanswered_request_releases_the_idle_owner() {
    setup(async |svc| {
        let (lease, id, _) = completed_batch(svc).await?;
        let waiting = svc
            .apply(
                &lease,
                Action::Ask {
                    prompt: "Continue?".into(),
                    input_schema: json!({"type":"object"}),
                    reason: "Decision".into(),
                },
            )
            .await?;
        let reply = svc
            .post(svc.command_for(&waiting, "cancelRun", json!({})), "stop")
            .await?;
        assert_eq!(reply.body["status"], "cancelled");
        svc.store
            .read(move |db| {
                assert_eq!(get_invocation(db, &id)?["status"], "cancelled");
                assert_eq!(
                    db.query_row(
                        "SELECT status FROM zeek_run_questions WHERE run_id=?",
                        [lease.run_id],
                        |r| r.get::<_, String>(0)
                    )?,
                    "cancelled"
                );
                Ok(())
            })
            .await
    })
    .await;
}

#[tokio::test]
async fn a_clean_checkpoint_rejoins_the_original_invocation_without_resending_the_exchange() {
    setup(async |svc| {
        let (lease, id, attempt) = completed_batch(svc).await?;
        svc.write(execution::recover).await?;
        assert!(svc.take(1).await?.is_none());
        let paused = svc.get_run(&lease.run_id).await?;
        assert_eq!(paused["status"], "paused");
        svc.post(
            svc.command_for(
                &paused,
                "resumeRun",
                json!({"action":"continue",
            "checkpoint_ref":paused["checkpoint_ref"]}),
            ),
            "explicit",
        )
        .await?;
        let next = svc.lease().await?;
        assert_ne!(next.token, lease.token);
        assert_eq!(next.generation, lease.generation);
        svc.write(move |db, req| {
            let main = begin_invocation(
                db,
                req,
                &next,
                &InvocationSpec::main("main", "fixture/model"),
            )?;
            assert!(!main.created);
            assert_eq!(main.snapshot["id"], id);
            let old = begin_attempt(
                db,
                req,
                &next,
                &AttemptSpec::model(&id, "exchange-A", "fixture/model"),
            )?;
            assert!(!old.created);
            assert_eq!(old.snapshot["id"], attempt);
            assert_eq!(old.snapshot["status"], "succeeded");
            assert_eq!(count(db, &next.run_id)?, 1);
            Ok(())
        })
        .await
    })
    .await;
}

#[tokio::test]
async fn a_request_started_after_the_checkpoint_is_not_a_clean_continuation() {
    setup(async |svc| {
        let (lease, id, _) = completed_batch(svc).await?;
        let own = lease.clone();
        svc.write(move |db, req| {
            begin_attempt(
                db,
                req,
                &own,
                &AttemptSpec::model(&id, "exchange-B", "fixture/model"),
            )?;
            Ok(())
        })
        .await?;
        svc.write(execution::recover).await?;
        assert!(svc.take(1).await?.is_none());
        let run = svc.get_run(&lease.run_id).await?;
        assert_eq!(run["status"], "recovery_required");
        let resume = svc.command_for(
            &run,
            "resumeRun",
            json!({"action":"continue","checkpoint_ref":run["checkpoint_ref"]}),
        );
        assert_eq!(svc.post(resume, "resume").await.unwrap_err().status, 409);
        assert!(svc.take(1).await?.is_none());
        Ok(())
    })
    .await;
}
