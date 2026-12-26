//! The archive operation frees one exact Studio slot. It cannot repair
//! ownership, approve a restore or turn an incomplete review into a writer.
use super::*;
use sha2::{Digest, Sha256};

fn sample() -> Exercise {
    Exercise::layout(Some(("core", "core.native")))
}

fn command(e: &Exercise, digest: &str) -> Command {
    let mut run = Command::new(env!("CARGO_BIN_EXE_zeekagent-migrate"));
    run.args(["cutover-archive", "--target"])
        .arg(&e.case.target)
        .args(["--binding-sha256", digest, "--backup-copy"])
        .arg(&e.backup)
        .arg("--package")
        .arg(&e.case.package)
        .args(["--manifest-sha256", &e.case.digest]);
    run
}

fn retired() -> (Exercise, String) {
    let e = sample();
    let binding = e.prepare();
    assert_eq!(
        service::rollback(&e.case.target, &binding).unwrap()["stage"],
        "retired"
    );
    (e, binding)
}

fn refused(e: &Exercise, binding: &str) {
    let reply = command(e, binding).output().unwrap();
    assert!(!reply.status.success());
    assert!(!String::from_utf8_lossy(&reply.stderr).contains("core.native"));
    assert!(e.case.target.join("native.sqlite3").is_file());
    assert!(e.backup.is_file() && e.source.join("zeek.db").is_file());
}

#[test]
fn an_unfinished_release_must_retry_rollback_instead_of_archiving() {
    let e = sample();
    let binding = e.prepare();
    let marker = fs::read(e.marker()).unwrap();
    service::rollback(&e.case.target, &binding).unwrap();
    fs::write(e.marker(), &marker).unwrap();
    refused(&e, &binding);
    assert_eq!(fs::read(e.marker()).unwrap(), marker);
    service::rollback(&e.case.target, &binding).unwrap();
    assert!(command(&e, &binding).output().unwrap().status.success());
}

#[test]
fn the_retired_writer_cannot_leave_a_runtime_reservation_orphaned() {
    let (e, _, package) = super::runtime::install();
    let binding = e.prepare();
    let hold = fs::read_dir(package.parent().unwrap())
        .unwrap()
        .map(|item| item.unwrap().path())
        .find(|item| item.extension().is_some_and(|ext| ext == "hold"))
        .unwrap();
    let saved = fs::read(&hold).unwrap();
    service::rollback(&e.case.target, &binding).unwrap();
    fs::write(&hold, &saved).unwrap();
    refused(&e, &binding);
    assert_eq!(fs::read(&hold).unwrap(), saved);
    service::rollback(&e.case.target, &binding).unwrap();
    assert!(command(&e, &binding).output().unwrap().status.success());
}

#[test]
fn the_inactive_directory_is_not_selected_by_a_stale_binding() {
    let (e, _) = retired();
    refused(&e, &"0".repeat(64));
    assert!(!e.case.source.join("core.retired").exists());
}

#[test]
fn a_lost_or_replaced_cold_copy_cannot_retire_the_previous_evidence() {
    let (e, binding) = retired();
    fs::rename(&e.backup, e.case.source.join("preserved.db")).unwrap();
    fs::copy(e.source.join("zeek.db"), &e.backup).unwrap();
    refused(&e, &binding);
}

#[test]
fn a_retired_candidate_still_has_to_match_the_approved_projection() {
    let (e, binding) = retired();
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    db.execute(
        "UPDATE native_profile SET retention_floor=retention_floor+1",
        [],
    )
    .unwrap();
    drop(db);
    refused(&e, &binding);
}

#[test]
fn a_held_candidate_with_new_work_is_never_archived() {
    let e = sample();
    let binding = e.prepare();
    e.activate(&binding);
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    db.execute(
        "UPDATE zeek_cutover SET first_write=json_object('table','zeek_events')",
        [],
    )
    .unwrap();
    drop(db);
    assert!(service::rollback(&e.case.target, &binding).is_err());
    refused(&e, &binding);
    assert_eq!(service::status(&e.case.target).unwrap()["stage"], "held");
    assert!(e.marker().exists());
}

#[test]
fn pending_recovery_cannot_be_detached_from_its_source() {
    let (e, binding) = retired();
    let recovery = e.case.source.join("core.native.recovered");
    fs::create_dir(&recovery).unwrap();
    fs::write(recovery.join("retain"), "evidence").unwrap();
    refused(&e, &binding);
    assert_eq!(fs::read(recovery.join("retain")).unwrap(), b"evidence");
}

#[test]
fn a_file_in_the_archive_slot_is_never_replaced() {
    let (e, binding) = retired();
    let claimed = e.case.source.join("core.retired").join(&binding);
    fs::create_dir_all(&claimed).unwrap();
    fs::write(claimed.join("marker"), "retain").unwrap();
    refused(&e, &binding);
    assert_eq!(fs::read(claimed.join("marker")).unwrap(), b"retain");
}

#[test]
fn an_existing_owner_still_excludes_the_archive_operation() {
    let (e, binding) = retired();
    for directory in [&e.case.target, &e.source] {
        let lock = fs::File::open(directory.join("service.lock")).unwrap();
        lock.try_lock().unwrap();
        refused(&e, &binding);
    }
}

#[test]
fn a_changed_package_must_be_reviewed_before_the_fixed_slot_is_released() {
    let (e, binding) = retired();
    fs::write(e.case.package.join("entities.ndjson"), "different").unwrap();
    refused(&e, &binding);
}

fn amend(e: &mut Exercise, update: impl FnOnce(&mut Value)) {
    let path = e.case.package.join("manifest.json");
    let mut data = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
    update(&mut data);
    let bytes = serde_json::to_vec(&data).unwrap();
    e.case.digest = hex::encode(Sha256::digest(&bytes));
    fs::write(path, bytes).unwrap();
}

#[test]
fn an_approved_manifest_cannot_omit_a_registered_project() {
    let (mut e, binding) = retired();
    amend(&mut e, |data| {
        data["entities"]["identities"] = serde_json::json!([])
    });
    refused(&e, &binding);
}

#[test]
fn an_interrupted_legacy_recovery_is_not_a_current_backup() {
    let (mut e, binding) = retired();
    let source = e.source.join("zeek.db");
    let db = rusqlite::Connection::open(&source).unwrap();
    db.execute(
        "INSERT OR REPLACE INTO zeek_service_meta(key,value_json,version)
         VALUES('database_restore',json_object('state','review'),1)",
        [],
    )
    .unwrap();
    drop(db);
    e.backup = e.case.source.join("pending.db");
    fs::copy(source, &e.backup).unwrap();
    let hash = hex::encode(Sha256::digest(fs::read(&e.backup).unwrap()));
    amend(&mut e, |data| {
        data["source_sha256"] = serde_json::json!(hash);
        data["graph"]["source_sha256"] = serde_json::json!(hash);
    });
    refused(&e, &binding);
}

#[test]
fn two_rolled_back_attempts_preserve_two_independent_archives() {
    let (mut e, first) = retired();
    assert!(command(&e, &first).output().unwrap().status.success());
    let folder = e.case.source.join("core.retired");
    let first_db = folder.join(&first).join("native.sqlite3");
    let original = fs::read(&first_db).unwrap();
    e.review = e.case.import()["review_sha256"]
        .as_str()
        .unwrap()
        .to_owned();
    let second = e.prepare();
    service::rollback(&e.case.target, &second).unwrap();
    assert_ne!(first, second);
    assert!(command(&e, &second).output().unwrap().status.success());
    assert_eq!(fs::read(first_db).unwrap(), original);
    assert!(folder.join(second).join("native.sqlite3").is_file());
}

#[tokio::test]
async fn an_archive_is_not_an_invitation_to_create_an_empty_owner() {
    let (e, binding) = retired();
    let output = command(&e, &binding).output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let saved = e.case.source.join("core.retired").join(binding);
    assert!(Store::open(saved.clone()).await.is_err());
    fs::rename(&e.source, e.case.source.join("preserved-original")).unwrap();
    for name in [&e.source, &e.case.target] {
        assert!(Store::open(name.clone()).await.is_err());
        assert!(!name.exists());
    }
    assert!(saved.join("native.sqlite3").is_file());
}
