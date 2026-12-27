//! Public CLI boundaries. All operations here use new disposable directories.
use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
};
use zeekagent_storage::{Store, history};

fn cli(verb: &str) -> Command {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_zeekagent-migrate"));
    cmd.arg(verb);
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

fn checksum(file: &Path) -> String {
    hex::encode(Sha256::digest(fs::read(file).unwrap()))
}

fn protected(verb: &str) -> Command {
    let mut cmd = cli(verb);
    cmd.args(["--key-env", "ZEEK_BACKUP_CASE"])
        .env("ZEEK_BACKUP_CASE", format!("{}=", "A".repeat(43)));
    cmd
}

#[tokio::test]
async fn a_native_backup_includes_both_profile_owned_instruction_files() {
    let temp = tempfile::tempdir().unwrap();
    let profile = temp.path().join("prior");
    let backup = temp.path().join("backup");
    let target = temp.path().join("restored");
    Store::open(profile.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    fs::create_dir_all(profile.join("home/.agents")).unwrap();
    fs::write(profile.join("home/.agents/AGENTS.md"), "Common").unwrap();
    fs::write(profile.join("AGENTS.md"), "Local").unwrap();
    let result = success(
        protected("backup")
            .arg("--source")
            .arg(&profile)
            .arg("--target")
            .arg(&backup)
            .output()
            .unwrap(),
    );
    let receipt = success(
        protected("restore")
            .arg("--backup")
            .arg(&backup)
            .arg("--backup-sha256")
            .arg(result["backup_sha256"].as_str().unwrap())
            .arg("--target")
            .arg(&target)
            .output()
            .unwrap(),
    );
    assert_eq!(receipt["stage"], "review");
    assert_eq!(
        fs::read_to_string(target.join("home/.agents/AGENTS.md")).unwrap(),
        "Common"
    );
    assert_eq!(
        fs::read_to_string(target.join("AGENTS.md")).unwrap(),
        "Local"
    );
}

#[tokio::test]
async fn compaction_reclaims_free_pages_only_on_a_validated_inactive_copy() {
    let temp = tempfile::tempdir().unwrap();
    let root = temp.path();
    let profile = root.join("prior");
    let original = profile.join("native.sqlite3");
    let backup = root.join("backup");
    let target = root.join("compacted");
    Store::open(profile.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    let db = Connection::open(&original).unwrap();
    db.execute_batch(
        "CREATE TABLE padding(data BLOB);
        INSERT INTO padding VALUES(zeroblob(3145728)); DROP TABLE padding;
        INSERT INTO zeek_events(sequence,event_id,epoch,type,committed_at,payload_json)
          SELECT 76000,'reserved',epoch,'temporary','2026-12-27','{}' FROM native_profile WHERE id=1;
        DELETE FROM zeek_events WHERE sequence=76000;",
    )
    .unwrap();
    assert!(
        db.query_row("PRAGMA freelist_count", [], |r| r.get::<_, usize>(0))
            .unwrap()
            > 0
    );
    drop(db);
    let before = checksum(&original);
    let receipt = success(
        protected("backup")
            .arg("--source")
            .arg(&profile)
            .arg("--target")
            .arg(&backup)
            .output()
            .unwrap(),
    );
    let hash = receipt["backup_sha256"].as_str().unwrap();
    let review = success(
        protected("compact")
            .arg("--backup")
            .arg(&backup)
            .arg("--backup-sha256")
            .arg(hash)
            .arg("--target")
            .arg(&target)
            .output()
            .unwrap(),
    );
    assert_eq!(review["stage"], "review");
    assert_eq!(review["backup_sha256"], hash);
    assert_eq!(checksum(&original), before);
    let compacted = target.join("native.sqlite3");
    let prior = fs::metadata(original).unwrap().len();
    let now = fs::metadata(&compacted).unwrap().len();
    let db = Connection::open_with_flags(&compacted, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)
        .unwrap();
    let sequence: i64 = db
        .query_row(
            "SELECT seq FROM sqlite_sequence WHERE name='zeek_events'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(sequence, 76000);
    drop(db);
    assert!(now < prior, "expected a smaller database: {now} >= {prior}");
    assert_eq!(review["compaction"]["original_bytes"], prior);
    assert_eq!(review["compaction"]["candidate_bytes"], now);
    assert_eq!(review["compaction"]["reclaimed_bytes"], prior - now);
    let review = review["review_sha256"].as_str().unwrap();
    history::Inspection::open(&target, review).unwrap();
    assert!(Store::open(target.clone()).await.is_err());
    history::activate(&target, review).unwrap();
    Store::open(target).await.unwrap().shutdown().await.unwrap();
}

#[test]
fn upgrade_converts_a_cold_copy_without_switching_either_owner() {
    let temp = tempfile::tempdir().unwrap();
    let root = temp.path();
    let sample = root.join("old");
    let fixture = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../../tests/compatibility/rust_history/fixture.mjs");
    assert!(
        Command::new("node")
            .arg("--experimental-sqlite")
            .arg(fixture)
            .arg(&sample)
            .arg("business-24")
            .status()
            .unwrap()
            .success()
    );
    let source = sample.join("stopped.db");
    let before = checksum(&source);
    let target = root.join("converted");
    let package = root.join("sealed");
    let result = success(
        cli("upgrade")
            .arg("--stopped-copy")
            .arg(&source)
            .arg("--assets")
            .arg(sample.join("assets"))
            .arg("--package")
            .arg(&package)
            .arg("--target")
            .arg(&target)
            .output()
            .unwrap(),
    );
    assert_eq!(result["stage"], "review");
    assert_eq!(result["review"]["source_revision"], "current-24");
    assert_eq!(checksum(&source), before);
    assert_eq!(
        checksum(&package.join("manifest.json")),
        result["manifest_sha256"]
    );
    let review = result["review_sha256"].as_str().unwrap();
    history::Inspection::open(&target, review).unwrap();
    assert!(history::activate(&target, review).is_err());
}

struct Interruption {
    _root: tempfile::TempDir,
    source: PathBuf,
    original: PathBuf,
    target: PathBuf,
    stage: PathBuf,
    rescue: PathBuf,
    journal: PathBuf,
}

impl Interruption {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let source = root.path().join("cold");
        let original = root.path().join("recorded");
        let target = root.path().join("recovered");
        let suffix = "a".repeat(32);
        let stage = source.join(format!(".restore_{suffix}")).join("zeek.db");
        let rescue = source.join(format!("rescue_{suffix}")).join("zeek.db");
        fs::create_dir_all(stage.parent().unwrap()).unwrap();
        fs::create_dir_all(rescue.parent().unwrap()).unwrap();
        fs::write(source.join("zeek.db"), b"partially installed").unwrap();
        fs::write(&rescue, b"original bytes").unwrap();
        let db = Connection::open(&stage).unwrap();
        db.execute_batch(
            "CREATE TABLE zeek_schema_version(version_num TEXT);
            INSERT INTO zeek_schema_version VALUES('current-26');",
        )
        .unwrap();
        drop(db);
        let journal = source.join("restore.pending.json");
        fs::write(
            &journal,
            json!({"schema_version":"zeek.restore-journal/1",
            "restore_id":format!("restore_{suffix}"),"data_directory":original,
            "previous_files":[{"name":"zeek.db","digest":format!("sha256:{}",checksum(&rescue))}],
            "staged_digest":format!("sha256:{}",checksum(&stage))})
            .to_string(),
        )
        .unwrap();
        Self {
            _root: root,
            source,
            original,
            target,
            stage,
            rescue,
            journal,
        }
    }
    fn command(&self, action: &str) -> Command {
        let mut value = cli("recover");
        value
            .arg(action)
            .arg("--snapshot")
            .arg(&self.source)
            .arg("--recorded-directory")
            .arg(&self.original)
            .arg("--target")
            .arg(&self.target)
            .arg("--journal-sha256")
            .arg(checksum(&self.journal));
        value
    }
    fn check(&self, action: &str, expected: &Path) {
        let old = checksum(&self.journal);
        let reply = success(self.command(action).output().unwrap());
        assert_eq!(reply["stage"], "extracted");
        assert_eq!(reply["action"], action);
        assert_eq!(checksum(&self.journal), old);
        assert_eq!(
            checksum(&self.target.join("stopped.db")),
            checksum(expected)
        );
        assert_eq!(
            fs::read(self.source.join("zeek.db")).unwrap(),
            b"partially installed"
        );
        assert!(!self.target.join("zeek.db").exists());
        assert!(!self.target.join("native.sqlite3").exists());
    }
}

#[test]
fn finish_recovers_a_staged_database_without_removing_the_journal() {
    let case = Interruption::new();
    case.check("finish", &case.stage);
}
#[test]
fn rollback_returns_the_original_bytes_even_when_the_staged_copy_is_damaged() {
    let case = Interruption::new();
    fs::write(&case.stage, b"partial").unwrap();
    case.check("rollback", &case.rescue);
}

#[test]
fn rollback_preserves_recorded_sidecars_and_refuses_to_overwrite_the_result() {
    let case = Interruption::new();
    let mut data: Value = serde_json::from_slice(&fs::read(&case.journal).unwrap()).unwrap();
    for side in ["-wal", "-shm"] {
        let name = format!("zeek.db{side}");
        let file = case.rescue.with_file_name(&name);
        fs::write(&file, side).unwrap();
        data["previous_files"].as_array_mut().unwrap().push(json!({
            "name": name, "digest":format!("sha256:{}",checksum(&file))
        }));
    }
    fs::write(&case.journal, data.to_string()).unwrap();
    let receipt = success(case.command("rollback").output().unwrap());
    assert_eq!(receipt["side_files"], true);
    for side in ["-wal", "-shm"] {
        assert_eq!(
            fs::read_to_string(case.target.join(format!("stopped.db{side}"))).unwrap(),
            side
        );
    }
    assert!(!case.command("finish").output().unwrap().status.success());
    assert_eq!(
        checksum(&case.target.join("stopped.db")),
        checksum(&case.rescue)
    );
}

#[cfg(windows)]
#[test]
fn snapshot_recovery_cannot_publish_inside_the_original_using_another_case() {
    let mut case = Interruption::new();
    fs::create_dir(&case.original).unwrap();
    case.target = case.original.with_file_name("RECORDED").join("replacement");
    assert_eq!(
        case.command("finish").output().unwrap().status.code(),
        Some(1)
    );
    assert!(!case.target.exists());
}

#[tokio::test]
async fn interrupted_native_restore_can_restart_from_the_original_sealed_backup() {
    use std::{
        process::Stdio,
        thread,
        time::{Duration, Instant},
    };
    let temp = tempfile::tempdir().unwrap();
    let root = temp.path();
    let source = root.join("prior");
    let backup = root.join("protected");
    let candidate = root.join("review");
    let original = source.join("native.sqlite3");
    Store::open(source.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    let db = Connection::open(&original).unwrap();
    // A real, multi-block backup leaves enough time to interrupt after
    // decryption begins, without introducing a maintenance-only test hook.
    db.execute_batch(
        "CREATE TABLE padding(value BLOB);
        INSERT INTO padding VALUES(zeroblob(12582912)); DROP TABLE padding;",
    )
    .unwrap();
    drop(db);
    let original_hash = checksum(&original);
    let seal = success(
        protected("backup")
            .arg("--source")
            .arg(&source)
            .arg("--target")
            .arg(&backup)
            .output()
            .unwrap(),
    );
    let digest = seal["backup_sha256"].as_str().unwrap();
    let command = || {
        let mut cmd = protected("restore");
        cmd.arg("--backup")
            .arg(&backup)
            .arg("--backup-sha256")
            .arg(digest)
            .arg("--target")
            .arg(&candidate);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x08000000);
        }
        cmd
    };
    let mut child = command()
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let limit = Instant::now() + Duration::from_secs(60);
    let scratch = loop {
        if let Some(path) = fs::read_dir(root)
            .unwrap()
            .flatten()
            .map(|d| d.path())
            .find(|dir| {
                dir.join("candidate.sqlite")
                    .metadata()
                    .is_ok_and(|m| m.len() > 0)
            })
        {
            break path;
        }
        if child.try_wait().unwrap().is_some() {
            panic!("No private restoration copy observed");
        }
        if Instant::now() > limit {
            let _ = child.kill();
            let _ = child.wait();
            panic!("Restoration never reached a decrypted scratch block");
        }
        thread::sleep(Duration::from_millis(1));
    };
    child.kill().unwrap();
    assert!(!child.wait().unwrap().success());
    assert!(!candidate.exists());
    assert_eq!(checksum(&original), original_hash);
    assert_eq!(checksum(&backup.join("backup.json")), digest);
    assert!(!scratch.join("native.sqlite3").exists());
    assert!(Store::open(scratch).await.is_err());
    let result = success(command().output().unwrap());
    assert_eq!(result["stage"], "review");
    assert_eq!(result["backup_sha256"], digest);
    history::Inspection::open(&candidate, result["review_sha256"].as_str().unwrap()).unwrap();
    assert!(Store::open(candidate).await.is_err());
    assert_eq!(checksum(&original), original_hash);
}
#[test]
fn a_replaced_journal_does_not_publish_a_candidate() {
    let case = Interruption::new();
    let mut command = case.command("finish");
    fs::write(&case.journal, b"{}").unwrap();
    assert_eq!(command.output().unwrap().status.code(), Some(1));
    assert!(!case.target.exists());
}
#[test]
fn the_retired_writer_marker_is_never_a_recovery_instruction() {
    let case = Interruption::new();
    fs::write(
        &case.journal,
        json!({"guard":"zeekagent.retired-writer.v1","binding_sha256":"0".repeat(64)}).to_string(),
    )
    .unwrap();
    assert_eq!(
        case.command("finish").output().unwrap().status.code(),
        Some(1)
    );
    assert!(!case.target.exists());
}
#[test]
fn a_damaged_rescue_set_blocks_finish_as_well_as_rollback() {
    let case = Interruption::new();
    fs::write(&case.rescue, b"substitute").unwrap();
    for action in ["finish", "rollback"] {
        assert_eq!(
            case.command(action).output().unwrap().status.code(),
            Some(1)
        );
        assert!(!case.target.exists());
    }
}
