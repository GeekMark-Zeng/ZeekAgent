//! Rehydrate sanitized captures of the original application in private
//! directories and require the public offline exporter to preserve every boundary.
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
        let dir = tempfile::tempdir().unwrap();
        let source = dir.path().join("original");
        let status = Command::new("node")
            .current_dir(repo)
            .args([
                "--experimental-sqlite",
                "tests/compatibility/rust_history/fixture.mjs",
            ])
            .arg(&source)
            .arg(state)
            .arg(env!("CARGO_BIN_EXE_zeekagent-migrate"))
            .output()
            .unwrap();
        assert!(
            status.status.success(),
            "fixture {state}: {}",
            String::from_utf8_lossy(&status.stderr)
        );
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

    /// Bind the old writer's actual profile, never the export staging area.
    fn prepare_cutover(&self, review: &str) -> zeekagent_storage::Result<Value> {
        let original = self.source.join("profile");
        let backup = self.source.join("stopped.db");
        let previous = self.source.join("prior-writer.exe");
        history::cutover::prepare(history::cutover::Request {
            source: &original,
            target: &self.target,
            backup_copy: &backup,
            legacy_program: &previous,
            service_program: &std::env::current_exe().unwrap(),
            review_sha256: review,
            operator: "fixture_owner",
        })
    }

    fn activate_pair(&self, review: &str) {
        let prepared = self.prepare_cutover(review).unwrap();
        let digest = prepared["binding_sha256"].as_str().unwrap();
        let guard = self.source.join("profile/restore.pending.json");
        let marker: Value = serde_json::from_slice(&fs::read(&guard).unwrap()).unwrap();
        assert_eq!(marker["binding_sha256"], digest);
        assert_eq!(marker["guard"], "zeekagent.retired-writer.v1");
        history::cutover::verify(&self.target, digest).unwrap();
        let state = history::cutover::activate(&self.target, digest).unwrap();
        assert_eq!(state["stage"], "active");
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
    assert!(case.prepare_cutover(digest).is_err());
    let candidate = case.target.join("native.sqlite3");
    let reviewed = fs::read(&candidate).unwrap();
    assert!(Store::open(case.target.clone()).await.is_err());
    assert!(
        fs::read(&candidate).unwrap() == reviewed,
        "Refusing a review profile must not switch its SQLite journal mode or header."
    );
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
    assert!(case.prepare_cutover(&case.digest).is_err());
    case.activate_pair(current);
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

#[tokio::test]
async fn every_supported_revision_imports_with_its_original_memory_and_graph() {
    for rev in 10..=26 {
        let case = Case::boundary(&format!("layout-{rev}"));
        let summary = history::import(&case.package, &case.target, &case.digest)
            .unwrap_or_else(|e| panic!("current-{rev}: {e:?}"));
        let report = &summary["review"];
        assert_eq!(report["source_revision"], format!("current-{rev}"));
        assert_eq!(report["graph"]["checkpoint"], 1);
        assert_eq!(report["records"]["store"], 1);
        case.activate_pair(summary["review_sha256"].as_str().unwrap());
        let app = Store::open(case.target.clone()).await.unwrap();
        let memory: String = app
            .read(|db| {
                Ok(db.query_row(
                    "SELECT entity_json FROM zeek_history_rows WHERE table_name='store'",
                    [],
                    |row| row.get(0),
                )?)
            })
            .await
            .unwrap();
        assert!(memory.contains("memory"));
        app.shutdown().await.unwrap();
    }
}

#[test]
fn replacing_the_workspace_after_review_prevents_activation() {
    let case = Case::build(true);
    let report = case.import();
    let root = case.source.join("project");
    fs::rename(&root, case.source.join("prior-workspace")).unwrap();
    fs::create_dir(&root).unwrap();
    assert!(
        case.prepare_cutover(report["review_sha256"].as_str().unwrap())
            .is_err()
    );
    assert_eq!(history::status(&case.target).unwrap()["stage"], "review");
}

#[test]
fn a_config_resource_added_after_review_cannot_enable_new_authority() {
    let case = Case::build(true);
    let report = case.import();
    fs::write(case.target.join("mcp.json"), r#"{"mcpServers":{}}"#).unwrap();
    assert!(
        case.prepare_cutover(report["review_sha256"].as_str().unwrap())
            .is_err()
    );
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

fn interrupted_after_entities() -> Case {
    let case = Case::build(true);
    let graph = case.package.join("checkpoints.ndjson");
    let complete = fs::read(&graph).unwrap();
    fs::write(&graph, []).unwrap();
    assert!(history::import(&case.package, &case.target, &case.digest).is_err());
    let status = history::status(&case.target).unwrap();
    assert_eq!(status["stage"], "loading");
    assert!(status["review_sha256"].is_null() && status["review"].is_null());
    fs::write(graph, complete).unwrap();
    case
}

#[test]
fn an_interrupted_import_cannot_adopt_an_unrelated_event_floor() {
    let case = interrupted_after_entities();
    let db = rusqlite::Connection::open(case.target.join("native.sqlite3")).unwrap();
    assert_eq!(
        db.execute(
            "UPDATE native_profile SET retention_floor=5000 WHERE id=1",
            []
        )
        .unwrap(),
        1
    );
    drop(db);
    let error = history::import(&case.package, &case.target, &case.digest).unwrap_err();
    assert_eq!(error.details["check"], "loading_baseline");
    assert_eq!(history::status(&case.target).unwrap()["stage"], "loading");
}

#[test]
fn an_interrupted_import_cannot_bind_a_historical_record_to_an_unrelated_session() {
    let case = interrupted_after_entities();
    let db = rusqlite::Connection::open(case.target.join("native.sqlite3")).unwrap();
    let n = db
        .execute(
            "INSERT INTO zeek_history_owners(identity,table_name,ordinal)
         SELECT 'unrelated-session',table_name,ordinal FROM zeek_history_rows
         WHERE table_name='zeek_messages' ORDER BY ordinal LIMIT 1",
            [],
        )
        .unwrap();
    assert_eq!(n, 1);
    drop(db);
    let error = history::import(&case.package, &case.target, &case.digest).unwrap_err();
    assert_eq!(error.details["check"], "loading_ownership");
    assert_eq!(history::status(&case.target).unwrap()["stage"], "loading");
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
    assert!(case.prepare_cutover(review).is_err());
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

#[test]
fn a_legitimate_retention_boundary_is_reported_without_inventing_a_predecessor() {
    let case = Case::boundary("pruned");
    let review = case.import();
    assert!(review["review"]["retention_boundaries"].as_u64().unwrap() > 0);
    assert_eq!(review, case.import());
}

#[test]
fn an_unexplained_missing_predecessor_is_never_promoted_to_a_retention_boundary() {
    for state in ["no-retention-proof", "wrong-retention-proof"] {
        let case = Case::boundary(state);
        let failure = history::import(&case.package, &case.target, &case.digest).unwrap_err();
        assert!(
            matches!(
                failure.details["check"].as_str(),
                Some("graph_parent" | "retention_identity")
            ),
            "{failure:?}"
        );
        assert_eq!(history::status(&case.target).unwrap()["stage"], "loading");
    }
}

#[test]
fn the_review_verifies_the_shared_blocks_and_keeps_them_shared() {
    let case = Case::boundary("repeated");
    let result = case.import();
    let manifest: Value =
        serde_json::from_slice(&fs::read(case.package.join("manifest.json")).unwrap()).unwrap();
    let limit = manifest["graph_storage"]["expanded_bytes"]
        .as_u64()
        .unwrap()
        / 5;
    let review = result["review_sha256"].as_str().unwrap();
    history::Inspection::open(&case.target, review).unwrap();
    let db = rusqlite::Connection::open(case.target.join("native.sqlite3")).unwrap();
    let stored:u64=db.query_row(
        "SELECT (SELECT sum(length(source)) FROM zeek_history_graph)+(SELECT sum(length(stored)) FROM zeek_history_chunks)",
        [],|r|r.get(0)
    ).unwrap();
    assert!(stored < limit, "{stored} >= {limit}");
    db.execute(
        "UPDATE zeek_history_chunks SET stored=zeroblob(length(stored)) WHERE ordinal=1",
        [],
    )
    .unwrap();
    drop(db);
    assert!(history::Inspection::open(&case.target, review).is_err());
    assert!(case.prepare_cutover(review).is_err());
}

#[test]
fn a_damaged_block_does_not_authorize_the_profile_or_prevent_verified_repair() {
    let case = Case::boundary("repeated");
    let path = case.package.join("checkpoints.blocks");
    let original = fs::read(&path).unwrap();
    let mut bytes = original.clone();
    bytes[48] ^= 1;
    fs::write(&path, &bytes).unwrap();
    assert!(history::import(&case.package, &case.target, &case.digest).is_err());
    assert_eq!(history::status(&case.target).unwrap()["stage"], "loading");
    fs::write(&path, &original).unwrap();
    let restored = case.import();
    assert_eq!(restored["review"]["graph"]["checkpoint"], 12);
    assert_eq!(restored["review"]["graph"]["write"], 12);
}

#[test]
fn a_restored_native_backup_still_authenticates_retained_legacy_blocks() {
    let case = Case::boundary("repeated");
    let report = case.import();
    case.activate_pair(report["review_sha256"].as_str().unwrap());
    let root = case._directory.path();
    let backup = root.join("backup");
    let candidate = root.join("restored");
    let command = |verb: &str| {
        let mut step = Command::new(env!("CARGO_BIN_EXE_zeekagent-migrate"));
        step.arg(verb)
            .args(["--key-env", "ZEEK_BACKUP_FIXTURE"])
            .env("ZEEK_BACKUP_FIXTURE", format!("{}=", "A".repeat(43)));
        step
    };
    let offline = command("backup")
        .arg("--source")
        .arg(&case.target)
        .arg("--target")
        .arg(&backup)
        .output()
        .unwrap();
    assert!(
        offline.status.success(),
        "{}",
        String::from_utf8_lossy(&offline.stderr)
    );
    let data: Value = serde_json::from_slice(&offline.stdout).unwrap();
    let result = command("restore")
        .arg("--backup")
        .arg(&backup)
        .arg("--target")
        .arg(&candidate)
        .arg("--backup-sha256")
        .arg(data["backup_sha256"].as_str().unwrap())
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let data: Value = serde_json::from_slice(&result.stdout).unwrap();
    let digest = data["review_sha256"].as_str().unwrap();
    history::Inspection::open(&candidate, digest).unwrap();
    let db = rusqlite::Connection::open(candidate.join("native.sqlite3")).unwrap();
    assert_eq!(
        db.execute(
            "UPDATE zeek_history_chunks SET stored=zeroblob(length(stored)) WHERE ordinal=1",
            []
        )
        .unwrap(),
        1
    );
    drop(db);
    assert!(history::Inspection::open(&candidate, digest).is_err());
}

#[path = "handoff/cutover.rs"]
mod cutover;

#[tokio::test]
async fn deleting_the_final_owner_of_a_migrated_transcript_releases_its_private_blocks() {
    use zeekagent_storage::{Call, RequestKey, conversations, execution};
    let case = Case::build(true);
    let expected = case.import()["review_sha256"].as_str().unwrap().to_string();
    case.activate_pair(&expected);
    let app = Store::open(case.target.clone()).await.unwrap();
    let (id, version, count): (String, i64, i64) = app
        .read(|db| {
            Ok(db.query_row(
                "SELECT id,version,(SELECT count(*) FROM zeek_history_chunks) FROM zeek_sessions",
                [],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )?)
        })
        .await
        .unwrap();
    assert!(count > 0);
    let mut request = ask("deleteSession", &id, "session_id");
    request.version = Some(version);
    let key = RequestKey::new("DELETE", "deleteSession", "retire", &request).unwrap();
    let result = app
        .mutate(request, key, conversations::prepare, conversations::handle)
        .await
        .unwrap();
    let mut call = Call::new("claim");
    call.epoch = app.epoch().into();
    let job = app
        .write(move |db| execution::claim_job(db, &call, "cleanup", &["session_delete"]))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(job.job_id, result.body["job_id"]);
    let mut cleanup = Call::new("cleanup");
    cleanup.epoch = app.epoch().into();
    conversations::run_job(&app, cleanup, job, &Default::default())
        .await
        .unwrap();
    let (graph,blocks):(u64,u64)=app.read(|db|Ok(db.query_row(
        "SELECT (SELECT count(*) FROM zeek_history_graph),(SELECT count(*) FROM zeek_history_chunks)",
        [],|r|Ok((r.get(0)?,r.get(1)?))
    )?)).await.unwrap();
    app.shutdown().await.unwrap();
    assert_eq!((graph, blocks), (0, 0));
}

#[test]
fn repeating_an_import_refuses_changed_source_objects_before_returning_the_previous_receipt() {
    let case = Case::build(true);
    let review = case.import();
    let objects = case.package.join("objects");
    let item = fs::read_dir(objects)
        .unwrap()
        .next()
        .unwrap()
        .unwrap()
        .path();
    let data = fs::read(&item).unwrap();
    fs::write(&item, b"changed sealed object").unwrap();
    assert!(history::import(&case.package, &case.target, &case.digest).is_err());
    assert_eq!(history::status(&case.target).unwrap(), review);
    fs::write(item, data).unwrap();
    assert_eq!(case.import(), review);
}

#[test]
fn a_legacy_metadata_file_remains_a_frozen_record_and_never_becomes_a_workspace_write() {
    let case = Case::boundary("metadata");
    let review = case.import();
    assert_eq!(review["review"]["blockers"], serde_json::json!([]));
    let db = rusqlite::Connection::open(case.target.join("native.sqlite3")).unwrap();
    let n: u64 = db
        .query_row(
            "SELECT count(*) FROM zeek_history_snapshot_files
        WHERE path='.zeek/old-note.txt' AND size=22 AND hash IS NOT NULL",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert!(n > 0);
    assert!(!case.target.join(".zeek").exists());
    assert!(!case.target.join("old-note.txt").exists());
}

#[path = "handoff/probes.rs"]
mod probes;

#[path = "handoff/fragments.rs"]
mod fragments;

#[path = "handoff/browser.rs"]
mod browser;

#[path = "handoff/coordinator.rs"]
mod coordinator;

#[path = "handoff/providers.rs"]
mod providers;

#[path = "handoff/replay.rs"]
mod replay;

#[tokio::test]
async fn preserved_business_edits_and_original_review_open_on_historical_layouts() {
    for n in [10, 24, 26] {
        let case = Case::boundary(&format!("business-{n}"));
        let report = case.import();
        assert_eq!(report["review"]["source_revision"], format!("current-{n}"));
        assert_eq!(report["review"]["blockers"], serde_json::json!([]));
        let handbook = case.source.join("project/guide.md");
        fs::write(&handbook, "Independent later change.").unwrap();
        let view =
            history::Inspection::open(&case.target, report["review_sha256"].as_str().unwrap())
                .unwrap();
        let sessions = read(&view, zeekagent_storage::Call::new("listSessions")).await;
        let session = sessions["items"][0]["id"].as_str().unwrap();
        let rows = read(&view, ask("listCheckpoints", session, "session_id")).await;
        assert!(rows["items"].as_array().unwrap().len() > 1);
        let run = rows["items"][0]["source_run_id"].as_str().unwrap();
        let snapshot = read(&view, ask("getRunSnapshot", run, "run_id")).await;
        let phase = snapshot["run"]["phases"]
            .as_array()
            .unwrap()
            .iter()
            .find(|p| p["phase"] == "verify")
            .unwrap();
        assert_eq!(
            phase["details"]["reports"]["acceptance"]["report"]["status"],
            "passed"
        );
        let mut diff = ask("getRunChangeDiff", run, "run_id");
        diff.query.insert("path".into(), "guide.md".into());
        let result = read(&view, diff).await;
        assert!(
            result["diff"]
                .as_str()
                .unwrap()
                .ends_with("-Inventory label: saffron\n+Inventory label: indigo\n")
        );
        assert_eq!(
            fs::read_to_string(&handbook).unwrap(),
            "Independent later change."
        );
    }
}

#[tokio::test]
async fn offline_review_opens_the_same_change_set_page_as_the_service_without_creating_a_worker() {
    let case = Case::build(true);
    let report = case.import();
    let view =
        history::Inspection::open(&case.target, report["review_sha256"].as_str().unwrap()).unwrap();
    let session = read(&view, zeekagent_storage::Call::new("listSessions")).await;
    let copy = session["items"][0]["working_copy_id"].as_str().unwrap();
    let result = read(&view, ask("listChangeSets", copy, "copy_id")).await;
    assert_eq!(result["items"], serde_json::json!([]));
    assert_eq!(
        view.read(ask("createChangeSet", copy, "copy_id"))
            .await
            .unwrap_err()
            .status,
        403
    );
}

#[test]
fn reviewing_all_views_exposes_counts_without_publishing_content_or_opening_a_worker() {
    let case = Case::new();
    let review = case.import();
    let digest = review["review_sha256"].as_str().unwrap();
    let result = Command::new(env!("CARGO_BIN_EXE_zeekagent-migrate"))
        .args(["verify-profile", "--views", "--target"])
        .arg(&case.target)
        .args(["--review-sha256", digest])
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let contents = String::from_utf8(result.stdout).unwrap();
    let data: Value = serde_json::from_str(&contents).unwrap();
    assert!(!contents.contains("note.txt") && !contents.contains("First committed attachment."));
    assert_eq!(data["integrity"], "verified");
    assert_eq!(data["views"]["workspaces"], 1);
    assert_eq!(data["views"]["sessions"], 1);
    assert_eq!(data["views"]["runs"], 1);
    assert_eq!(data["views"]["checkpoints"], 5);
    assert_eq!(data["views"]["diffs"], 1);
    assert_eq!(data["views"]["omitted"], serde_json::json!({}));
    assert_eq!(history::status(&case.target).unwrap(), review);
}
