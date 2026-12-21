use super::*;

async fn title_job(svc: &Fixture<'_>) -> Result<execution::JobLease> {
    svc.start("Original", None, false).await?;
    assert!(
        svc.write(|db, req| execution::claim_job(db, req, "title", &["session_title"]))
            .await?
            .is_none()
    );
    svc.lease().await?;
    Ok(svc
        .write(|db, req| execution::claim_job(db, req, "title", &["session_title"]))
        .await?
        .unwrap())
}

fn session(db: &Connection, id: &str) -> Result<Value> {
    let mut read = Call::new("getSession");
    read.path.insert("session_id".into(), id.into());
    Ok(conversations::handle(db, &read)?.body)
}

#[tokio::test]
async fn publish_title_and_receipt_exactly_once() {
    setup(async |svc| {
        let lease = title_job(svc).await?;
        svc.write(move |db, req| {
            let id = lease.session_id.as_deref().unwrap();
            let result = execution::complete_title(db, req, &lease, "  Generated ", None)?;
            assert_eq!(result["result"]["applied"], true);
            let current = session(db, id)?;
            assert_eq!(current["title"], "Generated");
            assert_eq!(
                execution::complete_title(db, req, &lease, "Generated", None)?,
                result
            );
            assert_eq!(session(db, id)?, current);
            Ok(())
        })
        .await
    })
    .await;
}

#[tokio::test]
async fn manual_rename_wins_over_an_in_flight_generation() {
    setup(async |svc| {
        let lease = title_job(svc).await?;
        svc.write(move |db, req| {
            let id = lease.session_id.as_deref().unwrap();
            let mut edit = Call::new("patchSession");
            edit.epoch = req.epoch.clone();
            edit.path.insert("session_id".into(), id.into());
            edit.version = session(db, id)?["version"].as_i64();
            edit.body = json!({"title":"Manual"});
            conversations::handle(db, &edit)?;
            let out = execution::complete_title(db, req, &lease, "Generated", None)?;
            assert_eq!(out["result"]["applied"], false);
            assert_eq!(session(db, id)?["title"], "Manual");
            Ok(())
        })
        .await
    })
    .await;
}

#[tokio::test]
async fn generated_titles_reject_line_controls() {
    setup(async |svc| {
        let lease = title_job(svc).await?;
        svc.write(move |db, req| {
            for title in ["line\nbreak", "line\u{2028}break", "  ", &"x".repeat(81)] {
                assert!(execution::complete_title(db, req, &lease, title, None).is_err());
            }
            assert_eq!(
                execution::validate_job_lease(db, req, &lease)?["status"],
                "running"
            );
            Ok(())
        })
        .await
    })
    .await;
}
