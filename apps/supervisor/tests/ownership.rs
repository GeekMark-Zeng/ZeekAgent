#![cfg(windows)]

mod support;

use std::fs;
use std::io::Write;
use std::path::Path;
use std::process::Command;
use std::sync::OnceLock;

use support::{Owner, Probe};

fn install_fixture(target: &Path) {
    static EXECUTABLE: OnceLock<Vec<u8>> = OnceLock::new();
    let bytes = EXECUTABLE.get_or_init(|| {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("fixture.exe");
        let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/server.rs");
        let result = Command::new("rustc")
            .arg("--edition=2024")
            .arg(source)
            .arg("-o")
            .arg(&path)
            .status()
            .unwrap();
        assert!(result.success());
        fs::read(path).unwrap()
    });
    fs::write(target, bytes).unwrap();
}

fn launch() -> (Owner, Probe, Probe) {
    let owner = Owner::launch(install_fixture, "fixture", &"a9".repeat(32));
    let start = owner.message("STUDIO_CHILD_STARTED");
    let ready = owner.message("STUDIO_CORE_READY");
    assert_eq!(start["nonce"], "fixture");
    assert_eq!(start["nonce"], ready["nonce"]);
    assert_eq!(start["pid"], ready["pid"]);
    let server = Probe::attached(start["pid"].as_u64().unwrap() as u32);
    let child = Probe::attached(
        fs::read_to_string(owner.profile.join("descendant.pid"))
            .unwrap()
            .parse()
            .unwrap(),
    );
    (owner, server, child)
}

#[test]
fn shutdown_reaps_the_entire_tree_and_forwards_only_validated_output() {
    let (mut owner, server, child) = launch();
    writeln!(owner.process.stdin.as_mut().unwrap(), "shutdown").unwrap();
    assert!(owner.wait().success());
    server.assert_stopped();
    child.assert_stopped();
    assert_eq!(
        fs::read_to_string(owner.profile.join("stopped")).unwrap(),
        "graceful"
    );
    owner.assert_private();
}

#[test]
fn a_lost_owner_pipe_requests_graceful_shutdown() {
    let (mut owner, server, child) = launch();
    drop(owner.process.stdin.take());
    assert!(owner.wait().success());
    server.assert_stopped();
    child.assert_stopped();
    assert!(owner.profile.join("stopped").exists());
}

#[test]
fn forced_owner_exit_cannot_orphan_a_descendant() {
    let (mut owner, server, child) = launch();
    owner.process.kill().unwrap();
    owner.wait();
    server.assert_stopped();
    child.assert_stopped();
}

#[test]
fn duplicate_pairing_is_rejected() {
    let (mut owner, server, child) = launch();
    writeln!(
        owner.process.stdin.as_mut().unwrap(),
        "browser_pair {}",
        "a9".repeat(32)
    )
    .unwrap();
    assert!(!owner.wait().success());
    server.assert_stopped();
    child.assert_stopped();
    owner.assert_private();
}

#[test]
fn startup_errors_survive_a_fast_server_exit() {
    let mut owner = Owner::launch(install_fixture, "error", &"a9".repeat(32));
    owner.message("STUDIO_CHILD_STARTED");
    let problem = owner.message("STUDIO_CORE_ERROR");
    assert_eq!(problem["reason"], "data_directory_busy");
    assert!(!owner.wait().success());
    owner.assert_private();
}
