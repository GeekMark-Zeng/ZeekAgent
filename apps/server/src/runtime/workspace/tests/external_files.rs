//! Cut the real I/O path after publication but before the receipt transaction.
//! Recovery has no access to the dropped worker's in-memory result.
use super::*;
use std::path::{Path, PathBuf};
use zeekagent_verification::bytes_digest;

struct Interrupted {
    path: PathBuf,
    proposal: ToolCall,
    op: Value,
    receipt: Value,
}

fn request(call: &ToolCall) -> Request {
    Request {
        name: call.name.clone(),
        arguments: Value::Object(call.arguments.clone()),
    }
}

async fn interrupt(
    host: &Runs,
    owner: Arc<Lease>,
    actor: &str,
    path: &Path,
    cold: bool,
) -> Result<Interrupted> {
    std::fs::write(path, b"before").unwrap();
    let proposal = ToolCall {
        name: "write_file".into(),
        call_id: "write_test_file".into(),
        arguments:
            json!({"path":path, "content":"published", "expected_digest":bytes_digest(b"before")})
                .as_object()
                .unwrap()
                .clone(),
    };
    let cursor = Cursor::handoff(
        &owner.run_id,
        owner.generation,
        actor,
        1,
        Some(&proposal),
        false,
        false,
    )
    .unwrap();
    let job = Job {
        owner: owner.clone(),
        invocation: actor.into(),
        key: cursor.tool_key(),
        public_call: Some((proposal.call_id.clone(), proposal.name.clone())),
        suite_source: None,
        read_only: false,
    };
    let req = call(&host.store, "recordProposal");
    let current = owner.clone();
    host.store
        .write(move |db| {
            execution::save_checkpoint(db, &req, &current, cursor.checkpoint().unwrap())?;
            Ok(())
        })
        .await?;
    let Progress::Finished(mut sent) = host
        .dispatch(job, request(&proposal), &Cancellation::new())
        .await?
    else {
        panic!("Expected a live external mutation");
    };
    assert_eq!(std::fs::read(path).unwrap(), b"published");
    let req = call(&host.store, "interrupt");
    let (op, receipt) = host
        .store
        .write(move |db| {
            let id = sent.operation.clone();
            if cold {
                drop(sent);
                assert_eq!(effects::recover(db, &req)?, 1);
                let interrupted = execution::recover(db, &req)?;
                assert_eq!(interrupted[0]["status"], "recovery_required");
            } else {
                sent.result = ResultKind::Unknown;
                assert!(sent.settle(db, &req, &owner)?.is_none());
            }
            let op = effects::get(db, &id)?;
            assert_eq!(op["status"], "unknown");
            Ok((op, effects::file_result(db, &id)?))
        })
        .await?;
    Ok(Interrupted {
        path: path.to_owned(),
        proposal,
        op,
        receipt,
    })
}

async fn exercise(cold: bool, check: impl AsyncFnOnce(&Runs, Interrupted) -> Result<()>) {
    let temp = tempfile::tempdir().unwrap();
    let project = temp.path().join("project");
    std::fs::create_dir(&project).unwrap();
    let path = temp.path().join("external.txt");
    fixture::run(Some(&project), "full", async |host, owner, actor| {
        let case = interrupt(host, owner, actor, &path, cold).await?;
        check(host, case).await
    })
    .await;
}

async fn resolve(host: &Runs, case: &Interrupted, outcome: &str, complete: bool) -> Result<Value> {
    let mut req = call(&host.store, "resolveOperation");
    let op = &case.op;
    req.path.insert("operation_id".into(), id(op)?.into());
    req.version = op["version"].as_i64();
    let mut proofs = vec![case.receipt["before_file_artifact_id"].clone()];
    if complete {
        proofs.push(case.receipt["after_file_artifact_id"].clone());
    }
    req.body = json!({
        "action_digest":op["action_digest"], "expected_version":req.version, "outcome":outcome,
        "result":if outcome=="confirmed_succeeded" {case.receipt.clone()} else {Value::Null},
        "evidence_artifact_ids":proofs, "note":"Reviewed both copies of the synthetic file."
    });
    let root = host.store.directory().to_owned();
    let req = host
        .store
        .read(move |db| {
            effects::prepare_resolution(db, &mut req, &root)?;
            Ok(req)
        })
        .await?;
    host.store
        .write(move |db| Ok(effects::handle(db, &req)?.body))
        .await
}

async fn resume(host: &Runs, case: &Interrupted) -> Result<Frame> {
    let mut req = call(&host.store, "resumeRun");
    let run = case.op["run_id"].as_str().unwrap().to_owned();
    let invocation = case.op["invocation_id"].as_str().unwrap().to_owned();
    let (owner, state) = host
        .store
        .write(move |db| {
            let raw: String = db.query_row(
                "SELECT snapshot_json FROM zeek_runs WHERE id=?",
                [&run],
                |row| row.get(0),
            )?;
            let row: Value = serde_json::from_str(&raw)?;
            req.path.insert("run_id".into(), run);
            req.version = row["version"].as_i64();
            req.body = json!({
                "action":"continue", "expected_version":req.version,
                "expected_generation":row["generation"], "checkpoint_ref":row["checkpoint_ref"]
            });
            execution::handle(db, &req)?;
            let owner =
                execution::claim(db, &req, "continuation", Limits::new(1))?.ok_or_else(invalid)?;
            let state = execution::checkpoint(db, &owner)?.ok_or_else(invalid)?["state"].clone();
            Ok((Arc::new(owner), state))
        })
        .await?;
    let cursor = Cursor::resume(state, &owner.run_id, owner.generation, &invocation).unwrap();
    cursor.verify(&case.proposal).unwrap();
    Ok(Frame {
        issued: None,
        owner,
        invocation,
        cursor,
    })
}

#[tokio::test]
async fn an_interrupted_mutation_cannot_be_reset_for_a_second_execution() {
    exercise(true, async |host, case| {
        let rejected = resolve(host, &case, "confirmed_not_executed", true).await;
        assert!(rejected.is_err(), "An unknown write was reset");
        assert!(resume(host, &case).await.is_err());
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn a_before_image_is_not_proof_of_the_missing_after_image() {
    exercise(true, async |host, case| {
        let rejected = resolve(host, &case, "confirmed_succeeded", false).await;
        assert!(rejected.is_err(), "Partial evidence was accepted");
        assert_eq!(
            resolve(host, &case, "abort", false).await?["status"],
            "failed"
        );
        Ok(())
    })
    .await;
}

async fn deliver(host: &Runs, case: Interrupted) -> Result<()> {
    assert!(resume(host, &case).await.is_err());
    assert_eq!(
        resolve(host, &case, "confirmed_succeeded", true).await?["status"],
        "succeeded"
    );
    std::fs::write(&case.path, b"newer independent edit").unwrap();
    let frame = resume(host, &case).await?;
    let original = request(&case.proposal);
    let next = host
        .workspace(
            frame,
            case.proposal,
            original,
            &Cancellation::new(),
            &mut Background::inactive(),
        )
        .await?
        .ok_or_else(invalid)?;
    assert_eq!(next.cursor.step(), Step::Model);
    assert_eq!(
        std::fs::read(&case.path).unwrap(),
        b"newer independent edit"
    );
    let receipt = case.receipt;
    host.store
        .read(move |db| {
            let raw: String = db.query_row(
                "SELECT json_extract(content_json,'$[0].text')
             FROM zeek_messages WHERE role='tool'",
                [],
                |r| r.get(0),
            )?;
            let delivered: Value = serde_json::from_str(&raw)?;
            assert_eq!(delivered, receipt);
            let count: usize =
                db.query_row("SELECT count(*) FROM zeek_file_intents", [], |r| r.get(0))?;
            assert_eq!(count, 1);
            Ok(())
        })
        .await
}

#[tokio::test]
async fn confirmed_receipt_survives_a_cold_restart_without_reapplying_the_write() {
    exercise(true, deliver).await;
}

#[tokio::test]
async fn confirmed_receipt_survives_an_unknown_runtime_result() {
    exercise(false, deliver).await;
}
