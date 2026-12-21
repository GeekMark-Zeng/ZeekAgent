use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::Arc;
use std::sync::mpsc::{Receiver, channel};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::Value;
use windows_sys::Win32::Foundation::WAIT_OBJECT_0;
use windows_sys::Win32::System::Threading::{
    CREATE_NO_WINDOW, OpenProcess, PROCESS_SYNCHRONIZE, WaitForSingleObject,
};

pub struct Probe(OwnedHandle);

impl Probe {
    pub fn attached(pid: u32) -> Self {
        // SAFETY: synchronize only, for a PID supplied by our isolated test child.
        let process = unsafe { OpenProcess(PROCESS_SYNCHRONIZE, 0, pid) };
        assert!(!process.is_null(), "Expected an active child ({pid}).");
        // SAFETY: successful OpenProcess returned one owned handle.
        Self(unsafe { OwnedHandle::from_raw_handle(process) })
    }

    pub fn assert_stopped(&self) {
        // SAFETY: the captured handle identifies the same process even after PID reuse.
        assert_eq!(
            unsafe { WaitForSingleObject(self.0.as_raw_handle(), 5000) },
            WAIT_OBJECT_0
        );
    }
}

pub struct Owner {
    pub process: Child,
    pub profile: PathBuf,
    pub lines: Receiver<String>,
    pub directory: Arc<tempfile::TempDir>,
}

impl Drop for Owner {
    fn drop(&mut self) {
        if self.process.try_wait().ok().flatten().is_none() {
            let _ = self.process.kill();
            let _ = self.process.wait();
        }
    }
}

impl Owner {
    pub fn launch(install: impl FnOnce(&Path), nonce: &str, pairing: &str) -> Self {
        let directory = Arc::new(tempfile::tempdir().unwrap());
        let package = directory.path().join("trusted runtime");
        let profile = directory.path().join("test profile");
        fs::create_dir(&package).unwrap();
        fs::create_dir(&profile).unwrap();
        let owner = package.join("zeekagent-supervisor.exe");
        fs::copy(env!("CARGO_BIN_EXE_zeekagent-supervisor"), &owner).unwrap();
        install(&package.join("zeekagent-server.exe"));
        fs::write(
            directory.path().join("zeekagent-server.exe"),
            b"must not run",
        )
        .unwrap();
        Self::launch_existing(directory, nonce, pairing)
    }

    pub fn launch_existing(directory: Arc<tempfile::TempDir>, nonce: &str, pairing: &str) -> Self {
        let owner = directory
            .path()
            .join("trusted runtime/zeekagent-supervisor.exe");
        let profile = directory.path().join("test profile");
        let mut process = Command::new(owner)
            .arg("service")
            .arg("--data-dir")
            .arg(&profile)
            .arg("--nonce")
            .arg(nonce)
            .current_dir(directory.path())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .env("ZEEK_HOST", "0.0.0.0")
            .env("ZEEK_PORT", "99999")
            .env("ZEEK_DATA_DIR", "bad")
            .env("ZEEK_ALLOWED_ORIGINS", "*")
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .unwrap();
        let (send, lines) = channel();
        let stdout = process.stdout.take().unwrap();
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if send.send(line).is_err() {
                    return;
                }
            }
        });
        writeln!(process.stdin.as_mut().unwrap(), "browser_pair {pairing}").unwrap();
        Self {
            process,
            profile,
            lines,
            directory,
        }
    }

    pub fn message(&self, kind: &str) -> Value {
        let line = self
            .lines
            .recv_timeout(Duration::from_secs(15))
            .expect("Missing supervisor notice.");
        let (prefix, raw) = line.split_once(' ').unwrap();
        assert_eq!(prefix, kind);
        serde_json::from_str(raw).unwrap()
    }

    pub fn wait(&mut self) -> ExitStatus {
        let end = Instant::now() + Duration::from_secs(23);
        loop {
            if let Some(status) = self.process.try_wait().unwrap() {
                return status;
            }
            assert!(Instant::now() < end, "Supervisor did not stop on time.");
            thread::sleep(Duration::from_millis(10));
        }
    }

    pub fn assert_private(&mut self) {
        assert_eq!(
            fs::read(self.directory.path().join("zeekagent-server.exe")).unwrap(),
            b"must not run"
        );
        let mut diagnostics = String::new();
        self.process
            .stderr
            .take()
            .unwrap()
            .read_to_string(&mut diagnostics)
            .unwrap();
        assert!(!diagnostics.contains(&"a9".repeat(32)));
        assert!(self.lines.recv_timeout(Duration::from_secs(2)).is_err());
    }
}
