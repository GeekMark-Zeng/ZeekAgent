//! Test-only Windows process group and counters, kept outside the shipped service.
//! A fresh launcher waits for a pipe frame before starting Electron. Its descendants
//! inherit a bounded job. Dropping the last job handle reaps the entire group.
use std::{
    collections::BTreeSet,
    env,
    io::{self, BufRead, Write},
    mem::{size_of, size_of_val},
    os::windows::{
        io::{AsRawHandle, RawHandle},
        process::CommandExt,
    },
    process::{self, Command, Stdio},
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};

type Handle = RawHandle;
use windows_sys::Win32::{
    Foundation::CloseHandle,
    System::{
        Diagnostics::ToolHelp::{
            CreateToolhelp32Snapshot, TH32CS_SNAPTHREAD, THREADENTRY32, Thread32First, Thread32Next,
        },
        JobObjects::{
            AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectBasicProcessIdList,
            JobObjectExtendedLimitInformation, QueryInformationJobObject, SetInformationJobObject,
        },
        ProcessStatus::{K32GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS as Memory},
        Threading::{
            CREATE_NO_WINDOW, GetProcessHandleCount, OpenProcess, PROCESS_QUERY_INFORMATION,
            PROCESS_VM_READ,
        },
    },
};

// The Win32 declaration ends in a flexible array of pointer-sized values.
#[repr(C)]
struct Members {
    assigned: u32,
    present: u32,
    pids: [usize; 256],
}

struct Owned(Handle);
impl Owned {
    fn new(handle: Handle) -> io::Result<Self> {
        if handle.is_null() || handle as usize == usize::MAX {
            return Err(io::Error::last_os_error());
        }
        Ok(Self(handle))
    }
}

impl Drop for Owned {
    fn drop(&mut self) {
        // SAFETY: every handle is created for this process and is closed once.
        unsafe { CloseHandle(self.0) };
    }
}

fn ok(value: i32) -> io::Result<()> {
    if value == 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

fn new_job() -> io::Result<Owned> {
    let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    // SAFETY: no name or attributes, with a bounded x64 extended-limits structure.
    unsafe {
        let job = Owned::new(CreateJobObjectW(std::ptr::null_mut(), std::ptr::null_mut()))?;
        ok(SetInformationJobObject(
            job.0,
            JobObjectExtendedLimitInformation,
            std::ptr::from_ref(&limits).cast(),
            size_of_val(&limits) as u32,
        ))?;
        Ok(job)
    }
}

fn members(job: &Owned, proxy: u32) -> io::Result<Option<BTreeSet<u32>>> {
    let mut data = Members {
        pids: [0; 256],
        assigned: 0,
        present: 0,
    };
    // SAFETY: fixed, aligned buffer. Overflow or incomplete snapshots are rejected.
    unsafe {
        ok(QueryInformationJobObject(
            job.0,
            JobObjectBasicProcessIdList,
            std::ptr::from_mut(&mut data).cast(),
            size_of::<Members>() as u32,
            std::ptr::null_mut(),
        ))?;
    }
    member_ids(&data, proxy)
}

fn member_ids(data: &Members, proxy: u32) -> io::Result<Option<BTreeSet<u32>>> {
    if data.assigned as usize > data.pids.len() || data.present > data.assigned {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "Invalid job process count",
        ));
    }
    // Windows can return fewer IDs than assigned even on a successful query.
    // An incomplete list is neither a memory sample nor proof of an empty job.
    if data.assigned != data.present {
        return Ok(None);
    }
    let mut ids = BTreeSet::new();
    for &raw in &data.pids[..data.present as usize] {
        let pid = u32::try_from(raw).map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
        if pid == 0 || !ids.insert(pid) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Invalid job process ID",
            ));
        }
    }
    ids.remove(&proxy);
    Ok(Some(ids))
}

fn process_memory(pid: u32, detailed: bool) -> io::Result<(Memory, u32)> {
    let mut data = Memory {
        cb: size_of::<Memory>() as u32,
        ..Default::default()
    };
    let mut handles = 0;
    // SAFETY: query access only. The API receives a live, exact-sized counter structure.
    unsafe {
        let process = Owned::new(OpenProcess(
            PROCESS_QUERY_INFORMATION | PROCESS_VM_READ,
            0,
            pid,
        ))?;
        ok(K32GetProcessMemoryInfo(process.0, &mut data, data.cb))?;
        if detailed {
            ok(GetProcessHandleCount(process.0, &mut handles))?;
        }
    }
    Ok((data, handles))
}

fn thread_count(pid: u32) -> io::Result<u32> {
    let mut threads = 0;
    // SAFETY: THREADENTRY32 has seven 32-bit fields, the first one is the structure size.
    unsafe {
        let snapshot = Owned::new(CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0))?;
        let mut data = THREADENTRY32::default();
        data.dwSize = size_of_val(&data) as u32;
        ok(Thread32First(snapshot.0, &mut data))?;
        loop {
            if data.th32OwnerProcessID == pid {
                threads += 1;
            }
            data.dwSize = size_of_val(&data) as u32;
            if Thread32Next(snapshot.0, &mut data) == 0 {
                let error = io::Error::last_os_error();
                if error.raw_os_error() != Some(18) {
                    return Err(error);
                }
                break;
            }
        }
    }
    assert!(threads > 0);
    Ok(threads)
}

fn sample(
    job: &Owned,
    proxy: u32,
    browser: u32,
    service: u32,
    driver: u32,
    detailed: bool,
) -> io::Result<()> {
    let Some(pids) = members(job, proxy)? else {
        println!("unstable");
        return Ok(());
    };
    assert!(!pids.contains(&driver) && !pids.contains(&service) && service != driver);
    let (data, handles) = process_memory(service, detailed)?;
    let (own, _) = process_memory(driver, false)?;
    let pages = pids
        .iter()
        .map(|&pid| process_memory(pid, detailed))
        .collect::<io::Result<Vec<_>>>();
    if !pids.contains(&browser) || members(job, proxy)?.as_ref() != Some(&pids) || pages.is_err() {
        println!("unstable");
        return Ok(());
    }
    let pages = pages?;
    let ws: usize = pages.iter().map(|(p, _)| p.WorkingSetSize).sum();
    let private: usize = pages.iter().map(|(p, _)| p.PagefileUsage).sum();
    let tree_handles: u64 = pages.iter().map(|(_, n)| u64::from(*n)).sum();
    let (host, host_handles) = &pages[pids.iter().position(|&pid| pid == browser).unwrap()];
    let threads = if detailed { thread_count(service)? } else { 0 };
    println!(
        "sample {} {} {} {} {} {} {} {} {} {} {} {browser} {} {host_handles} {tree_handles} {}",
        data.WorkingSetSize,
        data.PagefileUsage,
        data.PeakWorkingSetSize,
        data.PeakPagefileUsage,
        own.WorkingSetSize,
        own.PagefileUsage,
        ws,
        private,
        threads,
        handles,
        data.QuotaPagedPoolUsage,
        host.PagefileUsage,
        pages.len()
    );
    Ok(())
}

// This process cannot start its child until the supervisor has assigned the job.
// The startup frame is transferred only over these private pipes.
fn forward() -> io::Result<()> {
    let mut start = String::new();
    if io::stdin().read_line(&mut start)? == 0 {
        return Err(io::Error::other("Missing startup frame"));
    }
    let mut args = env::args_os().skip(2);
    let mut child = Command::new(args.next().unwrap())
        .args(args)
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()?;
    child
        .stdin
        .take()
        .unwrap()
        .write_all(start.trim_end().as_bytes())?;
    println!("{}", child.id());
    io::stdout().flush()?;
    process::exit(child.wait()?.code().unwrap_or(125));
}

pub fn run() -> io::Result<()> {
    if env::args().nth(1).as_deref() == Some("forward") {
        return forward();
    }
    let job = new_job()?;
    let mut proxy = Command::new(env::current_exe()?)
        .arg("forward")
        .args(env::args_os().skip(1))
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    // SAFETY: the launcher is our own child. A failed assignment drops the
    // startup pipe before it can create any further process.
    unsafe {
        ok(AssignProcessToJobObject(job.0, proxy.as_raw_handle()))?;
    }
    let (tx, requests) = mpsc::channel();
    thread::spawn(move || {
        for line in io::stdin().lines() {
            if tx.send(line).is_err() {
                break;
            }
        }
    });
    let start = requests
        .recv()
        .map_err(|_| io::Error::other("Missing startup frame"))??;
    writeln!(proxy.stdin.take().unwrap(), "{start}")?;
    let mut key = String::new();
    io::BufReader::new(proxy.stdout.take().unwrap()).read_line(&mut key)?;
    let browser = key.trim().parse().map_err(io::Error::other)?;
    println!("ready {browser}");
    io::stdout().flush()?;
    let status = loop {
        if let Some(status) = proxy.try_wait()? {
            break status;
        }
        match requests.recv_timeout(Duration::from_millis(25)) {
            Ok(line) => {
                let args: Vec<_> = line?
                    .split_whitespace()
                    .map(str::parse::<u32>)
                    .collect::<Result<_, _>>()
                    .map_err(io::Error::other)?;
                if args.len() != 3 {
                    return Err(io::Error::other("Invalid counter request"));
                }
                sample(&job, proxy.id(), browser, args[0], args[1], args[2] == 1)?;
                io::stdout().flush()?;
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                return Err(io::Error::other("Parent stopped"));
            }
        }
    };
    let deadline = Instant::now() + Duration::from_secs(3);
    while !members(&job, proxy.id())?.is_some_and(|ids| ids.is_empty()) {
        if Instant::now() >= deadline {
            return Err(io::Error::other("Leaked browser descendants"));
        }
        thread::sleep(Duration::from_millis(20));
    }
    drop(job);
    process::exit(status.code().unwrap_or(125));
}

#[cfg(test)]
mod tests {
    use super::*;

    fn list(assigned: u32, present: u32) -> Members {
        let mut pids = [0; 256];
        for (index, value) in pids.iter_mut().enumerate() {
            *value = 1000 + index;
        }
        Members {
            assigned,
            present,
            pids,
        }
    }

    #[test]
    fn partial_job_list_cannot_be_counted_as_a_complete_sample() {
        assert_eq!(member_ids(&list(22, 21), 1000).unwrap(), None);
    }

    #[test]
    fn missing_last_process_cannot_prove_that_shutdown_completed() {
        assert_eq!(member_ids(&list(1, 0), 1000).unwrap(), None);
    }

    #[test]
    fn complete_snapshot_excludes_only_the_supervisor_proxy() {
        let observed = member_ids(&list(3, 3), 1000).unwrap();
        assert_eq!(observed, Some(BTreeSet::from([1001, 1002])));
    }

    #[test]
    fn an_empty_complete_snapshot_confirms_no_descendants() {
        assert_eq!(
            member_ids(&list(0, 0), 1000).unwrap(),
            Some(BTreeSet::new())
        );
    }

    #[test]
    fn duplicate_ids_do_not_silently_undercount_the_tree() {
        let mut snapshot = list(2, 2);
        snapshot.pids[1] = snapshot.pids[0];
        assert_eq!(
            member_ids(&snapshot, 1000).unwrap_err().kind(),
            io::ErrorKind::InvalidData
        );
    }

    #[test]
    fn impossible_returned_count_is_an_error_instead_of_a_slice_panic() {
        let error = member_ids(&list(257, 257), 1000).unwrap_err();
        assert_eq!(error.kind(), io::ErrorKind::InvalidData);
    }
}
