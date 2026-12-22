use super::*;
use zeekagent_storage::{Call, artifacts, conversations, effects, hyper};

async fn active(case: &Case) -> (Store, Value) {
    let before =
        serde_json::from_slice(&fs::read(case.source.join("browser.json")).unwrap()).unwrap();
    let report = case.import();
    let digest = report["review_sha256"].as_str().unwrap();
    history::activate(&case.target, digest).unwrap();
    let app = Store::open(case.target.clone()).await.unwrap();
    (app, before)
}

fn request(before: &Value) -> Call {
    let mut req = ask(
        "listProcessBrowserScreenshots",
        before["report"]["process_id"].as_str().unwrap(),
        "process_id",
    );
    for (key, value) in before["scope"].as_object().unwrap() {
        req.query.insert(
            key.clone(),
            value
                .as_str()
                .map(str::to_string)
                .unwrap_or_else(|| value.to_string()),
        );
    }
    req
}

#[tokio::test]
async fn old_task_still_links_to_its_last_screenshot_report_after_activation() {
    let case = Case::boundary("browser");
    let (app, before) = active(&case).await;
    let mut task = ask("getHyperTask", before["task"].as_str().unwrap(), "task_id");
    task.epoch = app.epoch().to_owned();
    let after = app
        .read(move |db| Ok(hyper::handle(db, &task, &Value::Null)?.body))
        .await
        .unwrap();
    assert_eq!(after["browser_report"], before["report"]);
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn old_process_output_is_readable_by_the_session_that_issued_it() {
    let case = Case::boundary("browser");
    let (app, before) = active(&case).await;
    let output = before["scope"]["report_id"].as_str().unwrap().to_owned();
    let (meta, data) = artifacts::download(&app, output.clone()).await.unwrap();
    assert_eq!(meta["origin"]["process_id"], before["report"]["process_id"]);
    let doc: Value = serde_json::from_slice(&data).unwrap();
    assert_eq!(
        doc["steps"][0]["artifacts"][0]["artifact_id"],
        before["listing"]["items"][0]["artifact_id"]
    );
    let session = before["scope"]["session_id"].as_str().unwrap().to_owned();
    app.write(move |db| {
        assert_eq!(artifacts::get_for_session(db, &output, &session)?, meta);
        db.execute(
            "INSERT INTO zeek_sessions(id,version,created_at,updated_at,workspace_id,
                        title,permission_level,execution_mode)
                    SELECT 'other',1,created_at,updated_at,workspace_id,'Sibling',
                        permission_level,execution_mode FROM zeek_sessions WHERE id=?",
            [&session],
        )?;
        assert_eq!(
            artifacts::get_for_session(db, &output, "other")
                .unwrap_err()
                .status,
            404
        );
        db.execute(
            "UPDATE zeek_artifacts SET snapshot_json=json_set(snapshot_json,
                    '$.origin.process_id','another') WHERE id=?",
            [&output],
        )?;
        assert!(artifacts::get(db, &output).is_err());
        Ok(())
    })
    .await
    .unwrap();
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn old_export_includes_only_completed_logs_from_the_selected_conversation() {
    let case = Case::boundary("browser");
    let (app, before) = active(&case).await;
    let mut req = ask(
        "exportSession",
        before["scope"]["session_id"].as_str().unwrap(),
        "session_id",
    );
    req.epoch = app.epoch().to_owned();
    req.body = serde_json::json!({"format":"json","include_artifacts":true});
    let selected = app
        .read(move |db| {
            conversations::prepare(db, &mut req)?;
            Ok(req.prepared["artifacts"].clone())
        })
        .await
        .unwrap();
    let logs = selected.as_array().unwrap();
    let mut actual = serde_json::Map::new();
    for attachment in logs {
        let id = attachment["id"].as_str().unwrap();
        if attachment["origin"]["kind"] == "process" {
            assert_eq!(attachment["origin"]["complete"], true);
            assert_eq!(attachment["origin"]["run_id"], before["scope"]["run_id"]);
        }
        assert!(
            actual
                .insert(id.to_owned(), attachment["digest"].clone())
                .is_none()
        );
    }
    assert_eq!(Value::Object(actual), before["exports"]);
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn old_browser_receipt_only_reopens_its_own_pinned_images() {
    let case = Case::boundary("browser");
    let (app, before) = active(&case).await;
    let original = effects::screenshots(&app, request(&before))
        .await
        .unwrap()
        .body;
    assert_eq!(original, before["listing"]);
    let id = original["items"][0]["artifact_id"]
        .as_str()
        .unwrap()
        .to_owned();
    let (_, bytes) = artifacts::download(&app, id.clone()).await.unwrap();
    assert!(bytes.starts_with(b"\x89PNG\r\n\x1a\n"));
    for (key, wrong) in [
        ("session_id", "other"),
        ("run_id", "other"),
        ("generation", "12"),
        ("report_id", "other"),
    ] {
        let mut stale = request(&before);
        stale.query.insert(key.into(), wrong.into());
        assert_eq!(
            effects::screenshots(&app, stale).await.unwrap_err().status,
            404
        );
    }
    app.write(move |db| {
        assert_eq!(
            db.execute(
                "DELETE FROM zeek_retention_pins WHERE target_id=? AND owner_kind='operation'",
                [id]
            )?,
            1
        );
        Ok(())
    })
    .await
    .unwrap();
    assert!(effects::screenshots(&app, request(&before)).await.is_err());
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn historical_screenshot_access_neither_creates_nor_substitutes_a_live_receipt() {
    let case = Case::boundary("browser");
    let (app, before) = active(&case).await;
    let process = before["report"]["process_id"].as_str().unwrap().to_owned();
    effects::screenshots(&app, request(&before)).await.unwrap();
    app.write(move |db| {
        let exists = db
            .prepare(
                "SELECT 1 FROM zeek_launches WHERE process_id=?1
             UNION ALL SELECT 1 FROM zeek_browser_checkpoints WHERE process_id=?1
             UNION ALL SELECT 1 FROM zeek_verification_evidence
               WHERE operation_id=(SELECT operation_id FROM zeek_processes WHERE id=?1)",
            )?
            .exists([&process])?;
        assert!(!exists);
        // The operational projection is intact but no longer has an original
        // sealed operation. It must not be accepted as either receipt format.
        assert_eq!(
            db.execute(
                "DELETE FROM zeek_history_owners WHERE table_name='zeek_operations'
               AND identity=(SELECT operation_id FROM zeek_processes WHERE id=?)",
                [&process],
            )?,
            1
        );
        Ok(())
    })
    .await
    .unwrap();
    assert_eq!(
        effects::screenshots(&app, request(&before))
            .await
            .unwrap_err()
            .status,
        404
    );
    app.shutdown().await.unwrap();
}
