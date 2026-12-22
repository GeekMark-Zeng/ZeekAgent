#![cfg(windows)]
use std::{
    fs,
    io::{Read, Write},
    os::windows::process::CommandExt,
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};
use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;

#[test]
#[ignore = "Child process fixture. Wait for the test owner to signal shutdown."]
fn wait_for_exit() {
    thread::spawn(|| {
        thread::sleep(Duration::from_secs(9));
        std::process::exit(99);
    });
    let mut signal = [0; 1];
    let _ = std::io::stdin().read_exact(&mut signal);
    std::process::exit(i32::from(signal[0]));
}

fn observe(expected: u8) {
    let root = tempfile::tempdir().unwrap();
    let mut target = Command::new(std::env::current_exe().unwrap())
        .args(["--ignored", "--exact", "wait_for_exit"])
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let pid = target.id();
    let log = root.path().join("exit.log");
    let control = root.path().join(format!("exit.log.{pid}.scope.shutdown"));
    let ready = root
        .path()
        .join(format!("exit.log.{pid}.scope.shutdown.ready"));
    let output = Command::new(env!("CARGO_BIN_EXE_zeekagent-monitor"))
        .arg("--pid")
        .arg(pid.to_string())
        .arg("--log")
        .arg(&log)
        .arg("--control")
        .arg(&control)
        .arg("--ready")
        .arg(&ready)
        .arg("--detach")
        .creation_flags(CREATE_NO_WINDOW)
        .output()
        .unwrap();
    assert!(output.status.success());
    let child = fs::read_to_string(&ready).unwrap();
    assert_eq!(
        String::from_utf8(output.stdout).unwrap().trim(),
        format!("STARTED:{child}")
    );
    assert!(target.try_wait().unwrap().is_none());
    if expected == 0 {
        fs::write(&control, b"shutdown\n").unwrap()
    }
    target.stdin.take().unwrap().write_all(&[expected]).unwrap();
    assert_eq!(target.wait().unwrap().code(), Some(i32::from(expected)));
    let limit = Instant::now() + Duration::from_secs(4);
    while ready.exists() || control.exists() {
        assert!(Instant::now() < limit);
        thread::sleep(Duration::from_millis(20));
    }
    let record: serde_json::Value = serde_json::from_slice(&fs::read(&log).unwrap()).unwrap();
    assert_eq!(record["pid"], pid);
    assert_eq!(record["exit_code"], expected);
    assert_eq!(record["shutdown_requested"], expected == 0);
}

#[test]
fn acknowledged_shutdown_does_not_hold_the_desktop_alive() {
    observe(0)
}

#[test]
fn unexpected_exit_keeps_the_windows_exit_status() {
    observe(17)
}
