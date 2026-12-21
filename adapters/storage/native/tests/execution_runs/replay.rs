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
