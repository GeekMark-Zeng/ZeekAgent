//! Real framework streams are retained as inactive deduplication receipts.
use super::*;
use rusqlite::Connection;
use serde_json::json;
use sha2::{Digest, Sha256};

const TABLE: &str = "zeek_stream_fragments";

fn candidate(case: &Case) -> Connection {
    Connection::open(case.target.join("native.sqlite3")).unwrap()
}

#[test]
fn sealed_legacy_fragments_never_enter_the_live_delivery_queue() {
    let case = Case::boundary("fragments");
    let result = case.import();
    let count = result["review"]["records"][TABLE].as_u64().unwrap();
    assert!(count >= 300);
    let db = candidate(&case);
    let n: u64 = db
        .query_row("SELECT count(*) FROM zeek_stream_fragments", [], |r| {
            r.get(0)
        })
        .unwrap();
    assert_eq!(
        n, 0,
        "archived envelopes cannot be new native delivery receipts"
    );
    let kept: u64 = db
        .query_row(
            "SELECT sum(row_count) FROM zeek_history_stream_chunks",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(kept, count);
    assert_eq!(case.import(), result);
}

fn change(mutator: impl FnOnce(&mut [Value])) -> Case {
    let case = Case::boundary("fragments");
    let entities = case.package.join("entities.ndjson");
    let mut rows: Vec<Value> = fs::read_to_string(&entities)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    let mut records: Vec<Value> = rows
        .iter()
        .filter(|r| r["table"] == TABLE)
        .map(|r| serde_json::from_str(r["entity_json"].as_str().unwrap()).unwrap())
        .collect();
    assert!(records.len() >= 300);
    mutator(&mut records);
    for (r, data) in rows.iter_mut().filter(|r| r["table"] == TABLE).zip(records) {
        let body = data.to_string();
        r["digest"] = json!(hex::encode(Sha256::digest(body.as_bytes())));
        r["entity_json"] = Value::String(body);
    }
    store(case, rows)
}

fn store(mut case: Case, rows: Vec<Value>) -> Case {
    let manifest = case.package.join("manifest.json");
    let entities = case.package.join("entities.ndjson");
    let mut data = Vec::new();
    for row in rows {
        serde_json::to_writer(&mut data, &row).unwrap();
        data.push(b'\n');
    }
    fs::write(entities, &data).unwrap();
    let mut metadata: Value = serde_json::from_slice(&fs::read(&manifest).unwrap()).unwrap();
    metadata["entities"]["sha256"] = json!(hex::encode(Sha256::digest(&data)));
    let review = serde_json::to_vec(&metadata).unwrap();
    case.digest = hex::encode(Sha256::digest(&review));
    fs::write(manifest, review).unwrap();
    case
}

#[test]
fn duplicate_event_identity_in_a_later_chunk_is_rejected_even_under_a_new_manifest() {
    let case = change(|records| {
        let first = records[0]["event_key"].clone();
        records.last_mut().unwrap()["event_key"] = first;
    });
    let error = history::import(&case.package, &case.target, &case.digest).unwrap_err();
    assert_eq!(history::diagnostic(&error)["check"], "fragment_owners");
}

#[test]
fn a_missing_model_owner_can_never_inherit_a_stream() {
    let case = change(|records| records[29]["attempt_id"] = json!("unknown-attempt"));
    let error = history::import(&case.package, &case.target, &case.digest).unwrap_err();
    assert_eq!(history::diagnostic(&error)["check"], "entities");
}

#[test]
fn swapped_fragment_ordinals_are_rejected_without_sorting_the_source() {
    let case = Case::boundary("fragments");
    let mut rows: Vec<Value> = fs::read_to_string(case.package.join("entities.ndjson"))
        .unwrap()
        .lines()
        .map(|r| serde_json::from_str(r).unwrap())
        .collect();
    let start = rows.iter().position(|r| r["table"] == TABLE).unwrap();
    rows.swap(start, start + 1);
    let case = store(case, rows);
    let error = history::import(&case.package, &case.target, &case.digest).unwrap_err();
    assert_eq!(history::diagnostic(&error)["check"], "entities");
}

#[test]
fn unsupported_digest_formats_are_not_promoted_to_native_receipts() {
    let case = change(|records| records[0]["digest"] = json!("unknown"));
    let error = history::import(&case.package, &case.target, &case.digest).unwrap_err();
    assert_eq!(history::diagnostic(&error)["check"], "entities");
}

#[test]
fn a_corrupted_chunk_prevents_reopening_the_reviewed_archive() {
    let case = Case::boundary("fragments");
    let report = case.import();
    let rows=candidate(&case).execute(
        "UPDATE zeek_history_stream_chunks SET stored=zeroblob(length(stored)) WHERE first_row=1",[]
    ).unwrap();
    assert_eq!(rows, 1);
    assert!(
        history::Inspection::open(&case.target, report["review_sha256"].as_str().unwrap()).is_err()
    );
    assert!(history::import(&case.package, &case.target, &case.digest).is_err());
}

#[test]
fn deleting_one_source_attempt_retires_its_private_chunk_rows() {
    let case = Case::boundary("fragments");
    case.import();
    let db = candidate(&case);
    db.execute_batch("PRAGMA foreign_keys=ON").unwrap();
    assert_eq!(
        db.execute(
            "DELETE FROM zeek_history_rows WHERE table_name='zeek_attempts' AND ordinal=(
           SELECT owner_ordinal FROM zeek_history_stream_chunks WHERE first_row=1)",
            []
        )
        .unwrap(),
        1
    );
    assert!(
        !db.prepare("SELECT 1 FROM zeek_history_stream_chunks")
            .unwrap()
            .exists([])
            .unwrap()
    );
    assert!(
        !db.prepare("PRAGMA foreign_key_check")
            .unwrap()
            .exists([])
            .unwrap()
    );
}
