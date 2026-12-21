//! Explicit cross-runtime acceptance. Only the fixture generator uses Python.

use std::{fs, path::Path, process::Command, sync::OnceLock};

use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use zeekagent_history::{Error, History, Manifest};

#[derive(Clone)]
struct Case {
    manifest: Manifest,
    bytes: Vec<u8>,
    session: String,
    run: String,
}

fn fixture() -> &'static Case {
    static CAPTURE: OnceLock<Case> = OnceLock::new();
    CAPTURE.get_or_init(|| {
        let repo = Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(3)
            .unwrap();
        let python = if cfg!(windows) {
            ".venv/Scripts/python.exe"
        } else {
            ".venv/bin/python"
        };
        let temp = tempfile::tempdir().unwrap();
        let src = temp.path().join("src");
        let command = Command::new(repo.join(python))
            .current_dir(repo)
            .args(["-I", "-B", "tests/compatibility/rust_history/current26.py"])
            .arg(&src)
            .status()
            .expect("prepare the project's locked Python environment first");
        assert!(command.success());
        let manifest =
            serde_json::from_slice(&fs::read(src.join("manifest.json")).unwrap()).unwrap();
        let bytes = fs::read(src.join("records.ndjson")).unwrap();
        let record: Value =
            serde_json::from_slice(bytes.split(|b| *b == b'\n').next().unwrap()).unwrap();
        let run = record["snapshot"]["id"].as_str().unwrap().to_owned();
        let session = record["snapshot"]["session_id"]
            .as_str()
            .unwrap()
            .to_owned();
        // The candidate must not depend on live source files or the framework once imported.
        temp.close().unwrap();
        Case {
            manifest,
            bytes,
            session,
            run,
        }
    })
}

impl Case {
    fn import(&self, db: Connection) -> Result<History, Error> {
        History::import(db, self.manifest.clone(), &self.bytes[..])
    }

    fn changed(&self, mut change: impl FnMut(&mut Value)) -> Self {
        let mut other = self.clone();
        other.bytes.clear();
        for line in self.bytes.split_inclusive(|ch| *ch == b'\n') {
            let mut entry: Value = serde_json::from_slice(line).unwrap();
            change(&mut entry);
            serde_json::to_writer(&mut other.bytes, &entry).unwrap();
            other.bytes.push(b'\n');
        }
        // Deliberately refresh the transfer digest to exercise semantic checks separately.
        other.manifest.archive_sha256 = hex::encode(Sha256::digest(&other.bytes));
        other
    }
}

#[test]
fn settles_the_existing_ask_user_tool_result_once_across_restart() {
    let case = fixture();
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("history.db");
    let mut history = case.import(Connection::open(&path).unwrap()).unwrap();
    let bound = history.boundary(&case.session, &case.run).unwrap();
    let step = history.apply_answer(&bound).unwrap();
    assert_eq!(step.result.tool_call_id, "call_1");
    assert_eq!(step.result.answer, "Keep the note as it is.");
    assert_eq!(step.completed.len(), 1);
    drop(history);

    let mut next =
        History::reopen(Connection::open(&path).unwrap(), case.manifest.clone()).unwrap();
    assert!(next.applied_answer(&bound).unwrap().unwrap() == step);
    assert!(matches!(
        next.apply_answer(&bound),
        Err(Error::AlreadyApplied)
    ));
    drop(next);
    let mut repeated = case.import(Connection::open(&path).unwrap()).unwrap();
    assert!(matches!(
        repeated.apply_answer(&bound),
        Err(Error::AlreadyApplied)
    ));
}

#[test]
fn an_interrupted_transfer_leaves_no_accepted_rows_and_can_be_reimported() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("history.db");
    let mut cut = fixture().clone();
    cut.bytes.pop();
    assert!(matches!(
        cut.import(Connection::open(&path).unwrap()),
        Err(Error::Format)
    ));
    let db = Connection::open(&path).unwrap();
    let rows: i64 = db
        .query_row("SELECT count(*) FROM sqlite_schema", [], |r| r.get(0))
        .unwrap();
    assert_eq!(rows, 0);
    assert!(fixture().import(db).is_ok());
}

#[test]
fn a_cross_namespace_parent_is_not_a_valid_ancestor() {
    let case = fixture().changed(|row| {
        if row["kind"] == "checkpoint" && row["metadata"]["step"] == 0 {
            row["parent_id"] = json!("00000000-0000-0000-0000-000000000000");
        }
    });
    assert!(matches!(
        case.import(Connection::open_in_memory().unwrap()),
        Err(Error::Identity)
    ));
}

#[test]
fn unknown_framework_types_block_the_import() {
    let case = fixture().changed(|row| {
        if row["channel"] == "__interrupt__" {
            row["payload"]["value"][0]["$zeek.legacy"] = json!("FutureInterrupt");
        }
    });
    assert!(matches!(
        case.import(Connection::open_in_memory().unwrap()),
        Err(Error::Format)
    ));
}

#[test]
fn an_uncertain_write_blocks_even_an_already_queued_answer() {
    let case = fixture().changed(|row| {
        if row["category"] == "operation" {
            row["snapshot"]["status"] = json!("unknown");
        }
    });
    let mut history = case.import(Connection::open_in_memory().unwrap()).unwrap();
    let bound = history.boundary(&case.session, &case.run).unwrap();
    assert!(matches!(history.apply_answer(&bound), Err(Error::Blocked)));
    assert!(history.applied_answer(&bound).unwrap().is_none());
}

#[test]
fn replay_rejects_a_foreign_session() {
    let case = fixture();
    let history = case.import(Connection::open_in_memory().unwrap()).unwrap();
    assert!(matches!(
        history.boundary("other", &case.run),
        Err(Error::Identity)
    ));
}

#[test]
fn replay_rejects_a_stale_run_generation() {
    let case = fixture();
    let mut history = case.import(Connection::open_in_memory().unwrap()).unwrap();
    let mut bound = history.boundary(&case.session, &case.run).unwrap();
    bound.generation += 1;
    assert!(matches!(history.apply_answer(&bound), Err(Error::Identity)));
}

#[test]
fn pending_answers_are_taken_from_durable_input_not_the_queue_alone() {
    let case = fixture().changed(|row| {
        if row["category"] == "input" {
            row["snapshot"]["input"]["content_blocks"][0]["text"] = json!("Different answer");
        }
    });
    let mut history = case.import(Connection::open_in_memory().unwrap()).unwrap();
    let bound = history.boundary(&case.session, &case.run).unwrap();
    assert!(matches!(history.apply_answer(&bound), Err(Error::Identity)));
}

#[test]
fn a_changed_send_cannot_assign_an_answer_to_a_previous_file_write() {
    let case = fixture().changed(|row| {
        if let Some(calls) =
            row.pointer_mut("/payload/value/channel_values/__pregel_tasks/0/data/1")
            && calls[0]["name"] == "ask_user"
        {
            calls[0]["id"] = json!("call_0");
        }
    });
    let mut history = case.import(Connection::open_in_memory().unwrap()).unwrap();
    let bound = history.boundary(&case.session, &case.run).unwrap();
    assert!(matches!(history.apply_answer(&bound), Err(Error::Identity)));
}
