#![cfg(windows)]

use std::{
    io::Read,
    process::{Command, Stdio},
};
use studio_client::process_monitor::ProcessMonitor;

#[test]
fn records_a_nonzero_native_exit_without_a_panic_hook() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("process.log");
    let mut child = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "exit_probe", "--ignored"])
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    let monitor = ProcessMonitor::open(child.id(), &path).unwrap();
    drop(child.stdin.take());
    assert_eq!(monitor.wait().unwrap(), 0xC0000409);
    assert!(!child.wait().unwrap().success());
    let entries = std::fs::read_to_string(path).unwrap();
    let exit: serde_json::Value = serde_json::from_str(entries.lines().last().unwrap()).unwrap();
    assert_eq!(exit["event"], "native_process_exit");
    assert_eq!(exit["fields"]["parent_pid"], child.id());
    assert_eq!(exit["fields"]["exit_code_hex"], "0xC0000409");
}

#[test]
#[ignore = "Only invoked in an isolated subprocess by the process-monitor test"]
fn exit_probe() {
    std::io::stdin().read_to_end(&mut Vec::new()).unwrap();
    std::process::exit(0xC0000409_u32 as i32);
}
