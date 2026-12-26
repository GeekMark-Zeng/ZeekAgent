//! The executable alone cannot attest to a Studio installation. These
//! synthetic package files are inspected offline and never executed.
use super::*;
use serde_json::json;
use sha2::{Digest, Sha256};

const NATIVE: &[&str] = &[
    "zeekagent.exe",
    "zeekagent-server.exe",
    "zeekagent-supervisor.exe",
    "zeekagent-monitor.exe",
    "zeekagent-browser-worker.exe",
    "zeekagent-migrate.exe",
    "wxc-exec.exe",
    "RUST-NOTICES.txt",
    "MXC-LICENSE.md",
    "browser_sdk/node.exe",
    "browser_sdk/NODE-LICENSE.txt",
    "browser_sdk/electron.cjs",
    "browser_sdk/launch.cjs",
    "browser_sdk/schemas.json",
    "browser_sdk/check.cjs",
];
const LEGACY: &[&str] = &[
    "python.exe",
    "studio_core.py",
    "studio_supervisor.py",
    "studio_sdk_rebase.py",
    "studio_monitor.py",
    "studio_browser_worker.py",
    "studio_provider_runtime.py",
    "Lib/site-packages/zeekagent/__init__.py",
    "Lib/site-packages/zeekagent/service/api/app.py",
];

fn stage(root: &Path, old: bool) -> PathBuf {
    let dir = root
        .join(if old { "original" } else { "replacement" })
        .join("core-runtime");
    let mut files = json!({});
    for name in if old { LEGACY } else { NATIVE } {
        let file = dir.join(name);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        let bytes = if name.ends_with("__init__.py") {
            b"".as_slice()
        } else {
            name.as_bytes()
        };
        fs::write(&file, bytes).unwrap();
        files[name] = json!({"bytes":bytes.len(), "sha256":hex::encode(Sha256::digest(bytes))});
    }
    let mut receipt = json!({"target":"x86_64-pc-windows-msvc","sourceHash":"3a".repeat(32)});
    if old {
        receipt["python"] = json!("3.12.16");
        receipt["coreWheel"] = json!("zeekagent-1.0-py3-none-any.whl");
    } else {
        receipt["version"] = json!(1);
        receipt["operations"] = json!(200);
        receipt["compiler"] = json!("rustc");
        receipt["files"] = files;
    }
    fs::write(dir.join("studio-runtime.json"), receipt.to_string()).unwrap();
    dir
}

pub(super) fn install() -> (Exercise, PathBuf, PathBuf) {
    let mut e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    let root = e.case.source.parent().unwrap();
    let old = stage(root, true);
    let new = stage(root, false);
    e.legacy = old.join("python.exe");
    e.program = new.join("zeekagent-server.exe");
    (e, old, new)
}

#[test]
fn a_substituted_browser_component_prevents_switching_despite_the_same_server() {
    let (e, _, new) = install();
    let token = e.prepare();
    service::verify(&e.case.target, &token).unwrap();
    fs::write(new.join("browser_sdk/check.cjs"), "other").unwrap();
    assert!(service::activate(&e.case.target, &token).is_err());
    assert_eq!(
        service::status(&e.case.target).unwrap()["stage"],
        "verified"
    );
    assert!(e.marker().exists());
}

#[test]
fn a_changed_python_application_cannot_reclaim_its_retired_profile() {
    let (e, old, _) = install();
    let token = e.prepare();
    e.activate(&token);
    let source = old.join("Lib/site-packages/zeekagent/service/api/app.py");
    let original = fs::read(&source).unwrap();
    fs::write(&source, b"changed").unwrap();
    assert!(service::rollback(&e.case.target, &token).is_err());
    assert_eq!(service::status(&e.case.target).unwrap()["stage"], "held");
    assert!(e.marker().exists());
    fs::write(source, original).unwrap();
    assert_eq!(
        service::rollback(&e.case.target, &token).unwrap()["stage"],
        "retired"
    );
    assert!(!e.marker().exists());
}

#[test]
fn a_native_package_must_match_its_complete_receipt_before_the_old_writer_is_fenced() {
    let (e, _, new) = install();
    let receipt = new.join("studio-runtime.json");
    let bytes = fs::read(&receipt).unwrap();
    let mut missing: Value = serde_json::from_slice(&bytes).unwrap();
    missing["files"]
        .as_object_mut()
        .unwrap()
        .remove("browser_sdk/launch.cjs");
    fs::write(&receipt, missing.to_string()).unwrap();
    assert!(service::prepare(e.request()).is_err());
    fs::write(&receipt, bytes).unwrap();
    fs::write(new.join("unaccounted.dll"), b"not in the approved build").unwrap();
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
}

#[test]
fn changing_a_component_and_its_local_manifest_does_not_replace_the_original_binding() {
    let (e, _, new) = install();
    let token = e.prepare();
    let receipt = new.join("studio-runtime.json");
    let mut original: Value = serde_json::from_slice(&fs::read(&receipt).unwrap()).unwrap();
    let name = "zeekagent-supervisor.exe";
    let bytes = b"replacement";
    fs::write(new.join(name), bytes).unwrap();
    original["files"][name] =
        json!({"bytes":bytes.len(), "sha256":hex::encode(Sha256::digest(bytes))});
    fs::write(receipt, original.to_string()).unwrap();
    assert!(service::verify(&e.case.target, &token).is_err());
    assert_eq!(
        service::status(&e.case.target).unwrap()["stage"],
        "prepared"
    );
}

#[test]
fn a_missing_studio_receipt_cannot_fall_back_to_executable_only_binding() {
    let (e, old, new) = install();
    let marker = old.join("studio-runtime.json");
    let saved = old.join("saved.json");
    fs::rename(&marker, &saved).unwrap();
    assert!(service::prepare(e.request()).is_err());
    fs::rename(&saved, &marker).unwrap();
    fs::rename(new.join("studio-runtime.json"), new.join("saved.json")).unwrap();
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
}

#[test]
fn a_recognized_source_cache_may_disappear_but_cannot_authorize_another_program() {
    let (e, old, _) = install();
    let cache = old.join("__pycache__");
    fs::create_dir(&cache).unwrap();
    let bytecode = cache.join("studio_core.cpython-312.pyc");
    fs::write(&bytecode, "original bytecode").unwrap();
    let token = e.prepare();
    let sealed = service::status(&e.case.target).unwrap();
    assert!(sealed["legacy_runtime_sha256"].is_string());
    assert!(sealed["server_runtime_sha256"].is_string());
    fs::write(&bytecode, "replacement bytecode").unwrap();
    assert!(service::verify(&e.case.target, &token).is_err());
    fs::rename(&bytecode, e.case.source.join("preserved.pyc")).unwrap();
    fs::write(
        cache.join("studio_core.cpython-312.pyc.123456"),
        "temporary",
    )
    .unwrap();
    service::verify(&e.case.target, &token).unwrap();
    fs::write(cache.join("foreign.pyd"), "unexpected extension").unwrap();
    assert!(service::activate(&e.case.target, &token).is_err());
}

#[test]
fn an_orphaned_bytecode_module_is_never_classified_as_disposable() {
    let (e, old, _) = install();
    let cache = old.join("__pycache__");
    fs::create_dir(&cache).unwrap();
    let file = cache.join("other.cpython-312.pyc");
    fs::write(&file, "loadable").unwrap();
    let token = e.prepare();
    fs::rename(file, e.case.source.join("removed.pyc")).unwrap();
    assert!(service::verify(&e.case.target, &token).is_err());
}

fn attest(dir: &Path, file: &str) {
    let receipt = dir.join("studio-runtime.json");
    let mut current: Value = serde_json::from_slice(&fs::read(&receipt).unwrap()).unwrap();
    let mut source = fs::File::open(dir.join(file)).unwrap();
    let mut digest = Sha256::new();
    let size = std::io::copy(&mut source, &mut digest).unwrap();
    current["files"][file] = json!({"bytes":size, "sha256":hex::encode(digest.finalize())});
    fs::write(receipt, current.to_string()).unwrap();
}

#[test]
fn a_locally_listed_python_runtime_is_still_not_an_eligible_native_installation() {
    let (e, _, new) = install();
    fs::write(new.join("Python312.DLL"), "legacy").unwrap();
    attest(&new, "Python312.DLL");
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
}

#[tokio::test]
async fn startup_checks_the_bundle_that_owns_the_physical_profile() {
    // Only the copied test executable runs this branch. Derive the synthetic
    // sibling from that executable, never from an environment-provided path.
    const CHALLENGE: &str = "ZEEK_TEST_REPAIR_BINDING";
    const DENIED: &str = "ZEEK_TEST_CHANGED_COMPANION";
    if let Ok(token) = std::env::var(CHALLENGE) {
        let exe = std::env::current_exe().unwrap().canonicalize().unwrap();
        let root = exe.ancestors().nth(3).unwrap();
        assert!(root.starts_with(std::env::temp_dir().canonicalize().unwrap()));
        assert_eq!(
            exe,
            root.join("replacement/core-runtime/zeekagent-server.exe")
        );
        let home = root.join("original");
        let candidate = home.join("core-dev.native");
        assert_eq!(
            service::status(&candidate).unwrap()["binding_sha256"],
            token
        );
        let opened = Store::open(home.join("core-dev")).await;
        if std::env::var_os(DENIED).is_some() {
            assert!(opened.is_err());
        } else {
            let store = opened.unwrap();
            assert_eq!(store.directory(), candidate.canonicalize().unwrap());
            store.shutdown().await.unwrap();
        }
        return;
    }
    let (e, _, new) = install();
    fs::copy(std::env::current_exe().unwrap(), &e.program).unwrap();
    attest(&new, "zeekagent-server.exe");
    let token = e.prepare();
    e.activate(&token);
    let check = |changed| {
        let mut child = Command::new(&e.program);
        child
            .args([
                "--exact",
                "cutover::runtime::startup_checks_the_bundle_that_owns_the_physical_profile",
            ])
            .env(CHALLENGE, &token)
            .env_remove(DENIED);
        if changed {
            child.env(DENIED, "yes");
        }
        let result = child.output().unwrap();
        let observed = String::from_utf8_lossy(&result.stdout);
        assert!(
            result.status.success() && observed.contains("1 passed"),
            "{observed}"
        );
    };
    check(false);
    fs::write(new.join("browser_sdk/launch.cjs"), "changed").unwrap();
    check(true);
    assert!(e.marker().exists());
}

fn changed_profile(e: &Exercise) -> Value {
    let token = e.prepare();
    e.activate(&token);
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    db.execute(
        "UPDATE zeek_cutover SET first_write=json_object('table','zeek_events','verb','INSERT')",
        [],
    )
    .unwrap();
    drop(db);
    service::status(&e.case.target).unwrap()
}

fn candidate(e: &Exercise, state: &Value, program: &Path) -> zeekagent_storage::Result<Value> {
    let raw = fs::read(program).unwrap();
    service::rebind(service::Rebind {
        target: &e.case.target,
        binding_sha256: state["binding_sha256"].as_str().unwrap(),
        manifest_sha256: state["manifest_sha256"].as_str().unwrap(),
        source_epoch_sha256: state["source_epoch_sha256"].as_str().unwrap(),
        target_epoch_sha256: state["target_epoch_sha256"].as_str().unwrap(),
        current_server_sha256: state["server_sha256"].as_str().unwrap(),
        service_sha256: &hex::encode(Sha256::digest(raw)),
        service_program: program,
        operator: "offline_repair",
    })
}

#[test]
fn runtime_refresh_preserves_all_registered_bundles_until_observation_ends() {
    let (e, _, initial) = install();
    let original = changed_profile(&e);
    let repaired = stage(
        &e.case.source.parent().unwrap().join("verified-repair"),
        false,
    );
    let program = repaired.join("zeekagent-server.exe");
    fs::write(&program, b"replacement build").unwrap();
    attest(&repaired, "zeekagent-server.exe");
    let bound = candidate(&e, &original, &program).unwrap();
    assert_ne!(
        bound["server_runtime_sha256"],
        original["server_runtime_sha256"]
    );
    for root in [&initial, &repaired] {
        assert!(service::check_runtime_update(&e.case.source, root).is_err());
    }
    let token = bound["binding_sha256"].as_str().unwrap();
    service::resume(&e.case.target, token).unwrap();
    service::complete(&e.case.target, token).unwrap();
    for root in [&initial, &repaired] {
        assert!(service::check_runtime_update(&e.case.source, root).is_ok());
    }
}

#[test]
fn an_observed_package_cannot_be_rebound_as_an_unsealed_single_executable() {
    let (e, _, _) = install();
    let state = changed_profile(&e);
    let single = e.case.source.parent().unwrap().join("zeekagent-server.exe");
    fs::write(&single, b"standalone").unwrap();
    assert!(candidate(&e, &state, &single).is_err());
    assert_eq!(service::status(&e.case.target).unwrap(), state);
    assert!(e.marker().exists());
}

#[test]
fn another_writable_name_for_an_imported_python_module_prevents_sealing() {
    let (e, old, _) = install();
    fs::hard_link(old.join("studio_core.py"), e.case.source.join("other.py")).unwrap();
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
}

fn workspace_probe(e: &Exercise, path: &Path) -> zeekagent_storage::Result<()> {
    let db = rusqlite::Connection::open_with_flags(
        e.case.target.join("native.sqlite3"),
        rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
    )
    .unwrap();
    let mut operation = Call::new("createWorkspace");
    operation.body = json!({"root_path":path});
    zeekagent_storage::conversations::prepare(&db, &mut operation)
}

#[test]
fn an_observed_legacy_runtime_is_still_reserved_before_rollback() {
    let mut e = Exercise::new();
    let old = stage(&e.case.source.parent().unwrap().join("keep"), true);
    e.legacy = old.join("python.exe");
    let token = e.prepare();
    e.activate(&token);
    let unrelated = old.parent().unwrap().join("examples/core-runtime");
    fs::create_dir_all(&unrelated).unwrap();
    workspace_probe(&e, &unrelated).unwrap();
    for path in [&old, &old.join("Lib"), old.parent().unwrap()] {
        assert_eq!(workspace_probe(&e, path).unwrap_err().status, 403);
    }
    assert_eq!(
        service::rollback(&e.case.target, &token).unwrap()["stage"],
        "retired"
    );
    assert!(!e.marker().exists());
}

#[test]
fn observed_runtime_reservations_follow_the_complete_approved_repair_chain() {
    let (e, old, initial) = install();
    let mut state = changed_profile(&e);
    let mut protected = vec![initial.join("browser_sdk"), old.join("Lib")];
    for key in ["first-repair", "second-repair"] {
        let dir = stage(&e.case.source.parent().unwrap().join(key), false);
        let program = dir.join("zeekagent-server.exe");
        fs::write(&program, key).unwrap();
        attest(&dir, "zeekagent-server.exe");
        let bound = candidate(&e, &state, &program).unwrap();
        assert_eq!(candidate(&e, &state, &program).unwrap(), bound);
        let token = bound["binding_sha256"].as_str().unwrap();
        state = service::resume(&e.case.target, token).unwrap();
        protected.push(dir.join("browser_sdk"));
    }
    for path in &protected {
        assert_eq!(workspace_probe(&e, path).unwrap_err().status, 403);
    }
    let token = state["binding_sha256"].as_str().unwrap();
    service::complete(&e.case.target, token).unwrap();
    for path in &protected {
        workspace_probe(&e, path).unwrap();
    }
    assert!(e.marker().exists());
}

#[test]
fn a_standalone_legacy_program_reserves_only_its_file() {
    let mut e = Exercise::new();
    let dev = e.case.source.parent().unwrap().join("developer");
    let other = dev.join("tools");
    fs::create_dir_all(&other).unwrap();
    e.legacy = dev.join("python.exe");
    fs::write(&e.legacy, "standalone synthetic interpreter").unwrap();
    let token = e.prepare();
    e.activate(&token);
    workspace_probe(&e, &other).unwrap();
    assert_eq!(workspace_probe(&e, &dev).unwrap_err().status, 403);
}

#[test]
fn a_standalone_program_under_an_existing_project_cannot_retire_the_old_writer() {
    let mut e = Exercise::new();
    e.legacy = e.case.source.join("project/python.exe");
    fs::write(&e.legacy, "standalone synthetic interpreter").unwrap();
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
    assert!(service::status(&e.case.target).is_err());
}

#[test]
fn an_installation_cannot_own_the_only_registered_cold_backup() {
    let (mut e, old, _) = install();
    e.backup = old.join("cold.db");
    fs::copy(e.source.join("zeek.db"), &e.backup).unwrap();
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
    assert!(service::status(&e.case.target).is_err());
}

#[cfg(windows)]
#[test]
fn a_component_added_after_enumeration_cannot_escape_the_release_check() {
    let (e, _, new) = install();
    let first = new.join("MXC-LICENSE.md");
    let extra = new.join("browser_sdk/late.cjs");
    // Give the traversal an ordinary later leaf to hash. Detect the exact
    // transition from enumeration to content verification by share mode.
    fs::File::create(new.join("wxc-exec.exe"))
        .unwrap()
        .set_len(16 * 1024 * 1024)
        .unwrap();
    attest(&new, "wxc-exec.exe");
    let pinned = || match fs::OpenOptions::new().write(true).open(&first) {
        Ok(_) => false,
        Err(err) if err.raw_os_error() == Some(32) => true,
        Err(err) => panic!("The synthetic file was not writable: {err}"),
    };
    assert!(!pinned());
    // A transient probe may itself prevent a pin. Retry only when no pin
    // or mutation was observed and the old owner remains unaffected.
    for _ in 0..8 {
        let result = std::thread::scope(|scope| {
            let checking = scope.spawn(|| service::prepare(e.request()));
            while !checking.is_finished() {
                if pinned() {
                    fs::write(&extra, b"new component").unwrap();
                    assert!(pinned(), "The insertion did not occur during verification.");
                    break;
                }
                std::thread::yield_now();
            }
            checking.join().unwrap()
        });
        if extra.exists() {
            assert!(result.is_err(), "An unlisted component was accepted.");
            assert!(!e.marker().exists());
            assert!(service::status(&e.case.target).is_err());
            return;
        }
        assert!(result.is_err() && !e.marker().exists());
    }
    panic!("The inventory never acquired the first synthetic leaf.");
}

#[test]
fn another_studio_home_cannot_refresh_an_observed_runtime() {
    let (e, old, new) = install();
    let other = tempfile::tempdir().unwrap();
    let permits = |root: &Path| service::check_runtime_update(other.path(), root).is_ok();
    assert!(permits(&new));
    let token = e.prepare();
    assert!(!permits(&old));
    assert!(!permits(&new));
    assert!(permits(&stage(
        &e.case.source.parent().unwrap().join("independent"),
        false
    )));
    service::verify(&e.case.target, &token).unwrap();
    assert!(!permits(&new));
    service::rollback(&e.case.target, &token).unwrap();
    assert!(permits(&new));
}

#[test]
fn another_studio_home_must_keep_every_repaired_build_until_completion() {
    let (e, old, new) = install();
    let owner = changed_profile(&e);
    let other = tempfile::tempdir().unwrap();
    let repaired = stage(
        &e.case.source.parent().unwrap().join("replacement-bundle"),
        false,
    );
    let program = repaired.join("zeekagent-server.exe");
    fs::write(&program, b"corrected program").unwrap();
    attest(&repaired, "zeekagent-server.exe");
    let status = candidate(&e, &owner, &program).unwrap();
    let token = status["binding_sha256"].as_str().unwrap();
    let permits = |root: &Path| service::check_runtime_update(other.path(), root).is_ok();
    assert!(!permits(&repaired));
    service::resume(&e.case.target, token).unwrap();
    for bundle in [&old, &new, &repaired] {
        assert!(!permits(bundle));
    }
    service::complete(&e.case.target, token).unwrap();
    for bundle in [&old, &new, &repaired] {
        assert!(permits(bundle));
    }
}

#[test]
fn changing_a_runtime_reservation_cannot_delete_the_replacement_document() {
    let (e, _, new) = install();
    let token = e.prepare();
    e.activate(&token);
    let hold = fs::read_dir(new.parent().unwrap())
        .unwrap()
        .map(|item| item.unwrap().path())
        .find(|item| item.extension().is_some_and(|ext| ext == "hold"))
        .unwrap();
    let saved = fs::read(&hold).unwrap();
    fs::write(&hold, b"unrelated document").unwrap();
    assert!(service::complete(&e.case.target, &token).is_err());
    assert_eq!(fs::read(&hold).unwrap(), b"unrelated document");
    fs::write(&hold, saved).unwrap();
    service::complete(&e.case.target, &token).unwrap();
    assert!(!hold.exists());
    assert!(service::complete(&e.case.target, &token).is_err());
}

#[test]
fn completing_one_owner_cannot_release_a_shared_runtime_for_another() {
    let (first, _, new) = install();
    let (mut second, _, _) = install();
    second.program = first.program.clone();
    let first_token = first.prepare();
    let second_token = second.prepare();
    first.activate(&first_token);
    service::complete(&first.case.target, &first_token).unwrap();
    assert!(service::check_runtime_update(&first.case.source, &new).is_err());
    second.activate(&second_token);
    service::complete(&second.case.target, &second_token).unwrap();
    assert!(service::check_runtime_update(&first.case.source, &new).is_ok());
}

#[test]
fn a_failed_second_reservation_does_not_leave_the_first_program_blocked() {
    let (e, old, new) = install();
    let db = e.case.target.join("native.sqlite3");
    let ready = fs::read(&db).unwrap();
    let token = e.prepare();
    let hold = fs::read_dir(new.parent().unwrap())
        .unwrap()
        .map(|item| item.unwrap().path())
        .find(|item| item.extension().is_some_and(|ext| ext == "hold"))
        .unwrap();
    service::rollback(&e.case.target, &token).unwrap();
    // Reproduce the same handoff on this fixture's initial reviewed bytes
    // with an unrelated document blocking only the second reservation.
    fs::write(&db, ready).unwrap();
    fs::write(&hold, "not a reservation").unwrap();
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
    assert_eq!(fs::read(&hold).unwrap(), b"not a reservation");
    let other = tempfile::tempdir().unwrap();
    assert!(service::check_runtime_update(other.path(), &old).is_ok());
}

#[test]
fn installation_checks_cover_other_profiles_bundles_anywhere_under_the_installation() {
    let (mut e, _, _) = install();
    let app = e.case.source.parent().unwrap().join("studio");
    let runtime = stage(&app.join("resources").join("retained"), false);
    e.program = runtime.join("zeekagent-server.exe");
    let homes = [e.case.source.parent().unwrap().join("unrelated")];
    assert!(service::check_studio_install(&homes, &app).is_ok());
    let token = e.prepare();
    assert!(service::check_studio_install(&homes, &app).is_err());
    service::rollback(&e.case.target, &token).unwrap();
    assert!(service::check_studio_install(&homes, &app).is_ok());
}
