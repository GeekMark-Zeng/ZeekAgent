//! An observed generation with new work needs forward recovery even if
//! the original native executable is no longer usable.
use super::*;
use sha2::{Digest, Sha256};
use std::process::Output;

fn checksum(path: &Path) -> String {
    let mut input = fs::File::open(path).unwrap();
    let mut sha = Sha256::new();
    std::io::copy(&mut input, &mut sha).unwrap();
    hex::encode(sha.finalize())
}

fn command(e: &Exercise, state: &Value, binary: &Path) -> Command {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_zeekagent-migrate"));
    cmd.arg("cutover-rebind")
        .arg("--target")
        .arg(&e.case.target)
        .arg("--service-program")
        .arg(binary)
        .arg("--service-sha256")
        .arg(checksum(binary))
        .args(["--operator", "offline_exercise"]);
    for (flag, field) in [
        ("--binding-sha256", "binding_sha256"),
        ("--manifest-sha256", "manifest_sha256"),
        ("--source-epoch-sha256", "source_epoch_sha256"),
        ("--target-epoch-sha256", "target_epoch_sha256"),
        ("--current-server-sha256", "server_sha256"),
    ] {
        cmd.args([flag, state[field].as_str().unwrap()]);
    }
    cmd
}

fn success(result: Output) -> Value {
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    serde_json::from_slice(&result.stdout).unwrap()
}

fn refuse(cmd: &mut Command) {
    let result = cmd.output().unwrap();
    assert!(!result.status.success());
    assert!(!String::from_utf8_lossy(&result.stderr).contains("offline_exercise"));
    assert!(!String::from_utf8_lossy(&result.stderr).contains("private-build"));
}

fn activate(e: &Exercise) -> String {
    let token = e.prepare();
    e.activate(&token);
    token
}

async fn observed(e: &Exercise) -> Value {
    activate(e);
    record_write(e).await
}

async fn record_write(e: &Exercise) -> Value {
    let app = Store::open(e.case.target.clone()).await.unwrap();
    app.write(|db| {
        db.execute(
            "UPDATE native_profile SET retention_floor=retention_floor+1",
            [],
        )?;
        db.execute(
            "UPDATE native_profile SET retention_floor=retention_floor-1",
            [],
        )?;
        Ok(())
    })
    .await
    .unwrap();
    app.shutdown().await.unwrap();
    service::status(&e.case.target).unwrap()
}

fn alternate(e: &Exercise) -> PathBuf {
    let path = e.case.source.join("private-build");
    fs::create_dir(&path).unwrap();
    let executable = path.join("zeekagent-server.exe");
    fs::copy(env!("CARGO_BIN_EXE_zeekagent-migrate"), &executable).unwrap();
    executable
}

#[tokio::test]
async fn a_lost_rebind_reply_does_not_start_a_writer_or_repeat_the_change() {
    let e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    let state = observed(&e).await;
    let original = state["binding_sha256"].as_str().unwrap();
    let marker = fs::read(e.marker()).unwrap();
    let replacement = alternate(&e);
    let mut cmd = command(&e, &state, &replacement);
    let bound = success(cmd.output().unwrap());
    assert_eq!(bound["stage"], "held");
    assert_eq!(bound["owner_binding_sha256"], original);
    assert_ne!(bound["binding_sha256"], original);
    assert_eq!(bound["server_sha256"], checksum(&replacement));
    assert_eq!(bound["first_write"], state["first_write"]);
    assert_eq!(bound["first_effect"], state["first_effect"]);
    assert_eq!(bound["rollback_barrier"], true);
    assert_eq!(bound["log"].as_array().unwrap().len(), 4);
    assert!(!bound.to_string().contains("private-build"));
    assert!(!bound.to_string().contains("offline_exercise"));
    assert_eq!(success(cmd.output().unwrap()), bound);
    assert_eq!(service::status(&e.case.target).unwrap(), bound);
    assert!(Store::open(e.source.clone()).await.is_err());
    assert!(service::resume(&e.case.target, original).is_err());
    let token = bound["binding_sha256"].as_str().unwrap();
    assert!(service::rollback(&e.case.target, token).is_err());
    assert_eq!(
        service::resume(&e.case.target, token).unwrap()["stage"],
        "active"
    );
    assert!(Store::open(e.source.clone()).await.is_err());
    assert_eq!(fs::read(e.marker()).unwrap(), marker);
}

#[tokio::test]
async fn rebind_requires_the_exact_reviewed_sources_and_both_approved_builds() {
    let e = Exercise::new();
    let state = observed(&e).await;
    let replacement = alternate(&e);
    for field in [
        "binding_sha256",
        "manifest_sha256",
        "source_epoch_sha256",
        "target_epoch_sha256",
        "server_sha256",
    ] {
        let mut stale = state.clone();
        stale[field] = Value::String("0".repeat(64));
        refuse(&mut command(&e, &stale, &replacement));
    }
    refuse(&mut command(&e, &state, &e.legacy));
    refuse(&mut command(&e, &state, &e.program));
    let mut stale = command(&e, &state, &replacement);
    fs::write(&replacement, b"changed after authorization").unwrap();
    refuse(&mut stale);
    assert_eq!(service::status(&e.case.target).unwrap(), state);
}

#[tokio::test]
async fn the_new_binding_cannot_supersede_a_live_writer_or_an_independent_backup() {
    let e = Exercise::new();
    let state = observed(&e).await;
    let replacement = alternate(&e);
    let mut cmd = command(&e, &state, &replacement);
    let app = Store::open(e.case.target.clone()).await.unwrap();
    refuse(&mut cmd);
    app.shutdown().await.unwrap();
    let old = e.case.source.join("preserved.db");
    fs::rename(&e.backup, &old).unwrap();
    fs::copy(&old, &e.backup).unwrap();
    refuse(&mut cmd);
    assert_eq!(service::status(&e.case.target).unwrap(), state);
    assert!(e.marker().exists());
}

#[test]
fn a_reversible_cutover_still_requires_rollback() {
    let e = Exercise::new();
    let token = activate(&e);
    let state = service::status(&e.case.target).unwrap();
    refuse(&mut command(&e, &state, &alternate(&e)));
    assert_eq!(
        service::rollback(&e.case.target, &token).unwrap()["stage"],
        "retired"
    );
    assert!(!e.marker().exists());
}

#[tokio::test]
async fn truncating_the_repair_log_does_not_reinstate_an_older_executable() {
    let e = Exercise::new();
    let state = observed(&e).await;
    let token = state["binding_sha256"].as_str().unwrap();
    assert!(service::rollback(&e.case.target, token).is_err());
    let repaired = success(command(&e, &state, &alternate(&e)).output().unwrap());
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    assert_eq!(
        db.execute(
            "DELETE FROM zeek_cutover_history WHERE sequence=
        (SELECT max(sequence) FROM zeek_cutover_history)",
            []
        )
        .unwrap(),
        1
    );
    drop(db);
    assert!(service::status(&e.case.target).is_err());
    assert!(service::resume(&e.case.target, repaired["binding_sha256"].as_str().unwrap()).is_err());
    assert!(service::resume(&e.case.target, token).is_err());
    assert!(Store::open(e.case.target.clone()).await.is_err());
    assert!(e.marker().exists());
}

#[tokio::test]
async fn a_missing_native_build_can_be_replaced_without_settling_an_unknown_effect() {
    let mut e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    let old = alternate(&e);
    let replacement = std::mem::replace(&mut e.program, old);
    let initial = activate(&e);
    // Represent a previously running build which disappeared after dispatch.
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    db.execute_batch(
        "BEGIN IMMEDIATE;
        INSERT INTO zeek_operations(id,version,created_at,updated_at,owner_key,logical_key,run_id,
            generation,status,snapshot_json)
        SELECT 'interrupted',1,created_at,updated_at,'run:'||id,'request',id,generation,'unknown',
            json_object('id','interrupted','status','unknown','generation',generation,'run_id',id)
            FROM zeek_runs LIMIT 1;
        UPDATE zeek_cutover SET first_write=json_object('table','zeek_operations','verb','INSERT'),
            first_effect=json_object('table','zeek_operations','verb','INSERT') WHERE id=1;
        COMMIT;",
    )
    .unwrap();
    drop(db);
    fs::rename(&e.program, e.program.with_extension("preserved")).unwrap();
    assert!(service::rollback(&e.case.target, &initial).is_err());
    assert!(service::resume(&e.case.target, &initial).is_err());
    assert!(Store::open(e.source.clone()).await.is_err());
    let state = service::status(&e.case.target).unwrap();
    let bound = success(command(&e, &state, &replacement).output().unwrap());
    let token = bound["binding_sha256"].as_str().unwrap();
    assert_eq!(bound["first_effect"], state["first_effect"]);
    assert_eq!(bound["first_write"], state["first_write"]);
    service::resume(&e.case.target, token).unwrap();
    let app = Store::open(e.source.clone()).await.unwrap();
    let outcome = app
        .read(|db| {
            Ok(db.query_row(
                "SELECT status FROM zeek_operations WHERE id='interrupted'",
                [],
                |r| r.get::<_, String>(0),
            )?)
        })
        .await
        .unwrap();
    assert_eq!(outcome, "unknown");
    app.shutdown().await.unwrap();
    assert!(service::complete(&e.case.target, token).is_err());
    assert!(service::rollback(&e.case.target, token).is_err());
    assert!(e.marker().exists());
}

#[tokio::test]
async fn an_interrupted_audit_append_preserves_the_prior_recovery_path() {
    let e = Exercise::new();
    let state = observed(&e).await;
    let mut cmd = command(&e, &state, &alternate(&e));
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    db.execute_batch(
        "CREATE TRIGGER stop_repair BEFORE INSERT ON zeek_cutover_history
        WHEN NEW.reason='native_program_rebound' BEGIN SELECT RAISE(ABORT, 'private-build'); END;",
    )
    .unwrap();
    drop(db);
    refuse(&mut cmd);
    assert_eq!(service::status(&e.case.target).unwrap(), state);
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    db.execute_batch("DROP TRIGGER stop_repair").unwrap();
    drop(db);
    assert_eq!(success(cmd.output().unwrap())["stage"], "held");
    assert!(e.marker().exists());
}

#[tokio::test]
async fn rebind_and_resume_both_recheck_the_original_credentials() {
    let e = Exercise::with_source("cutover-credential", None);
    let prepared = success(ownership::invoke(&e, "cutover-prepare", None, true));
    let token = prepared["binding_sha256"].as_str();
    success(ownership::invoke(&e, "cutover-verify", token, true));
    success(ownership::invoke(&e, "cutover-activate", token, true));
    let state = record_write(&e).await;
    let mut cmd = command(&e, &state, &alternate(&e));
    let key = "ZEEK_TEST_COLD_CATALOG_KEY";
    refuse(cmd.env_remove(key));
    assert_eq!(service::status(&e.case.target).unwrap(), state);
    let repaired = success(cmd.env(key, "synthetic").output().unwrap());
    let token = repaired["binding_sha256"].as_str();
    assert!(
        !ownership::invoke(&e, "cutover-resume", token, false)
            .status
            .success()
    );
    assert_eq!(service::status(&e.case.target).unwrap(), repaired);
    assert_eq!(
        success(ownership::invoke(&e, "cutover-resume", token, true))["stage"],
        "active"
    );
}

#[tokio::test]
async fn a_changed_legacy_inventory_prevents_reopening_the_repair() {
    let e = Exercise::new();
    let state = observed(&e).await;
    let replacement = alternate(&e);
    let mut cmd = command(&e, &state, &replacement);
    let settings = e.source.join("config.yaml");
    let saved = fs::read(&settings).unwrap();
    fs::write(&settings, b"{}").unwrap();
    refuse(&mut cmd);
    assert_eq!(service::status(&e.case.target).unwrap(), state);
    fs::write(&settings, &saved).unwrap();
    let bound = success(cmd.output().unwrap());
    let token = bound["binding_sha256"].as_str().unwrap();
    fs::write(&settings, b"{}").unwrap();
    assert!(service::resume(&e.case.target, token).is_err());
    assert_eq!(service::status(&e.case.target).unwrap(), bound);
    assert!(e.marker().exists());
}
