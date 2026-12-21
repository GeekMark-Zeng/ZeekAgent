use std::collections::BTreeMap;

use rusqlite::Connection;
use serde_json::json;
use sha2::{Digest, Sha256};
use zeekagent_history::{Error, FORMAT, History, Manifest};

fn checkpoint() -> (Manifest, String) {
    let reference = json!({
        "thread_id":"thread",
        "checkpoint_ns":"",
        "checkpoint_id":"point",
        "graph_version":"zeek-agent-v2",
        "config_digest":format!("sha256:{}", "ab".repeat(32))
    });
    let run = json!({
        "kind":"run",
        "snapshot":{
            "id":"run","session_id":"session","status":"paused","version":2,"generation":1,
            "thread_id":"thread","config_digest":reference["config_digest"],
            "checkpoint_ref":reference,"graph_version":"zeek-agent-v2","checkpoint_sync":"confirmed"
        },
        "requires_review":false,"owns_slot":true
    });
    let point = json!({
        "kind":"checkpoint",
        "key":{"thread_id":"thread","checkpoint_id":"point","checkpoint_ns":""},
        "metadata":{"step":1},
        "parent_id":null,
        "payload":{
            "encoding":"msgpack","source_digest":"aa".repeat(32),
            "value":{"v":4,"id":"point","channel_values":{},"channel_versions":{},"versions_seen":{}}
        }
    });
    let data = format!("{run}\n{point}\n");
    let manifest = Manifest {
        format: FORMAT.to_owned(),
        revision: "current-26".to_owned(),
        framework: BTreeMap::from([
            ("langgraph".into(), "1.3.3".into()),
            ("langgraph-checkpoint".into(), "4.3.2".into()),
            ("langgraph-checkpoint-sqlite".into(), "3.2.0".into()),
        ]),
        source_sha256: "12".repeat(32),
        archive_sha256: hex::encode(Sha256::digest(&data)),
        counts: BTreeMap::from([("run".into(), 1), ("checkpoint".into(), 1)]),
    };
    (manifest, data)
}

#[test]
fn a_populated_database_is_not_a_migration_target() {
    let (manifest, data) = checkpoint();
    let db = Connection::open_in_memory().unwrap();
    db.execute_batch("CREATE TABLE zeek_runs(id TEXT)").unwrap();
    assert!(matches!(
        History::import(db, manifest, data.as_bytes()),
        Err(Error::Destination)
    ));
}

#[test]
fn rejects_an_unverified_framework() {
    let (mut manifest, data) = checkpoint();
    manifest
        .framework
        .insert("langgraph".into(), "other".into());
    assert!(matches!(
        History::import(
            Connection::open_in_memory().unwrap(),
            manifest,
            data.as_bytes()
        ),
        Err(Error::Format)
    ));
}

#[test]
fn payload_bytes_must_match_the_separately_supplied_manifest() {
    let (manifest, data) = checkpoint();
    let modified = data.replace("paused", "failed");
    assert!(matches!(
        History::import(
            Connection::open_in_memory().unwrap(),
            manifest,
            modified.as_bytes()
        ),
        Err(Error::Integrity)
    ));
}

#[test]
fn a_paused_task_is_not_resumed_by_import() {
    let (manifest, data) = checkpoint();
    let mut history = History::import(
        Connection::open_in_memory().unwrap(),
        manifest,
        data.as_bytes(),
    )
    .unwrap();
    let boundary = history.boundary("session", "run").unwrap();
    assert!(matches!(
        history.apply_answer(&boundary),
        Err(Error::Blocked)
    ));
    assert!(history.applied_answer(&boundary).unwrap().is_none());
}

#[test]
fn an_external_change_after_import_invalidates_the_verified_boundary() {
    let (manifest, data) = checkpoint();
    let folder = tempfile::tempdir().unwrap();
    let dest = folder.path().join("archive.db");
    let history =
        History::import(Connection::open(&dest).unwrap(), manifest, data.as_bytes()).unwrap();
    let other = Connection::open(&dest).unwrap();
    other
        .execute("DELETE FROM records WHERE kind='checkpoint'", [])
        .unwrap();
    assert!(matches!(
        history.boundary("session", "run"),
        Err(Error::Integrity)
    ));
}
