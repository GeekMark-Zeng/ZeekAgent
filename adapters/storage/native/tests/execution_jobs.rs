//! Exercise real job claims through the single writer with isolated profiles.
//! No provider or process is invoked.
use serde_json::{Value, json};
use zeekagent_storage::{
    Call, Result, Store,
    execution::{JobLease, claim_job, complete_job, enqueue_job, job_ready, validate_job_lease},
    rusqlite::{Connection, params},
};

fn work(store: &Store) -> Call {
    let mut req = Call::new("worker");
    req.epoch = store.epoch().to_owned();
    req
}

async fn check(test: impl AsyncFnOnce(&Store) -> Result<()>) {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path().join("profile")).await.unwrap();
    let outcome = test(&store).await;
    store.shutdown().await.unwrap();
    outcome.unwrap();
}

fn probe(db: &Connection, req: &Call) -> Result<Value> {
    enqueue_job(
        db,
        req,
        "provider_test",
        json!({
            "provider_id":"offline","provider_version":1,"workspace_id":null,
            "test_kind":"chat","model_ref":"offline/local","binding_fingerprint":"private-hash"
        }),
        "reconcile",
        None,
    )
}

fn response() -> Value {
    json!({"kind":"provider_test","provider_id":"offline","test_kind":"chat","valid":true,"diagnostics":[],
        "usage":{"source":"provider","estimated":false,"input_tokens":4,"output_tokens":1,"total_tokens":5}})
}

async fn claim(store: &Store) -> Result<Option<JobLease>> {
    let req = work(store);
    store
        .write(move |db| claim_job(db, &req, "test", &["provider_test"]))
        .await
}

#[tokio::test]
async fn concurrent_job_consumers_receive_one_attempt() {
    check(async |store| {
        let req = work(store);
        let queued = store.write(move |db| probe(db, &req)).await?;
        assert!(!queued.to_string().contains("private-hash"));
        assert!(store.read(|db| job_ready(db, &["provider_test"])).await?);
        let (left, right) = tokio::join!(claim(store), claim(store));
        let lease = left?.xor(right?).unwrap();
        assert_eq!(lease.job_id, queued["job_id"]);
        assert_eq!(lease.attempt, 1);
        assert_eq!(lease.snapshot["status"], "running");
        assert!(!store.read(|db| job_ready(db, &["provider_test"])).await?);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn repeated_receipt_does_not_publish_a_second_completion() {
    check(async |store| {
        let req = work(store);
        store
            .write(move |db| {
                probe(db, &req)?;
                let lease = claim_job(db, &req, "test", &["provider_test"])?.unwrap();
                let finish = || complete_job(db, &req, &lease, "succeeded", response(), vec![]);
                let initial = finish()?;
                assert_eq!(initial, finish()?);
                assert_eq!(initial["version"], 3);
                assert_eq!(
                    validate_job_lease(db, &req, &lease).unwrap_err().status,
                    409
                );
                let events:String=db.query_row(
                "SELECT json_group_array(json_extract(payload_json,'$.status') ORDER BY sequence)
                 FROM zeek_events WHERE type='job.status' AND job_id=?",
                [&lease.job_id],|r|r.get(0)
            )?;
                assert_eq!(events, r#"["queued","running","succeeded"]"#);
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_discovery_worker_cannot_publish_another_providers_results() {
    check(async |store|{
        let req=work(store);
        store.write(move |db|{
            probe(db,&req)?;
            enqueue_job(db,&req,"model_discovery",json!({"provider_id":"one","provider_version":3}),
                        "restart",None)?;
            let lease=claim_job(db,&req,"test",&["model_discovery"])?.unwrap();
            let finish=|name:&str|complete_job(db,&req,&lease,"succeeded",json!({
                "kind":"model_discovery","provider_id":name,"models":[{"kind":"discovered","name":"one"}],
                "diagnostics":[]
            }),vec![]);
            assert!(finish("other").is_err());
            assert_eq!(finish("one")?["status"],"succeeded");
            assert!(job_ready(db,&["provider_test"])?);
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn fenced_job_attempts_cannot_publish_after_reassignment() {
    check(async |store| {
        let req = work(store);
        store
            .write(move |db| {
                probe(db, &req)?;
                let lease = claim_job(db, &req, "one", &["provider_test"])?.unwrap();
                let check =
                    |input: &JobLease| validate_job_lease(db, &req, input).unwrap_err().status;
                let mut modified = lease.clone();
                modified.payload["provider_id"] = json!("other");
                assert_eq!(check(&modified), 409);
                modified = lease.clone();
                modified.epoch = "stale".into();
                assert_eq!(check(&modified), 409);
                db.execute("UPDATE zeek_jobs SET worker_token='replacement'", [])?;
                assert_eq!(check(&lease), 409);
                assert_eq!(
                    complete_job(db, &req, &lease, "succeeded", response(), vec![])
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
async fn unknown_sends_require_reconciliation_before_publication() {
    check(async |store| {
        let req = work(store);
        store
            .write(move |db| {
                probe(db, &req)?;
                let lease = claim_job(db, &req, "worker", &["provider_test"])?.unwrap();
                db.execute(
                "INSERT INTO zeek_operations(id,version,created_at,updated_at,owner_key,logical_key,
                  job_id,status,snapshot_json)
                 VALUES('probe',1,?1,?1,'job:'||?2,'attempt1',?2,'unknown','{}')",
                params![req.now,lease.job_id]
            )?;
                assert_eq!(
                    complete_job(db, &req, &lease, "succeeded", response(), vec![])
                        .unwrap_err()
                        .status,
                    409
                );
                let stopped =
                    complete_job(db, &req, &lease, "recovery_required", Value::Null, vec![])?;
                assert_eq!(stopped["status"], "recovery_required");
                assert!(!job_ready(db, &["provider_test"])?);
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn cancellation_wins_over_a_late_success() {
    check(async |store|{
        let req=work(store);
        store.write(move |db|{
            probe(db,&req)?;
            let lease=claim_job(db,&req,"one",&["provider_test"])?.unwrap();
            db.execute(
                "UPDATE zeek_jobs SET status='cancelling',snapshot_json=json_set(snapshot_json,'$.status','cancelling')",
                []
            )?;
            let done=complete_job(db,&req,&lease,"succeeded",response(),vec![])?;
            assert_eq!(done["status"],"cancelled");
            assert!(done["result"].is_null());
            Ok(())
        }).await
    }).await
}

fn first_approval(db: &Connection, req: &Call, id: &str, job: &str) -> Result<()> {
    let op = format!("op-{id}");
    let current = json!({
       "id":op,"version":1,"job_id":job,"status":"not_started","normalized_action":{"kind":"provider_test"},
       "action_digest":format!("sha256:{}","a".repeat(64)),"target":{"provider":"offline"}
    });
    db.execute(
        "INSERT INTO zeek_operations(id,version,created_at,updated_at,owner_key,logical_key,job_id,status,snapshot_json)
         VALUES(?1,1,?2,?2,'job:'||?3,?1,?3,'not_started',?4)",
        params![op,req.now,job,current.to_string()]
    )?;
    let approval = json!({
        "id":id,"version":1,"operation_id":op,"request_version":1,"job_id":job,
        "normalized_action":current["normalized_action"],"action_digest":current["action_digest"],
        "target":current["target"],"status":"pending"
    });
    db.execute(
        "INSERT INTO zeek_approvals(id,version,operation_id,request_version,job_id,status,snapshot_json)
         VALUES(?,1,?,1,?,'pending',?)",
        params![id,op,job,approval.to_string()]
    )?;
    Ok(())
}

#[tokio::test]
async fn approval_yields_the_job_until_all_decisions_are_saved() {
    use zeekagent_storage::execution::{resume_approved_job, wait_job_approval};
    check(async |store|{
        let req=work(store);
        store.write(move |db|{
            probe(db,&req)?;
            let lease=claim_job(db,&req,"owner",&["provider_test"])?.unwrap();
            first_approval(db,&req,"first",&lease.job_id)?;
            first_approval(db,&req,"second",&lease.job_id)?;
            assert!(wait_job_approval(db,&req,&lease,&["first".into()]).is_err());
            let waiting=wait_job_approval(db,&req,&lease,&["first".into(),"second".into()])?;
            assert_eq!(waiting["status"],"waiting_approval");
            assert!(validate_job_lease(db,&req,&lease).is_err());
            let answer=|id:&str,status:&str|->Result<()>{
                db.execute(
                    "UPDATE zeek_approvals SET version=version+1,status=?1,decision_json=json_object('status',?1),
                     snapshot_json=json_set(snapshot_json,'$.version',version+1,'$.status',?1) WHERE id=?2",
                    [status,id]
                )?;
                resume_approved_job(db,&req,&lease.job_id)
            };
            answer("first","approved")?;
            assert!(!job_ready(db,&["provider_test"])?);
            answer("second","rejected")?;
            resume_approved_job(db,&req,&lease.job_id)?;
            let resumed=claim_job(db,&req,"owner",&["provider_test"])?.unwrap();
            assert_ne!(resumed.token,lease.token);
            assert_eq!(resumed.attempt,2);
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn approval_cannot_be_substituted_or_reused_across_jobs() {
    use zeekagent_storage::execution::wait_job_approval;
    check(async |store| {
        let req = work(store);
        store
            .write(move |db| {
                probe(db, &req)?;
                probe(db, &req)?;
                let first = claim_job(db, &req, "one", &["provider_test"])?.unwrap();
                let second = claim_job(db, &req, "two", &["provider_test"])?.unwrap();
                first_approval(db, &req, "decision", &first.job_id)?;
                assert_eq!(
                    wait_job_approval(db, &req, &second, &["decision".into()])
                        .unwrap_err()
                        .status,
                    409
                );
                db.execute("UPDATE zeek_operations SET version=version+1", [])?;
                assert_eq!(
                    wait_job_approval(db, &req, &first, &["decision".into()])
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
async fn startup_never_retries_an_unsettled_billable_probe() {
    use zeekagent_storage::execution::{handle, recover_jobs};
    check(async |store| {
        let mut req = work(store);
        store
            .write(move |db| {
                probe(db, &req)?;
                let lease = claim_job(db, &req, "interrupted", &["provider_test"])?.unwrap();
                db.execute(
                "INSERT INTO zeek_operations(id,version,created_at,updated_at,owner_key,logical_key,
                      job_id,status,snapshot_json)
                 VALUES('probe',1,?1,?1,'job:'||?2,'attempt1',?2,'unknown','{}')",
                params![req.now,lease.job_id]
            )?;
                let jobs = recover_jobs(db, &req)?;
                assert_eq!(jobs[0]["status"], "recovery_required");
                assert!(!job_ready(db, &["provider_test"])?);
                req.operation = "resumeJob".into();
                req.path.insert("job_id".into(), lease.job_id);
                req.version = jobs[0]["version"].as_i64();
                req.body = json!({"expected_version":req.version});
                assert_eq!(
                    handle(db, &req).unwrap_err().code,
                    "operation_result_unknown"
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_restartable_not_dispatched_discovery_receives_a_fresh_attempt() {
    use zeekagent_storage::execution::recover_jobs;
    check(async |store| {
        let req = work(store);
        store
            .write(move |db| {
                enqueue_job(
                    db,
                    &req,
                    "model_discovery",
                    json!({"provider_id":"one","provider_version":3}),
                    "restart",
                    None,
                )?;
                let first = claim_job(db, &req, "old", &["model_discovery"])?.unwrap();
                let jobs = recover_jobs(db, &req)?;
                assert_eq!(jobs[0]["status"], "queued");
                let second = claim_job(db, &req, "new", &["model_discovery"])?.unwrap();
                assert_eq!(second.job_id, first.job_id);
                assert_eq!(second.attempt, 2);
                assert!(validate_job_lease(db, &req, &first).is_err());
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_jobs_own_approvals_do_not_claim_its_parents_run_generation() {
    use zeekagent_storage::{
        conversations,
        execution::{resume_approved_job, wait_job_approval},
        providers,
    };
    check(async |store|{
        let mut req=work(store);
        store.write(move |db|{
            req.operation="createProvider".into();
            req.body=json!({
                "write_scope":{"scope":"user"},"enabled":true,
                "definition":{"name":"fixture","protocol":"openai_chat","base_url":"http://127.0.0.1:9999/v1",
                  "model_profiles":[{"name":"model","vision":false,"tool_calling":true,"structured_output":false,
                    "context_window_tokens":32000,"max_output_tokens":4096}]}
            });
            providers::handle(db,&req)?;
            req.operation="createSessionFromMessage".into();
            req.body=json!({"workspace_id":null,"execution_mode":"trusted_local","model_ref":"fixture/model",
                "input":{"content_blocks":[{"type":"text","text":"Title"}]}});
            conversations::prepare(db,&mut req)?;
            conversations::handle(db,&req)?;
            db.execute("UPDATE zeek_runs SET status='cancelled',snapshot_json=json_set(snapshot_json,'$.status','cancelled')",[])?;
            let lease=claim_job(db,&req,"owner",&["session_title"])?.unwrap();
            assert!(lease.run_id.is_some());
            first_approval(db,&req,"choice",&lease.job_id)?;
            wait_job_approval(db,&req,&lease,&["choice".into()])?;
            db.execute(
                "UPDATE zeek_approvals SET version=2,status='approved',decision_json='{}',
                 snapshot_json=json_set(snapshot_json,'$.version',2,'$.status','approved')",[]
            )?;
            resume_approved_job(db,&req,&lease.job_id)?;
            assert!(job_ready(db,&["session_title"])?);
            Ok(())
        }).await
    }).await
}
