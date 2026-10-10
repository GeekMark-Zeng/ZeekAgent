//! A separate process records native exits even when panic hooks cannot run.

use crate::diagnostics::DiagnosticLog;
use serde_json::json;
use std::{
    io,
    os::windows::{
        io::{AsRawHandle, FromRawHandle, OwnedHandle},
        process::CommandExt,
    },
    path::Path,
    process::{Command, Stdio},
};
use windows_sys::Win32::{
    Foundation::{WAIT_FAILED, WAIT_OBJECT_0},
    System::Threading::{
        CREATE_NEW_PROCESS_GROUP, CREATE_NO_WINDOW, GetExitCodeProcess, INFINITE, OpenProcess,
        PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SYNCHRONIZE, WaitForSingleObject,
    },
};

const FLAG: &str = "--watch-process-exit";

pub struct ProcessMonitor {
    process: OwnedHandle,
    pid: u32,
    log: DiagnosticLog,
}

impl ProcessMonitor {
    pub fn open(pid: u32, path: &Path) -> io::Result<Self> {
        // Query and synchronization are sufficient. No memory access or debugging rights.
        let raw = unsafe {
            OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SYNCHRONIZE,
                0,
                pid,
            )
        };
        if raw.is_null() {
            return Err(io::Error::last_os_error());
        }
        // OpenProcess transfers ownership; OwnedHandle closes it on every return path.
        let process = unsafe { OwnedHandle::from_raw_handle(raw) };
        let mut log = DiagnosticLog::new(path.to_owned(), 1024 * 1024)?;
        log.write("process_monitor_attached", json!({"parent_pid": pid}), true)?;
        Ok(Self { process, pid, log })
    }

    pub fn wait(mut self) -> io::Result<u32> {
        // This runs only in the no-window helper, never on the desktop event loop.
        let result = unsafe { WaitForSingleObject(self.process.as_raw_handle(), INFINITE) };
        if result == WAIT_FAILED {
            return Err(io::Error::last_os_error());
        }
        if result != WAIT_OBJECT_0 {
            return Err(io::Error::other("Unexpected process wait result"));
        }
        let mut code = 0;
        if unsafe { GetExitCodeProcess(self.process.as_raw_handle(), &mut code) } == 0 {
            return Err(io::Error::last_os_error());
        }
        self.log.write(
            "native_process_exit",
            json!({
                "parent_pid": self.pid, "exit_code": code, "exit_code_hex": format!("0x{code:08X}"),
            }),
            true,
        )?;
        Ok(code)
    }
}

pub fn spawn(path: &Path) -> io::Result<()> {
    let child = Command::new(std::env::current_exe()?)
        .arg(FLAG)
        .arg(std::process::id().to_string())
        .arg(path)
        .creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()?;
    crate::diagnostics::record(
        "process_monitor_started",
        json!({"monitor_pid": child.id()}),
    );
    Ok(())
}

pub fn helper_exit_code() -> Option<i32> {
    let mut args = std::env::args_os().skip(1);
    if args.next()?.to_str() != Some(FLAG) {
        return None;
    }
    let result = (|| -> io::Result<()> {
        let pid = args
            .next()
            .and_then(|arg| arg.to_str()?.parse::<u32>().ok())
            .ok_or_else(|| io::Error::other("Missing parent process id"))?;
        let path = args
            .next()
            .ok_or_else(|| io::Error::other("Missing process log path"))?;
        ProcessMonitor::open(pid, Path::new(&path))?.wait()?;
        Ok(())
    })();
    Some(if result.is_ok() { 0 } else { 1 })
}
