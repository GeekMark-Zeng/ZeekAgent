//! Optional observation on the same private, kill-on-close job that owns
//! this validation. No system-wide process enumeration and no command lines
//! leave this module. Unsupported or incomplete observations grant no proof.

use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::mem::{size_of, size_of_val};
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::path::{Path, PathBuf};
use std::ptr::null_mut;

use super::job::{Process, available};
use super::paths::absolute;
use windows_sys::Wdk::System::Threading::{
    NtQueryInformationProcess, ProcessBasicInformation, ProcessCommandLineInformation,
};
use windows_sys::Win32::Foundation::{
    FILETIME, INVALID_HANDLE_VALUE, LocalFree, UNICODE_STRING, WAIT_TIMEOUT,
};
use windows_sys::Win32::System::IO::{CreateIoCompletionPort, GetQueuedCompletionStatus};
use windows_sys::Win32::System::JobObjects::{
    IsProcessInJob, JOBOBJECT_ASSOCIATE_COMPLETION_PORT,
    JobObjectAssociateCompletionPortInformation, SetInformationJobObject,
};
use windows_sys::Win32::System::SystemServices::{
    JOB_OBJECT_MSG_EXIT_PROCESS, JOB_OBJECT_MSG_NEW_PROCESS,
};
use windows_sys::Win32::System::Threading::{
    GetProcessTimes, OpenProcess, PROCESS_BASIC_INFORMATION, PROCESS_QUERY_LIMITED_INFORMATION,
    QueryFullProcessImageNameW,
};
use windows_sys::Win32::UI::Shell::CommandLineToArgvW;

const MAX_CHILDREN: usize = 1024;
mod node;

#[derive(Default)]
pub(super) struct Observations {
    pub intervals: Vec<(String, usize, usize)>,
    pub node: Vec<(String, String)>,
}

struct Child {
    parent: u32,
    created: u64,
    arguments: Vec<String>,
}

fn member(job: &OwnedHandle, pid: u32, interpreter: &Path) -> Option<Child> {
    // SAFETY: limited query access only. We check membership before inspecting
    // any other data since the process number in an old event may be recycled.
    let handle = unsafe {
        let raw = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if raw.is_null() {
            return None;
        }
        OwnedHandle::from_raw_handle(raw)
    };
    let raw = handle.as_raw_handle();
    let mut belongs = 0;
    let mut image = vec![0u16; 32768];
    let mut length = image.len() as u32;
    let mut times = [FILETIME::default(); 4];
    let [created, exited, kernel, user] = &mut times;
    let mut basic = PROCESS_BASIC_INFORMATION::default();
    let mut used = 0;
    // SAFETY: all borrowed handles and writable output buffers have the
    // prescribed layout and live until each non-retaining API call returns.
    unsafe {
        if IsProcessInJob(raw, job.as_raw_handle(), &mut belongs) == 0
            || belongs == 0
            || QueryFullProcessImageNameW(raw, 0, image.as_mut_ptr(), &mut length) == 0
            || GetProcessTimes(raw, created, exited, kernel, user) == 0
            || NtQueryInformationProcess(
                raw,
                ProcessBasicInformation,
                (&mut basic as *mut PROCESS_BASIC_INFORMATION).cast(),
                size_of_val(&basic) as u32,
                &mut used,
            ) != 0
        {
            return None;
        }
    }
    if basic.UniqueProcessId != pid as usize || used as usize != size_of_val(&basic) {
        return None;
    }
    let path = String::from_utf16(image.get(..length as usize)?).ok()?;
    if !path.eq_ignore_ascii_case(interpreter.to_str()?) {
        return None;
    }
    let mut buffer = vec![0usize; 65560usize.div_ceil(size_of::<usize>())];
    let base = buffer.as_mut_ptr();
    let limit = size_of_val(buffer.as_slice());
    // SAFETY: pointer-aligned zeroed storage for a self-contained local
    // UNICODE_STRING and the returned text. Never follow a foreign pointer.
    let status = unsafe {
        NtQueryInformationProcess(
            raw,
            ProcessCommandLineInformation,
            base.cast(),
            limit as u32,
            &mut used,
        )
    };
    let used = used as usize;
    if status != 0 || used > limit || used < size_of::<UNICODE_STRING>() {
        return None;
    }
    // SAFETY: buffer alignment and the checked length cover the full header.
    let header = unsafe { base.cast::<UNICODE_STRING>().read() };
    let offset = header.Buffer.addr().checked_sub(base.addr())?;
    let len = usize::from(header.Length);
    if len == 0
        || !len.is_multiple_of(2)
        || !offset.is_multiple_of(2)
        || offset < size_of::<UNICODE_STRING>()
        || offset.checked_add(len)? > used
    {
        return None;
    }
    // SAFETY: take a slice inside the local allocation only, using its own provenance.
    let mut line =
        unsafe { std::slice::from_raw_parts(base.cast::<u16>().add(offset / 2), len / 2) }
            .to_owned();
    if line.contains(&0) {
        return None;
    }
    line.push(0);
    let mut count = 0i32;
    // SAFETY: line is a valid NUL-terminated input. The API returns a single
    // LocalAlloc-compatible array of count NUL-terminated strings.
    let pointers = unsafe { CommandLineToArgvW(line.as_ptr(), &mut count) };
    if pointers.is_null() {
        return None;
    }
    let args = if (2..=257).contains(&count) {
        // SAFETY: count and string terminators are guaranteed by CommandLineToArgvW.
        unsafe {
            std::slice::from_raw_parts(pointers, count as usize)
                .iter()
                .skip(1)
                .map(|&p| {
                    let mut n = 0;
                    while n < line.len() && *p.add(n) != 0 {
                        n += 1
                    }
                    if n == line.len() {
                        return None;
                    }
                    String::from_utf16(std::slice::from_raw_parts(p, n)).ok()
                })
                .collect::<Option<Vec<_>>>()
        }
    } else {
        None
    };
    // SAFETY: this is the sole allocation returned by CommandLineToArgvW.
    unsafe {
        LocalFree(pointers.cast());
    }
    Some(Child {
        parent: basic.InheritedFromUniqueProcessId.try_into().ok()?,
        created: (u64::from(created.dwHighDateTime) << 32) | u64::from(created.dwLowDateTime),
        arguments: args?,
    })
}

#[derive(Default)]
struct Intervals {
    starts: BTreeMap<u32, (String, usize)>,
    birth: BTreeMap<u32, u64>,
    exited: BTreeSet<u32>,
    uncertain: BTreeSet<u32>,
    completed: Vec<(u32, String, usize, usize)>,
}

impl Intervals {
    fn start(&mut self, root: &Path, pid: u32, child: Child, cursor: usize) {
        if self.uncertain.contains(&pid) {
            return;
        }
        if let Some(prior) = self.birth.insert(pid, child.created)
            && (!self.exited.remove(&pid) || prior == 0 || child.created <= prior)
        {
            self.uncertain.insert(pid);
            self.starts.remove(&pid);
            return;
        }
        let args = &child.arguments;
        let i = usize::from(args.first().is_some_and(|s| s == "-B"));
        let Some(script) = args.get(i).filter(|s| s.len() <= 4096) else {
            return;
        };
        let Ok(full) = absolute(Path::new(script)) else {
            return;
        };
        let Ok(relative) = full.strip_prefix(root) else {
            return;
        };
        if relative.extension().and_then(|s| s.to_str()) != Some("py") {
            return;
        }
        if let Some(relative) = relative.to_str() {
            self.starts
                .insert(pid, (relative.replace('\\', "/"), cursor));
        }
    }

    fn exit(&mut self, pid: u32, cursor: usize) {
        if self.birth.contains_key(&pid) && !self.exited.insert(pid) {
            self.uncertain.insert(pid);
        }
        if let Some((path, start)) = self.starts.remove(&pid)
            && cursor >= start
        {
            self.completed.push((pid, path, start, cursor));
        }
    }
}

pub(super) struct Monitor {
    port: OwnedHandle,
    interpreter: PathBuf,
    root: PathBuf,
    arguments: Vec<String>,
    runner: Option<u32>,
    intervals: Intervals,
    suites: Option<node::Suites>,
    children: usize,
    stopped: bool,
    failed: bool,
}

impl Monitor {
    pub fn attach(
        process: &Process,
        root: &Path,
        cwd: &Path,
        interpreter: &Path,
        arguments: &[String],
        startup: Option<String>,
    ) -> Option<Self> {
        let args = &arguments[usize::from(arguments.first().is_some_and(|s| s == "-B"))..];
        let image = interpreter.file_name()?;
        let node = image.eq_ignore_ascii_case("node.exe")
            && arguments.first().is_some_and(|arg| arg == "--test");
        let unittest = image.eq_ignore_ascii_case("python.exe")
            && matches!(args,[m,unittest,rest @ ..] if m=="-m" && unittest=="unittest"
            && rest.iter().any(|a| matches!(a.as_str(),"-v"|"--verbose")));
        if !cfg!(target_arch = "x86_64") || !(node || unittest) {
            return None;
        }
        // SAFETY: create an unnamed local port and attach it to this execution's
        // own job before releasing its suspended entry point. No inheritable handles.
        let port = unsafe {
            let raw = CreateIoCompletionPort(INVALID_HANDLE_VALUE, null_mut(), 0, 1);
            if raw.is_null() {
                return None;
            }
            let port = OwnedHandle::from_raw_handle(raw);
            let attach = JOBOBJECT_ASSOCIATE_COMPLETION_PORT {
                CompletionKey: std::ptr::without_provenance_mut(1),
                CompletionPort: raw,
            };
            if SetInformationJobObject(
                process.job().as_raw_handle(),
                JobObjectAssociateCompletionPortInformation,
                (&attach as *const JOBOBJECT_ASSOCIATE_COMPLETION_PORT).cast(),
                size_of_val(&attach) as u32,
            ) == 0
            {
                return None;
            }
            port
        };
        Some(Self {
            port,
            interpreter: interpreter.into(),
            root: root.into(),
            arguments: arguments.to_vec(),
            runner: None,
            intervals: Intervals::default(),
            suites: node.then(|| node::Suites::new(cwd, startup)),
            children: 0,
            stopped: false,
            failed: false,
        })
    }

    pub fn poll(&mut self, process: &Process, consumed: usize, wait_ms: u32) -> bool {
        if self.stopped || self.failed {
            return false;
        }
        // Bounded batches keep cancellation responsive under process churn.
        for i in 0..32 {
            let (mut event, mut key, mut value) = (0, 0, null_mut());
            // SAFETY: only our job object writes to this port. Its value is a
            // numeric process ID, never interpreted as an OVERLAPPED pointer.
            let ready = unsafe {
                GetQueuedCompletionStatus(
                    self.port.as_raw_handle(),
                    &mut event,
                    &mut key,
                    &mut value,
                    if i == 0 { wait_ms } else { 0 },
                )
            };
            if ready == 0 {
                self.failed =
                    io::Error::last_os_error().raw_os_error() != Some(WAIT_TIMEOUT as i32);
                return true;
            }
            let Ok(pid) = u32::try_from(value.addr()) else {
                self.failed = true;
                return false;
            };
            if key != 1 || pid == 0 || pid == process.identity.pid {
                continue;
            }
            if event == JOB_OBJECT_MSG_EXIT_PROCESS {
                if Some(pid) == self.runner {
                    self.stopped = true;
                    return true;
                }
                if let Some(suites) = &mut self.suites {
                    suites.exit(pid);
                } else {
                    self.intervals.exit(pid, consumed);
                }
                continue;
            }
            if event != JOB_OBJECT_MSG_NEW_PROCESS {
                continue;
            }
            self.children += 1;
            if self.children > MAX_CHILDREN + 1 {
                self.failed = true;
                return false;
            }
            let Some(child) = member(process.job(), pid, &self.interpreter) else {
                continue;
            };
            if let (Some(runner), Some(suites)) = (self.runner, &mut self.suites) {
                suites.start(&self.root, runner, pid, child);
            } else if self.runner.is_none() {
                if child.arguments == self.arguments {
                    self.runner = Some(pid)
                }
            } else if Some(child.parent) == self.runner {
                let Ok(pending) = available(&process.stderr) else {
                    self.failed = true;
                    return false;
                };
                self.intervals
                    .start(&self.root, pid, child, consumed.saturating_add(pending));
            }
        }
        true
    }

    pub fn finish(self) -> Observations {
        if self.failed {
            return Observations::default();
        }
        let intervals = self
            .intervals
            .completed
            .into_iter()
            .filter_map(|(pid, path, start, end)| {
                (!self.intervals.uncertain.contains(&pid)).then_some((path, start, end))
            })
            .collect();
        Observations {
            intervals,
            node: self.suites.map(node::Suites::finish).unwrap_or_default(),
        }
    }
}
