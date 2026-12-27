use super::{
    profile::{Profile, locked},
    reset::apply,
};
use rusqlite::Connection;
use std::{fs, path::Path};

fn fixture() -> (tempfile::TempDir, Profile) {
    let tmp = tempfile::tempdir().unwrap();
    let home = tmp.path().join("isolated");
    fs::create_dir_all(home.join("core-dev")).unwrap();
    fs::create_dir(home.join("electron-dev")).unwrap();
    fs::write(home.join("electron-dev/Local State"), "{}").unwrap();
    fs::write(home.join("core-dev/service.lock"), "").unwrap();
    fs::write(home.join("connection.json"), "{}").unwrap();
    let db = Connection::open(home.join("core-dev/native.sqlite3")).unwrap();
    db.execute_batch("
        CREATE TABLE zeek_workspaces(canonical_root);
        CREATE TABLE zeek_sessions(id);
        CREATE TABLE zeek_runs(status,worker_owner);
        CREATE TABLE zeek_cutover(id,digest,phase,closed_at);
        CREATE TABLE zeek_credential_vault(key_id,initialized);
        INSERT INTO zeek_sessions VALUES(1);
        INSERT INTO zeek_credential_vault VALUES('master_native_12345678901234567890123456789012',1);
    ").unwrap();
    (
        tmp,
        Profile {
            config: home.clone(),
            home,
            dev: true,
            custom: true,
        },
    )
}

#[test]
fn current_scope_only() {
    let (temp, profile) = fixture();
    let workspace = temp.path().join("outside");
    fs::create_dir(&workspace).unwrap();
    fs::write(workspace.join("README.md"), "keep").unwrap();
    let home = &profile.home;
    let user = home.join("backups/mine");
    fs::create_dir_all(&user).unwrap();
    fs::create_dir(home.join("core")).unwrap();
    let auto = home.join("backups/core-dev-before-current6-20261017-000530");
    fs::create_dir(&auto).unwrap();
    for f in ["inventory.json", "maintenance-result.json"] {
        fs::write(auto.join(f), "{}").unwrap();
    }
    Connection::open(home.join("core-dev/native.sqlite3"))
        .unwrap()
        .execute(
            "INSERT INTO zeek_workspaces VALUES(?)",
            [workspace.to_str().unwrap()],
        )
        .unwrap();
    let plan = profile.inspect().unwrap();
    assert_eq!((plan.workspaces, plan.sessions, plan.backups), (1, 1, 1));
    apply(&profile, &plan, Path::new("unused")).unwrap();
    assert!(!home.join("core-dev").exists() && !home.join("electron-dev").exists());
    assert!(home.join("connection.json").exists() && !auto.exists());
    assert!(home.join("core").exists() && user.exists());
    assert_eq!(fs::read(workspace.join("README.md")).unwrap(), b"keep");
}

#[test]
fn live_owner_blocks_reset() {
    let (_temp, profile) = fixture();
    let _guard = locked(&profile.home.join("core-dev")).unwrap();
    assert!(profile.inspect().is_err());
}

#[test]
fn change_after_preview_is_not_authorized() {
    let (_temp, profile) = fixture();
    let plan = profile.inspect().unwrap();
    fs::write(profile.home.join("connection.json"), "changed").unwrap();
    assert!(apply(&profile, &plan, Path::new("unused")).is_err());
    assert!(profile.home.join("core-dev/native.sqlite3").exists());
}

#[test]
fn refuses_nested_workspace() {
    let (_temp, profile) = fixture();
    let nested = profile.home.join("electron-dev");
    Connection::open(profile.home.join("core-dev/native.sqlite3"))
        .unwrap()
        .execute(
            "INSERT INTO zeek_workspaces VALUES(?)",
            [nested.to_str().unwrap()],
        )
        .unwrap();
    assert!(profile.inspect().is_err());
}

#[test]
fn rejects_unmatched_migration() {
    let (_temp, profile) = fixture();
    fs::write(profile.home.join("core-dev/restore.pending.json"), "{}").unwrap();
    assert!(profile.inspect().is_err());
}

#[test]
fn blocks_busy_run() {
    let (_temp, profile) = fixture();
    Connection::open(profile.home.join("core-dev/native.sqlite3"))
        .unwrap()
        .execute_batch("INSERT INTO zeek_runs VALUES('running','worker')")
        .unwrap();
    assert!(profile.inspect().is_err());
}

#[test]
fn backup_label_alone_does_not_authorize_removal() {
    let (_temp, profile) = fixture();
    fs::create_dir_all(profile.home.join("backups/dev-cutover-20261101")).unwrap();
    assert_eq!(profile.inspect().unwrap().backups, 0);
}

#[test]
fn rejects_nested_repository() {
    let (_temp, profile) = fixture();
    fs::create_dir_all(profile.home.join("core-dev/work/.git")).unwrap();
    assert!(profile.inspect().is_err());
}
#[test]
fn no_saved_roaming_configuration_is_required() {
    let (_temp, mut profile) = fixture();
    profile.config = profile.home.join("uninitialized");
    let plan = profile.inspect().unwrap();
    assert!(!profile.config.exists());
    assert_eq!(plan.sessions, 1);
}

#[test]
fn a_paired_profile_requires_the_matching_independent_receipt() {
    let (_temp, profile) = fixture();
    let source = profile.home.join("core-dev");
    let target = profile.home.join("core-dev.native");
    fs::rename(&source, &target).unwrap();
    fs::create_dir(&source).unwrap();
    for f in ["restore.pending.json", "service.lock", "zeek.db"] {
        fs::write(source.join(f), "").unwrap();
    }
    let digest = "a".repeat(64);
    Connection::open(target.join("native.sqlite3"))
        .unwrap()
        .execute(
            "INSERT INTO zeek_cutover VALUES(1,?,'active',NULL)",
            [&digest],
        )
        .unwrap();
    assert!(profile.inspect().is_err());
    let archive = profile.home.join("backups/dev-cutover-20261227");
    fs::create_dir_all(&archive).unwrap();
    fs::write(archive.join("cold.db"), "").unwrap();
    let info = serde_json::json!({"binding_sha256":digest});
    fs::write(archive.join("prepared.json"), info.to_string()).unwrap();
    let plan = profile.inspect().unwrap();
    assert_eq!(plan.pair, Some((target.clone(), digest, false)));
    assert!(apply(&profile, &plan, &profile.home.join("missing.exe")).is_err());
    assert!(source.exists() && target.exists() && archive.exists());
}
#[test]
fn preview_does_not_invalidate_its_own_wal_profile() {
    let (_temp, profile) = fixture();
    let db = profile.home.join("core-dev/native.sqlite3");
    Connection::open(&db)
        .unwrap()
        .execute_batch("PRAGMA journal_mode=WAL;")
        .unwrap();
    let plan = profile.inspect().unwrap();
    assert!(!db.with_extension("sqlite3-wal").exists());
    assert!(!db.with_extension("sqlite3-shm").exists());
    assert_eq!(plan, profile.inspect().unwrap());
}

#[test]
fn never_ignores_an_uncheckpointed_database() {
    let (_temp, profile) = fixture();
    fs::write(profile.home.join("core-dev/native.sqlite3-wal"), "pending").unwrap();
    assert!(profile.inspect().is_err());
}

#[test]
fn sqlite_uri_preserves_non_ascii_and_literal_escapes() {
    let (_temp, mut profile) = fixture();
    let name = profile.home.with_file_name("test # %23 \u{6d4b}\u{8bd5}");
    fs::rename(&profile.home, &name).unwrap();
    profile.home = name.clone();
    profile.config = name;
    assert_eq!(profile.inspect().unwrap().sessions, 1);
}
