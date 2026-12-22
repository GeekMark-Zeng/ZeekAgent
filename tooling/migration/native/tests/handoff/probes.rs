use super::*;
use serde_json::json;
use zeekagent_storage::{Call, RequestKey, execution};

fn job(report: &Value) -> &str {
    let items = report["interrupted_provider_probes"].as_array().unwrap();
    assert_eq!(items.len(), 1);
    assert_eq!(items[0]["version"], 3);
    items[0]["job_sha256"].as_str().unwrap()
}

fn unavailable(state: &str) {
    let case = Case::boundary(state);
    let before = case.import();
    let digest = before["review_sha256"].as_str().unwrap();
    assert!(history::archive_probe(&case.target, digest, job(&before), "reviewer").is_err());
    assert_eq!(history::status(&case.target).unwrap(), before);
    assert!(history::activate(&case.target, digest).is_err());
}

#[test]
fn even_an_unstarted_operation_prevents_archiving_the_probe() {
    unavailable("probe-operation");
}

#[test]
fn a_nested_workspace_binding_prohibits_unscoped_archive() {
    unavailable("probe-workspace");
}

#[test]
fn a_retention_pin_prevents_retiring_a_referenced_probe() {
    unavailable("probe-pin");
}

#[tokio::test]
async fn retiring_a_probe_preserves_the_unknown_outcome_and_never_requeues_the_request() {
    let case = Case::boundary("probe");
    let source = fs::read(case.source.join("stopped.db")).unwrap();
    let before = case.import();
    assert_eq!(before["review"]["blockers"], json!(["interrupted_jobs"]));
    let digest = before["review_sha256"].as_str().unwrap();
    let selected = job(&before);
    assert!(history::archive_probe(&case.target, digest, &"0".repeat(64), "reviewer").is_err());
    assert!(history::archive_probe(&case.target, digest, selected, "").is_err());
    assert_eq!(history::status(&case.target).unwrap(), before);
    let result = Command::new(env!("CARGO_BIN_EXE_zeekagent-migrate"))
        .arg("archive-probe")
        .arg("--target")
        .arg(&case.target)
        .args([
            "--review-sha256",
            digest,
            "--job-sha256",
            selected,
            "--operator",
            "reviewer",
        ])
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let after: Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_ne!(before["review_sha256"], after["review_sha256"]);
    assert_eq!(after["stage"], "review");
    assert_eq!(after["review"]["blockers"], json!([]));
    let receipt = &after["review"]["archived_probes"][0];
    assert_eq!(receipt["external_result"], "unknown");
    assert_eq!(receipt["usage"], "unknown");
    assert_eq!(receipt["job_sha256"], selected);
    assert_eq!(receipt["prior_review_sha256"], digest);
    assert!(after.get("interrupted_provider_probes").is_none());
    let current = after["review_sha256"].as_str().unwrap();
    assert!(history::archive_probe(&case.target, current, selected, "reviewer").is_err());
    assert!(history::activate(&case.target, digest).is_err());
    history::activate(&case.target, current).unwrap();
    let db = Store::open(case.target.clone()).await.unwrap();
    let id=db.read(|db|{
        let (id,state,raw,held):(String,String,String,bool)=db.query_row(
            "SELECT j.id,j.snapshot_json,json_extract(s.entity_json,'$.snapshot_json'),h.held=1
                FROM zeek_jobs j JOIN zeek_history_jobs h ON h.job_id=j.id
                JOIN zeek_history_rows s ON s.table_name='zeek_jobs' AND json_extract(s.entity_json,'$.id')=j.id
                WHERE j.kind='provider_test' AND j.worker_token IS NULL",[],|r|Ok((
                    r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))?;
        assert!(held);
        for (data,version) in [(state,4),(raw,3)] {
            let value:Value=serde_json::from_str(&data)?;
            assert_eq!(value["status"],"recovery_required");
            assert_eq!(value["version"],version);
            assert_eq!(value["attempts"],1);
            assert!(value["result"].is_null());
        }
        assert!(!execution::job_ready(db,&["provider_test"])?);
        Ok(id)
    }).await.unwrap();
    let mut request = Call::new("resumeJob");
    request.path.insert("job_id".into(), id);
    request.version = Some(4);
    request.body = json!({"expected_version":4});
    let key = RequestKey::new("POST", "resumeJob", "stale", &request).unwrap();
    let err = db
        .mutate(request, key, |_, _| Ok(()), execution::handle)
        .await
        .unwrap_err();
    assert_eq!(err.status, 409);
    db.shutdown().await.unwrap();
    assert_eq!(fs::read(case.source.join("stopped.db")).unwrap(), source);
}
