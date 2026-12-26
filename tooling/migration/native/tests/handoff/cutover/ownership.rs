//! The legacy fixture and the candidate must never admit two independent writers.
use super::*;

const CREDENTIAL: &str = "ZEEK_TEST_COLD_CATALOG_KEY";

pub(super) fn invoke(
    e: &Exercise,
    verb: &str,
    binding: Option<&str>,
    present: bool,
) -> std::process::Output {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_zeekagent-migrate"));
    cmd.arg(verb).arg("--target").arg(&e.case.target);
    if let Some(digest) = binding {
        cmd.arg("--binding-sha256").arg(digest);
    } else {
        cmd.arg("--review-sha256").arg(&e.review);
    }
    if verb == "cutover-prepare" {
        cmd.arg("--source")
            .arg(&e.source)
            .arg("--backup-copy")
            .arg(&e.backup)
            .arg("--legacy-program")
            .arg(&e.legacy)
            .arg("--service-program")
            .arg(&e.program)
            .args(["--operator", "local_test"]);
    }
    cmd.env_remove(CREDENTIAL);
    if present {
        cmd.env(CREDENTIAL, "synthetic");
    }
    cmd.output().unwrap()
}

fn successful(output: std::process::Output) -> Value {
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).unwrap()
}

#[tokio::test]
async fn the_restore_cli_cannot_enable_a_second_writer_for_a_legacy_import() {
    let e = Exercise::new();
    let result = invoke(&e, "activate", None, false);
    if result.status.success() {
        let active = Store::open(e.case.target.clone()).await.unwrap();
        e.old("open");
        active.shutdown().await.unwrap();
        panic!("Two service generations opened the same project history for writing.");
    }
    assert!(String::from_utf8_lossy(&result.stderr).contains("cutover_required"));
    assert_eq!(history::status(&e.case.target).unwrap()["stage"], "review");
    history::Inspection::open(&e.case.target, &e.review).unwrap();
    assert!(!e.marker().exists());
}

#[tokio::test]
async fn a_previously_unpaired_activation_cannot_start_a_writer() {
    let e = Exercise::new();
    let path = e.case.target.join("native.sqlite3");
    let db = rusqlite::Connection::open(&path).unwrap();
    assert_eq!(db.execute(
        "UPDATE zeek_history_transfer SET stage='activated',activated_at=created_at WHERE stage='review'",
        [],
    ).unwrap(),1);
    drop(db);
    let before = fs::read(&path).unwrap();
    if let Ok(store) = Store::open(e.case.target.clone()).await {
        store.shutdown().await.unwrap();
        panic!("An unpaired legacy activation reopened a writer.");
    }
    assert!(before == fs::read(path).unwrap());
    assert!(!e.marker().exists());
}

#[test]
fn a_missing_credential_prevents_any_initial_writer_fence() {
    let e = Exercise::with_source("cutover-credential", None);
    let result = invoke(&e, "cutover-prepare", None, false);
    assert!(
        !result.status.success(),
        "An unresolvable credential fenced the old writer."
    );
    assert!(String::from_utf8_lossy(&result.stderr).contains("credentials"));
    assert!(!e.marker().exists());
    assert!(service::status(&e.case.target).is_err());
    let saved = successful(invoke(&e, "cutover-prepare", None, true));
    assert_eq!(saved["stage"], "prepared");
    assert!(e.marker().exists());
}

#[test]
fn a_stalled_rollback_rechecks_the_same_credential_and_pair_before_release() {
    let e = Exercise::with_source("cutover-credential", None);
    let saved = successful(invoke(&e, "cutover-prepare", None, true));
    let binding = saved["binding_sha256"].as_str();
    assert!(
        !invoke(&e, "cutover-verify", binding, false)
            .status
            .success()
    );
    assert!(
        !invoke(&e, "cutover-rollback", binding, false)
            .status
            .success()
    );
    let state = service::status(&e.case.target).unwrap();
    assert_eq!(state["stage"], "held");
    assert!(state["first_write"].is_null() && state["first_effect"].is_null());
    assert!(!invoke(&e, "cutover-resume", binding, true).status.success());
    assert!(
        !invoke(&e, "cutover-rollback", Some(&"0".repeat(64)), true)
            .status
            .success()
    );
    assert!(
        !invoke(&e, "cutover-rollback", binding, false)
            .status
            .success()
    );
    assert!(e.marker().exists());
    let result = successful(invoke(&e, "cutover-rollback", binding, true));
    assert_eq!(result["stage"], "retired");
    assert!(!e.marker().exists());
}

#[test]
fn restoring_the_credential_does_not_authorize_a_substituted_backup() {
    let e = Exercise::with_source("cutover-credential", None);
    let saved = successful(invoke(&e, "cutover-prepare", None, true));
    let binding = saved["binding_sha256"].as_str();
    assert!(
        !invoke(&e, "cutover-rollback", binding, false)
            .status
            .success()
    );
    fs::rename(&e.backup, e.case.source.join("archived.db")).unwrap();
    fs::copy(e.source.join("zeek.db"), &e.backup).unwrap();
    assert!(
        !invoke(&e, "cutover-rollback", binding, true)
            .status
            .success()
    );
    assert!(e.marker().exists());
    assert_eq!(service::status(&e.case.target).unwrap()["stage"], "held");
}

#[test]
fn an_active_pair_with_no_work_can_retire_after_the_same_credential_returns() {
    let e = Exercise::with_source("cutover-credential", None);
    let saved = successful(invoke(&e, "cutover-prepare", None, true));
    let binding = saved["binding_sha256"].as_str();
    successful(invoke(&e, "cutover-verify", binding, true));
    successful(invoke(&e, "cutover-activate", binding, true));
    assert!(
        !invoke(&e, "cutover-rollback", binding, false)
            .status
            .success()
    );
    assert_eq!(service::status(&e.case.target).unwrap()["stage"], "held");
    assert!(e.marker().exists());
    let retired = successful(invoke(&e, "cutover-rollback", binding, true));
    assert_eq!(retired["stage"], "retired");
    assert!(!e.marker().exists());
}

fn interrupted_release(e: &Exercise) -> String {
    let saved = successful(invoke(e, "cutover-prepare", None, true));
    let binding = saved["binding_sha256"].as_str().unwrap();
    let marker = fs::read(e.marker()).unwrap();
    let retired = successful(invoke(e, "cutover-rollback", Some(binding), true));
    assert_eq!(retired["stage"], "retired");
    // Reproduce a crash after the retirement commit and before guard removal.
    fs::write(e.marker(), marker).unwrap();
    binding.to_owned()
}

#[test]
fn interrupted_release_never_reopens_a_source_with_changed_configuration() {
    let e = Exercise::new();
    let binding = interrupted_release(&e);
    let config = e.source.join("config.yaml");
    let original = fs::read(&config).unwrap();
    fs::write(&config, b"{}").unwrap();
    assert!(service::rollback(&e.case.target, &binding).is_err());
    assert!(e.marker().exists());
    fs::write(config, original).unwrap();
    service::rollback(&e.case.target, &binding).unwrap();
    assert!(!e.marker().exists());
}

#[test]
fn interrupted_release_still_requires_the_original_credential() {
    let e = Exercise::with_source("cutover-credential", None);
    let binding = interrupted_release(&e);
    let release = invoke(&e, "cutover-rollback", Some(&binding), false);
    assert!(!release.status.success());
    assert!(e.marker().exists());
    successful(invoke(&e, "cutover-rollback", Some(&binding), true));
    assert!(!e.marker().exists());
}

#[test]
fn an_unfinished_prepare_still_needs_the_exact_original_fence_after_a_rollback_attempt() {
    let e = Exercise::new();
    let binding = e.prepare();
    fs::remove_file(e.marker()).unwrap();
    assert!(service::rollback(&e.case.target, &binding).is_err());
    assert!(!e.marker().exists());
    assert_eq!(
        service::status(&e.case.target).unwrap()["stage"],
        "prepared"
    );
    let mut wrong = e.request();
    wrong.operator = "another_operator";
    assert!(service::prepare(wrong).is_err());
    assert!(!e.marker().exists());
    assert_eq!(e.prepare(), binding);
    assert!(e.marker().is_file());
    service::rollback(&e.case.target, &binding).unwrap();
    assert!(!e.marker().exists());
}

#[tokio::test]
async fn a_completed_external_cutover_still_requires_the_retired_writer_guard_on_restart() {
    let e = Exercise::new();
    let binding = e.prepare();
    e.activate(&binding);
    service::complete(&e.case.target, &binding).unwrap();
    Store::open(e.case.target.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    fs::remove_file(e.marker()).unwrap();
    if let Ok(store) = Store::open(e.case.target.clone()).await {
        e.old("open");
        store.shutdown().await.unwrap();
        panic!("A completed external cutover admitted both writers after guard loss.");
    }
    assert!(!e.marker().exists());
}
