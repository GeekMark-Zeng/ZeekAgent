use serde_json::json;
use zeekagent_storage::{Store, artifacts, rusqlite::params};

#[tokio::test]
async fn a_hard_link_cannot_split_directory_ownership_or_wal_state() {
    let one = tempfile::tempdir().unwrap();
    let other = tempfile::tempdir().unwrap();
    Store::open(one.path().to_owned())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    std::fs::hard_link(
        one.path().join("native.sqlite3"),
        other.path().join("native.sqlite3"),
    )
    .unwrap();
    assert!(Store::open(other.path().to_owned()).await.is_err());
}

#[tokio::test]
async fn missing_tables_at_the_right_revision_cannot_report_readiness() {
    let one = tempfile::tempdir().unwrap();
    Store::open(one.path().to_owned())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    let db =
        zeekagent_storage::rusqlite::Connection::open(one.path().join("native.sqlite3")).unwrap();
    db.execute("DROP TABLE zeek_artifacts", []).unwrap();
    drop(db);
    assert!(Store::open(one.path().to_owned()).await.is_err());
}

#[tokio::test]
async fn upload_to_missing_session_does_not_leave_an_untracked_blob() {
    let tmp = tempfile::tempdir().unwrap();
    let db = Store::open(tmp.path().to_owned()).await.unwrap();
    let err = artifacts::upload(
        &db,
        json!({"session_id":"missing"}),
        "a",
        b"private".to_vec(),
        "text/plain".into(),
    )
    .await
    .unwrap_err();
    assert_eq!(err.status, 404);
    assert!(!tmp.path().join("blobs").exists());
    db.shutdown().await.unwrap();
}

#[tokio::test]
async fn orphaned_metadata_cannot_authorize_downloading_an_artifact() {
    let tmp = tempfile::tempdir().unwrap();
    let db = Store::open(tmp.path().to_owned()).await.unwrap();
    let resp = artifacts::upload(
        &db,
        json!({}),
        "a",
        b"private".to_vec(),
        "text/plain".into(),
    )
    .await
    .unwrap();
    let id = resp.body["id"].as_str().unwrap().to_owned();
    db.write(|tx|{
        tx.execute("UPDATE zeek_artifacts SET snapshot_json=json_set(snapshot_json,'$.origin.session_id',?)",
            params!["missing"])?;
        Ok(())
    }).await.unwrap();
    let err = artifacts::download(&db, id).await.unwrap_err();
    assert_eq!(err.status, 404);
    db.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_legacy_database_is_rejected_without_a_candidate_side_effect() {
    let tmp = tempfile::tempdir().unwrap();
    let db = tmp.path().join("zeek.db");
    std::fs::write(&db, b"existing profile").unwrap();
    let opened = Store::open(tmp.path().to_owned()).await;
    let err = opened
        .err()
        .expect("must reject an existing legacy profile");
    assert_eq!(err.details["reason"], "database_incompatible");
    assert_eq!(std::fs::read(db).unwrap(), b"existing profile");
    assert_eq!(std::fs::read_dir(tmp.path()).unwrap().count(), 1);
}

#[tokio::test]
async fn dropping_the_last_client_keeps_the_profile_exclusive_until_work_settles() {
    use std::sync::Arc;
    let root = tempfile::tempdir().unwrap();
    let db = Arc::new(Store::open(root.path().to_owned()).await.unwrap());
    let (started, wait) = tokio::sync::oneshot::channel();
    let (end, release) = tokio::sync::oneshot::channel();
    let consumer = tokio::spawn(async move {
        db.write(move |_| {
            started.send(()).unwrap();
            release.blocking_recv().unwrap();
            Ok(())
        })
        .await
    });
    wait.await.unwrap();
    consumer.abort();
    assert!(consumer.await.unwrap_err().is_cancelled());
    let err = Store::open(root.path().to_owned())
        .await
        .err()
        .expect("writer must retain the lease");
    end.send(()).unwrap();
    assert_eq!(err.details["reason"], "data_directory_busy");
    tokio::time::timeout(std::time::Duration::from_secs(3), async {
        loop {
            if let Ok(service) = Store::open(root.path().to_owned()).await {
                service.shutdown().await.unwrap();
                break;
            }
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
}
