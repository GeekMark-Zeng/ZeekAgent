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

#[tokio::test]
async fn retry_of_an_unfinished_replay_preserves_the_effective_old_read_only_ceiling() {
    use zeekagent_storage::conversations;
    let case = Case::boundary("metadata");
    let (store, source, item) = historical(&case).await;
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
    assert_eq!(next.configuration["permission_level"], "workspace_readonly");
    assert_eq!(
        next.configuration["historical_boundary"]["allowed_tools"],
        original.configuration["historical_boundary"]["allowed_tools"]
    );
    assert!(next.configuration["historical_boundary"]["approval_id"].is_null());
    assert!(next.configuration["historical_boundary"]["actor"].is_null());
    store.shutdown().await.unwrap();
}
