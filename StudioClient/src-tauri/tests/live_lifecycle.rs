mod support;
use serde_json::{Value, json};
use std::time::Duration;
use support::{CoreFixture, request};
use tokio_util::sync::CancellationToken;

async fn finished(core: &CoreFixture, id: &str) -> Value {
    tokio::time::timeout(Duration::from_secs(45), async {
        loop {
            let job = core
                .call("getJob", vec![("job_id", id.into())], None, None)
                .await;
            match job["status"].as_str().unwrap() {
                "succeeded" => return job,
                "failed" | "cancelled" | "recovery_required" => panic!("Cleanup failed: {job}"),
                _ => tokio::time::sleep(Duration::from_millis(100)).await,
            }
        }
    })
    .await
    .expect("Lifecycle job completion")
}

#[tokio::test]
#[ignore = "Uses a temporary service profile and disposable project directories"]
async fn workspace_cascade_and_session_cleanup_use_versioned_idempotent_deletes() {
    let mut core = CoreFixture::start().await;
    let root = tempfile::tempdir().unwrap();
    let other = tempfile::tempdir().unwrap();
    std::fs::write(root.path().join("keep.txt"), "original project").unwrap();
    let workspace = core
        .call(
            "createWorkspace",
            vec![],
            Some(json!({ "root_path": root.path(), "name": "Disposable lifecycle fixture" })),
            None,
        )
        .await;
    let workspace_id = workspace["id"].as_str().unwrap();
    core.call(
        "createWorkspace",
        vec![],
        Some(json!({ "root_path": other.path() })),
        None,
    )
    .await;
    let archived = core
        .call(
            "patchWorkspace",
            vec![("workspace_id", workspace_id.into())],
            Some(json!({ "archived": true })),
            workspace["version"].as_u64(),
        )
        .await;
    assert_eq!(archived["archived"], true);
    let restored = core
        .call(
            "patchWorkspace",
            vec![("workspace_id", workspace_id.into())],
            Some(json!({ "archived": false })),
            archived["version"].as_u64(),
        )
        .await;
    assert_eq!(restored["archived"], false);
    let session = core
        .start_session(json!(workspace_id), "Check the lifecycle fixture")
        .await;
    let session_id = session["id"].as_str().unwrap();
    let title = core
        .call(
            "getSessionTitleJob",
            vec![("session_id", session_id.into())],
            None,
            None,
        )
        .await;
    finished(&core, title["id"].as_str().unwrap()).await;
    let cancel = CancellationToken::new();
    let mut page_request = request("listWorkspaces", vec![], None, None);
    page_request.query.insert("limit".into(), json!(1));
    let first = core.client.request(&page_request, &cancel).await.unwrap();
    assert!(first.data["next_cursor"].is_string());
    let fresh = core
        .call(
            "getWorkspace",
            vec![("workspace_id", workspace_id.into())],
            None,
            None,
        )
        .await;
    let deletion = request(
        "deleteWorkspace",
        vec![("workspace_id", workspace_id.into())],
        None,
        fresh["version"].as_u64(),
    );
    let removed = core.client.request(&deletion, &cancel).await.unwrap();
    assert_eq!(removed.status, 204);
    assert!(removed.data.is_null());
    assert_eq!(
        core.client
            .request(&deletion, &cancel)
            .await
            .unwrap()
            .status,
        204
    );
    let unavailable = core
        .client
        .request(
            &request(
                "getSession",
                vec![("session_id", session_id.into())],
                None,
                None,
            ),
            &cancel,
        )
        .await
        .unwrap_err();
    assert_eq!(unavailable.status, Some(404));
    page_request
        .query
        .insert("cursor".into(), first.data["next_cursor"].clone());
    page_request.query.insert(
        "snapshot_cursor".into(),
        first.data["snapshot_cursor"].clone(),
    );
    let expired = core
        .client
        .request(&page_request, &cancel)
        .await
        .unwrap_err();
    assert_eq!(expired.status, Some(410));
    assert_eq!(expired.code, "snapshot_expired");
    let mut maintenance = request("listSessions", vec![], None, None);
    maintenance.query.insert("deleted".into(), json!(true));
    maintenance
        .query
        .insert("workspace_id".into(), json!(workspace_id));
    let metadata = core
        .client
        .request(&maintenance, &cancel)
        .await
        .unwrap()
        .data;
    let tombstone = metadata["items"]
        .as_array()
        .unwrap()
        .iter()
        .find(|row| row["id"] == session_id)
        .unwrap();
    assert!(tombstone["deleted_at"].is_string());
    let cleanup_request = request(
        "deleteSession",
        vec![("session_id", session_id.into())],
        None,
        tombstone["version"].as_u64(),
    );
    let accepted = core
        .client
        .request(&cleanup_request, &cancel)
        .await
        .unwrap();
    assert_eq!(accepted.status, 202);
    let replay = core
        .client
        .request(&cleanup_request, &cancel)
        .await
        .unwrap();
    assert_eq!(replay.data["job_id"], accepted.data["job_id"]);
    let cleaned = finished(&core, accepted.data["job_id"].as_str().unwrap()).await;
    assert_eq!(cleaned["kind"], "session_delete");
    assert!(cleaned["result"]["deleted_messages"].as_u64().unwrap() >= 2);
    assert_eq!(
        std::fs::read_to_string(root.path().join("keep.txt")).unwrap(),
        "original project"
    );
    let registered = core
        .call(
            "createWorkspace",
            vec![],
            Some(json!({ "root_path": root.path() })),
            None,
        )
        .await;
    assert_ne!(registered["id"], workspace["id"]);
    assert_eq!(
        core.client
            .request(&deletion, &cancel)
            .await
            .unwrap()
            .status,
        204
    );
    assert_eq!(
        core.call(
            "getWorkspace",
            vec![("workspace_id", registered["id"].as_str().unwrap().into())],
            None,
            None
        )
        .await["deleted_at"],
        Value::Null
    );
}
