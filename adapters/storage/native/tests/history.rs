//! Native backup tests use disposable keys and isolated profiles only.
use base64::{Engine as _, engine::general_purpose::URL_SAFE};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{fs, path::PathBuf};
use zeekagent_credentials::Master;
use zeekagent_storage::{
    Call, Store,
    history::{self, BackupKey},
};

fn key(value: u8) -> BackupKey {
    BackupKey::External(Master::from_encoded(&URL_SAFE.encode([value; 32])).unwrap())
}

struct Source {
    _root: tempfile::TempDir,
    path: PathBuf,
    sealed: PathBuf,
    restored: PathBuf,
    epoch: String,
}
impl Source {
    async fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("profile");
        let store = Store::open(path.clone()).await.unwrap();
        let epoch = store.epoch().to_owned();
        let mut req = Call::new("event");
        req.epoch = epoch.clone();
        store
            .write(move |db| {
                zeekagent_storage::emit(
                    db,
                    &req,
                    "message.completed",
                    json!({"message_id":"retained"}),
                    json!({}),
                )?;
                Ok(())
            })
            .await
            .unwrap();
        store.shutdown().await.unwrap();
        fs::write(path.join("config.yaml"), b"settings: {}\n").unwrap();
        let dir = path.join("blobs");
        fs::create_dir(&dir).unwrap();
        let data = vec![0x7b; 1024 * 1024 + 7];
        fs::write(dir.join(hex::encode(Sha256::digest(&data))), data).unwrap();
        Self {
            path,
            epoch,
            sealed: root.path().join("sealed"),
            restored: root.path().join("candidate"),
            _root: root,
        }
    }
    fn backup(&self) -> String {
        history::backup(&self.path, &self.sealed, &key(21)).unwrap()["backup_sha256"]
            .as_str()
            .unwrap()
            .to_owned()
    }
    fn restore(&self) -> String {
        let value =
            history::restore(&self.sealed, &self.restored, &self.backup(), &key(21)).unwrap();
        assert_eq!(value["stage"], "review");
        value["review_sha256"].as_str().unwrap().to_owned()
    }
}

#[tokio::test]
async fn restore_rotates_the_epoch_and_requires_review_before_serving() {
    let source = Source::new().await;
    let review = source.restore();
    assert!(Store::open(source.restored.clone()).await.is_err());
    assert_eq!(
        history::status(&source.restored).unwrap()["stage"],
        "review"
    );
    assert!(history::activate(&source.restored, &source.epoch).is_err());
    history::activate(&source.restored, &review).unwrap();
    let store = Store::open(source.restored.clone()).await.unwrap();
    assert_ne!(store.epoch(), source.epoch);
    let event: String = store
        .read(|db| {
            Ok(db.query_row(
                "SELECT epoch FROM zeek_events WHERE
        json_extract(payload_json,'$.message_id')='retained'",
                [],
                |r| r.get(0),
            )?)
        })
        .await
        .unwrap();
    assert_eq!(event, store.epoch());
    store.shutdown().await.unwrap();
    let untouched = Store::open(source.path).await.unwrap();
    assert_eq!(untouched.epoch(), source.epoch);
    untouched.shutdown().await.unwrap();
}

#[tokio::test]
async fn missing_or_wrong_backup_keys_never_publish_a_candidate() {
    let source = Source::new().await;
    let digest = source.backup();
    assert!(history::validate_backup(&source.sealed, &digest, &key(21)).is_ok());
    assert!(history::restore(&source.sealed, &source.restored, &digest, &key(22)).is_err());
    assert!(!source.restored.exists());
}

#[tokio::test]
async fn corruption_of_an_authenticated_file_is_detected_before_publication() {
    let source = Source::new().await;
    let digest = source.backup();
    let path = source.sealed.join("00000000.bin");
    let mut bytes = fs::read(&path).unwrap();
    assert!(bytes.len() > 1024 * 1024);
    bytes[1024 * 1024 + 30] ^= 1;
    fs::write(path, bytes).unwrap();
    assert!(history::restore(&source.sealed, &source.restored, &digest, &key(21)).is_err());
    assert!(!source.restored.exists());
}

#[tokio::test]
async fn a_profile_with_an_active_owner_cannot_be_backed_up() {
    let source = Source::new().await;
    let store = Store::open(source.path.clone()).await.unwrap();
    assert!(history::backup(&source.path, &source.sealed, &key(21)).is_err());
    assert!(!source.sealed.exists());
    store.shutdown().await.unwrap();
}

#[tokio::test]
async fn altered_restored_settings_invalidate_the_review() {
    let source = Source::new().await;
    let digest = source.restore();
    fs::write(
        source.restored.join("config.yaml"),
        b"settings: {memory: {retrieval_enabled: false}}",
    )
    .unwrap();
    assert!(history::activate(&source.restored, &digest).is_err());
    assert_eq!(
        history::status(&source.restored).unwrap()["stage"],
        "review"
    );
}

#[tokio::test]
async fn a_clean_shutdown_after_pooled_reads_can_be_backed_up_without_touching_the_wal() {
    let root = tempfile::tempdir().unwrap();
    let profile = root.path().join("source");
    let service = Store::open(profile.clone()).await.unwrap();
    service
        .read(|db| {
            let _: String =
                db.query_row("SELECT epoch FROM native_profile", [], |row| row.get(0))?;
            Ok(())
        })
        .await
        .unwrap();
    let epoch = service.epoch().to_owned();
    service.write(move|db|{
        db.execute("WITH RECURSIVE stream(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM stream WHERE i<1024)
            INSERT INTO zeek_events(event_id,epoch,type,committed_at,payload_json)
            SELECT printf('event_%d',i),?,'message.completed','2026-12-01T11:30:00Z',
                json_object('message_id',hex(zeroblob(2100))) FROM stream",[epoch])?;
        Ok(())
    }).await.unwrap();
    service
        .read(|db| {
            let count: i64 =
                db.query_row("SELECT count(*) FROM zeek_events", [], |row| row.get(0))?;
            assert_eq!(count, 1024);
            Ok(())
        })
        .await
        .unwrap();
    service.shutdown().await.unwrap();
    let wal = profile.join("native.sqlite3-wal");
    assert!(fs::metadata(&wal).map_or(!wal.exists(), |metadata| metadata.len() == 0));
    history::backup(&profile, &root.path().join("sealed"), &key(27)).unwrap();
}
