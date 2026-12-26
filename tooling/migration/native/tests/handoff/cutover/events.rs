//! The old service's AUTOINCREMENT head survives retention, whereas a
//! converted profile can already contain events issued by the importer.
use super::*;
use rusqlite::Connection;
use sha2::{Digest, Sha256};

fn window(e: &Exercise) -> (u64, u64) {
    let snapshot = e.case.source.join("window.db");
    fs::copy(&e.backup, &snapshot).unwrap();
    let db = Connection::open(snapshot).unwrap();
    db.query_row(
        "SELECT (SELECT seq FROM sqlite_sequence WHERE name='zeek_events'),
            (SELECT coalesce(max(sequence),0) FROM zeek_events)",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )
    .unwrap()
}

#[test]
fn the_fenced_position_is_the_last_legacy_commit_without_import_events() {
    let e = Exercise::new();
    let (head, visible) = window(&e);
    assert!(head > 0 && visible == head);
    let state = service::prepare(e.request()).unwrap();
    assert_eq!(state["source_position"], head);
    assert_eq!(service::prepare(e.request()).unwrap(), state);
    assert_eq!(service::status(&e.case.target).unwrap(), state);
}

#[test]
fn removing_all_legacy_event_rows_does_not_reset_the_recorded_position() {
    let e = Exercise::with_source("cutover-pruned-events", None);
    let (head, visible) = window(&e);
    assert!(head > 0 && visible == 0);
    let binding = e.prepare();
    e.activate(&binding);
    let state = service::rollback(&e.case.target, &binding).unwrap();
    assert_eq!(state["source_position"], head);
    assert_eq!(state["source_retention_floor"], head);
    assert!(!e.marker().exists());
}

#[test]
fn an_event_head_behind_visible_history_cannot_fence_the_original_writer() {
    let e = Exercise::with_source("cutover-inconsistent-events", None);
    let failure = service::prepare(e.request()).unwrap_err();
    assert_eq!(failure.details["check"], "cutover_binding");
    assert!(!e.marker().exists());
    assert!(service::status(&e.case.target).is_err());
}

#[test]
fn an_earlier_binding_replays_without_inventing_a_legacy_position() {
    let e = Exercise::new();
    let initial = e.prepare();
    let mut db = Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    let tx = db.transaction().unwrap();
    let previous: String = tx
        .query_row(
            "SELECT json_remove(binding,'$.legacy_window') FROM zeek_cutover WHERE digest=?",
            [&initial],
            |r| r.get(0),
        )
        .unwrap();
    let digest = hex::encode(Sha256::digest(&previous));
    tx.execute(
        "UPDATE zeek_cutover SET binding=?,digest=?",
        [&previous, &digest],
    )
    .unwrap();
    tx.execute(
        "UPDATE zeek_cutover_history SET binding_digest=?",
        [&digest],
    )
    .unwrap();
    tx.commit().unwrap();
    drop(db);
    let marker = fs::read_to_string(e.marker()).unwrap();
    fs::write(e.marker(), marker.replace(&initial, &digest)).unwrap();
    let state = service::prepare(e.request()).unwrap();
    assert_eq!(state["binding_sha256"], digest);
    assert!(state["source_position"].is_null());
    assert!(state["projection_position"].as_u64().is_some());
    e.activate(&digest);
    assert_eq!(
        service::rollback(&e.case.target, &digest).unwrap()["stage"],
        "retired"
    );
    assert!(!e.marker().exists());
}
