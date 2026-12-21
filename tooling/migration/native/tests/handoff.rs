//! Cross-runtime tests must use the locked legacy framework, never a hand-built graph.
use serde_json::Value;
use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
};
use zeekagent_storage::{Store, history};

struct Case {
    _directory: tempfile::TempDir,
    package: PathBuf,
    digest: String,
    target: PathBuf,
    source: PathBuf,
}
impl Case {
    fn new() -> Self {
        Self::build(false)
    }
    fn build(finished: bool) -> Self {
        Self::boundary(if finished { "--finished" } else { "answer" })
    }
    fn boundary(state: &str) -> Self {
        let repo = Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(3)
            .unwrap();
        let python = if cfg!(windows) {
            ".venv/Scripts/python.exe"
        } else {
            ".venv/bin/python"
        };
        let dir = tempfile::tempdir().unwrap();
        let source = dir.path().join("original");
        let status = Command::new(repo.join(python))
            .current_dir(repo)
            .args(["-I", "-B", "tests/compatibility/rust_history/profile.py"])
            .arg(&source)
            .arg(state)
            .status()
            .unwrap();
        assert!(status.success());
        Self {
            package: source.join("package"),
            digest: fs::read_to_string(source.join("transfer.sha256")).unwrap(),
            target: dir.path().join("candidate"),
            source,
            _directory: dir,
        }
    }
    fn import(&self) -> Value {
        history::import(&self.package, &self.target, &self.digest).unwrap()
    }
}

#[tokio::test]
async fn review_is_repeatable_and_never_activates_pending_work() {
    let case = Case::new();
    let original = fs::read(case.source.join("stopped.db")).unwrap();
    let report = case.import();
    assert_eq!(report["stage"], "review");
    assert_eq!(report["review"]["graph"]["checkpoint"], 19);
    assert_eq!(report["review"]["graph"]["write"], 82);
    assert_eq!(report["review"]["checkpoints"], 5);
    assert_eq!(report, case.import());
    assert_eq!(report, history::status(&case.target).unwrap());
    let digest = report["review_sha256"].as_str().unwrap();
    assert!(history::activate(&case.target, digest).is_err());
    assert!(Store::open(case.target.clone()).await.is_err());
    assert_eq!(original, fs::read(case.source.join("stopped.db")).unwrap());
}

fn ask(operation: &str, id: &str, parameter: &str) -> zeekagent_storage::Call {
    let mut req = zeekagent_storage::Call::new(operation);
    req.path.insert(parameter.to_owned(), id.to_owned());
    req
}
async fn read(view: &history::Inspection, request: zeekagent_storage::Call) -> Value {
    let name = request.operation.clone();
    view.read(request)
        .await
        .unwrap_or_else(|e| panic!("{name}: {e:?}"))
        .body
}

#[tokio::test]
async fn review_opens_original_conversation_and_diff_without_live_files() {
    let case = Case::new();
    let report = case.import();
    fs::write(
        case.source.join("project/note.txt"),
        "Changed after transfer.",
    )
    .unwrap();
    let view =
        history::Inspection::open(&case.target, report["review_sha256"].as_str().unwrap()).unwrap();
    let workspaces = read(&view, zeekagent_storage::Call::new("listWorkspaces")).await;
    let workspace = workspaces["items"][0]["id"].as_str().unwrap();
    let mut list = zeekagent_storage::Call::new("listSessions");
    list.query.insert("workspace_id".into(), workspace.into());
    let sessions = read(&view, list).await;
    let session = sessions["items"][0]["id"].as_str().unwrap();
    let messages = read(&view, ask("listMessages", session, "session_id")).await;
    assert!(
        messages["items"]
            .as_array()
            .unwrap()
            .iter()
            .any(|entry| entry["role"] == "user")
    );
    let checkpoints = read(&view, ask("listCheckpoints", session, "session_id")).await;
    let latest = &checkpoints["items"][0];
    assert_eq!(latest["superstep"], 4);
    assert_eq!(latest["recoverable"], false);
    let run = latest["source_run_id"].as_str().unwrap();
    let mut details = ask("getCheckpointDetails", session, "session_id");
    details.path.insert(
        "checkpoint_id".into(),
        latest["checkpoint_ref"]["checkpoint_id"]
            .as_str()
            .unwrap()
            .into(),
    );
    details.query.insert("run_id".into(), run.into());
    details.query.insert("section".into(), "paths".into());
    assert_eq!(read(&view, details).await["total"], 0);
    let snapshot = read(&view, ask("getRunSnapshot", run, "run_id")).await;
    assert_eq!(snapshot["run"]["id"], run);
    let changes = read(&view, ask("getRunChanges", run, "run_id")).await;
    assert_eq!(changes["files"][0]["path"], "note.txt", "{changes}");
    let mut diff = ask("getRunChangeDiff", run, "run_id");
    diff.query.insert("path".into(), "note.txt".into());
    let data = read(&view, diff).await;
    assert!(
        data.to_string().contains("First committed attachment."),
        "{data}"
    );
    assert!(!data.to_string().contains("Changed after transfer."));
    assert!(view.read(ask("cancelRun", run, "run_id")).await.is_err());
}

#[tokio::test]
async fn one_admitted_answer_advances_once_without_replaying_a_write() {
    let case = Case::new();
    let report = case.import();
    let contents = fs::read(case.package.join("checkpoints.ndjson")).unwrap();
    let fact: Value =
        serde_json::from_slice(contents.split(|c| *c == b'\n').next().unwrap()).unwrap();
    let run = fact["snapshot"]["id"].as_str().unwrap();
    let session = fact["snapshot"]["session_id"].as_str().unwrap();
    let digest = report["review_sha256"].as_str().unwrap();
    let note = case.source.join("project/note.txt");
    let original = fs::metadata(&note).unwrap().modified().unwrap();
    let next = history::apply_answer(&case.package, &case.target, digest, session, run).unwrap();
    assert_eq!(next["review"]["applied_answers"], 1);
    let current = next["review_sha256"].as_str().unwrap();
    assert_ne!(current, digest);
    assert!(history::apply_answer(&case.package, &case.target, current, session, run).is_err());
    assert_eq!(next, case.import());
    assert_eq!(original, fs::metadata(&note).unwrap().modified().unwrap());
    let view = history::Inspection::open(&case.target, current).unwrap();
    let snapshot = read(&view, ask("getRunSnapshot", run, "run_id")).await;
    assert_eq!(snapshot["questions"][0]["status"], "answered");
    assert_eq!(snapshot["inputs"][0]["status"], "applied");
    assert_eq!(snapshot["run"]["status"], "recovery_required");
    let shown = snapshot["messages"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|m| {
            m["role"] == "user" && m["content_blocks"][0]["text"] == "Keep the note as it is."
        })
        .count();
    assert_eq!(shown, 1);
}

#[tokio::test]
async fn a_finished_profile_starts_only_after_the_matching_review() {
    let case = Case::build(true);
    let report = case.import();
    let current = report["review_sha256"].as_str().unwrap();
    assert_eq!(report["review"]["blockers"], serde_json::json!([]));
    assert!(history::activate(&case.target, &case.digest).is_err());
    assert_eq!(
        history::activate(&case.target, current).unwrap()["stage"],
        "activated"
    );
    let store = Store::open(case.target.clone()).await.unwrap();
    let runs = store
        .read(|db| {
            Ok(db.query_row(
                "SELECT count(*) FROM zeek_runs WHERE status='succeeded'",
                [],
                |r| r.get::<_, i64>(0),
            )?)
        })
        .await
        .unwrap();
    assert_eq!(runs, 1);
    store.shutdown().await.unwrap();
    assert!(history::import(&case.package, &case.target, &case.digest).is_err());
}

#[test]
fn every_supported_revision_imports_with_its_original_memory_and_graph() {
    let repo = Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(3)
        .unwrap();
    let python = if cfg!(windows) {
        ".venv/Scripts/python.exe"
    } else {
        ".venv/bin/python"
    };
    let dir = tempfile::tempdir().unwrap();
    let ok = Command::new(repo.join(python))
        .current_dir(repo)
        .args(["-I", "-B", "tests/compatibility/rust_history/profile.py"])
        .arg(dir.path())
        .arg("--all-revisions")
        .status()
        .unwrap();
    assert!(ok.success());
    for rev in 10..=26 {
        let root = dir.path().join(rev.to_string());
        let target = root.join("native");
        let digest = fs::read_to_string(root.join("transfer.sha256")).unwrap();
        let summary = history::import(&root.join("package"), &target, &digest)
            .unwrap_or_else(|e| panic!("current-{rev}: {e:?}"));
        let report = &summary["review"];
        assert_eq!(report["source_revision"], format!("current-{rev}"));
        assert_eq!(report["graph"]["checkpoint"], 1);
        assert_eq!(report["records"]["store"], 1);
        let db = rusqlite::Connection::open_with_flags(
            target.join("native.sqlite3"),
            rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
        )
        .unwrap();
        let memory: String = db
            .query_row(
                "SELECT entity_json FROM zeek_history_rows WHERE table_name='store'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert!(memory.contains("memory"));
    }
}

#[test]
fn replacing_the_workspace_after_review_prevents_activation() {
    let case = Case::build(true);
    let report = case.import();
    let root = case.source.join("project");
    fs::rename(&root, case.source.join("prior-workspace")).unwrap();
    fs::create_dir(&root).unwrap();
    assert!(history::activate(&case.target, report["review_sha256"].as_str().unwrap()).is_err());
    assert_eq!(history::status(&case.target).unwrap()["stage"], "review");
}

#[test]
fn a_config_resource_added_after_review_cannot_enable_new_authority() {
    let case = Case::build(true);
    let report = case.import();
    fs::write(case.target.join("mcp.json"), r#"{"mcpServers":{}}"#).unwrap();
    assert!(history::activate(&case.target, report["review_sha256"].as_str().unwrap()).is_err());
}

#[test]
fn a_shortened_source_stream_restarts_only_from_the_same_complete_manifest() {
    let case = Case::build(true);
    let entities = case.package.join("entities.ndjson");
    let original = fs::read(&entities).unwrap();
    let end = original.iter().position(|b| *b == b'\n').unwrap() + 1;
    fs::write(&entities, &original[..end]).unwrap();
    assert!(history::import(&case.package, &case.target, &case.digest).is_err());
    assert_eq!(history::status(&case.target).unwrap()["stage"], "loading");
    assert!(history::import(&case.package, &case.target, &"0".repeat(64)).is_err());
    fs::write(entities, original).unwrap();
    assert_eq!(case.import()["review"]["records"]["zeek_sessions"], 1);
}

#[test]
fn unsupported_business_tables_fail_even_when_the_manifest_hash_matches() {
    use sha2::{Digest, Sha256};
    let case = Case::build(true);
    let file = case.package.join("manifest.json");
    let mut data: Value = serde_json::from_slice(&fs::read(&file).unwrap()).unwrap();
    data["entities"]["counts"]["zeek_unrecognized_effects"] = serde_json::json!(0);
    let raw = serde_json::to_vec(&data).unwrap();
    let digest = hex::encode(Sha256::digest(&raw));
    fs::write(file, raw).unwrap();
    assert!(history::import(&case.package, &case.target, &digest).is_err());
}

async fn held(state: &str) -> Result<(), String> {
    let case = Case::boundary(state);
    let report = case.import();
    let review = report["review_sha256"].as_str().unwrap();
    let contents = fs::read(case.package.join("checkpoints.ndjson")).unwrap();
    let record: Value =
        serde_json::from_slice(contents.split(|c| *c == b'\n').next().unwrap()).unwrap();
    let run = record["snapshot"]["id"].as_str().unwrap();
    let session = record["snapshot"]["session_id"].as_str().unwrap();
    assert!(history::apply_answer(&case.package, &case.target, review, session, run).is_err());
    assert!(history::activate(&case.target, review).is_err());
    let view = history::Inspection::open(&case.target, review).map_err(|e| e.to_string())?;
    let saved = read(&view, ask("getRunSnapshot", run, "run_id")).await;
    assert_eq!(saved["run"]["status"], state);
    if state == "waiting_approval" {
        assert_eq!(saved["approvals"][0]["status"], "pending");
        assert!(!saved.to_string().contains("No permission yet."));
    }
    if state == "recovery_required" {
        assert!(
            report["review"]["blockers"]
                .as_array()
                .unwrap()
                .contains(&serde_json::json!("unsettled_effects"))
        );
    }
    Ok(())
}

#[tokio::test]
async fn a_paused_model_is_never_retried_implicitly() {
    held("paused").await.unwrap();
}
#[tokio::test]
async fn a_pending_approval_stays_bound_and_unapproved() {
    held("waiting_approval").await.unwrap();
}
#[tokio::test]
async fn an_unknown_result_never_becomes_a_success_or_an_automatic_retry() {
    held("recovery_required").await.unwrap();
}

#[path = "handoff/continuation.rs"]
mod continuation;
