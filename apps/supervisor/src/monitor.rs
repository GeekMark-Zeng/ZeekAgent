use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::os::windows::ffi::OsStrExt;
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::path::{Path, PathBuf};
use std::process;
use std::ptr::null;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use windows_sys::Win32::Foundation::WAIT_OBJECT_0;
use windows_sys::Win32::System::Threading::{
    CREATE_NEW_PROCESS_GROUP, CreateProcessW, DETACHED_PROCESS, GetExitCodeProcess, INFINITE,
    OpenProcess, PROCESS_INFORMATION, PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SYNCHRONIZE,
    STARTUPINFOW, TerminateProcess, WaitForSingleObject,
};

struct Options {
    pid: u32,
    log: PathBuf,
    ready: PathBuf,
    control: PathBuf,
    launch: bool,
}

fn invalid() -> io::Error {
    io::Error::from(io::ErrorKind::InvalidInput)
}

fn parse() -> io::Result<Options> {
    let (mut pid, mut log, mut ready, mut control, mut launch) = (None, None, None, None, false);
    let mut args = std::env::args_os().skip(1);
    while let Some(key) = args.next() {
        match key.to_str() {
            Some("--pid") if pid.is_none() => {
                pid = Some(
                    args.next()
                        .ok_or_else(invalid)?
                        .to_str()
                        .ok_or_else(invalid)?
                        .parse::<u32>()
                        .map_err(|_| invalid())?,
                );
            }
            Some("--log") if log.is_none() => {
                log = Some(PathBuf::from(args.next().ok_or_else(invalid)?))
            }
            Some("--ready") if ready.is_none() => {
                ready = Some(PathBuf::from(args.next().ok_or_else(invalid)?))
            }
            Some("--control") if control.is_none() => {
                control = Some(PathBuf::from(args.next().ok_or_else(invalid)?))
            }
            Some("--detach") if !launch => launch = true,
            _ => return Err(invalid()),
        }
    }
    let pid = pid
        .filter(|p| *p != 0 && *p != process::id())
        .ok_or_else(invalid)?;
    let log = log.ok_or_else(invalid)?;
    let control = control.ok_or_else(invalid)?;
    let ready = ready.ok_or_else(invalid)?;
    let control_suffix = control
        .file_name()
        .and_then(|f| f.to_str())
        .ok_or_else(invalid)?;
    if !log.is_absolute()
        || log.parent() != control.parent()
        || log.parent() != ready.parent()
        || !control_suffix.starts_with(&format!(
            "{}.{pid}.",
            log.file_name()
                .and_then(|f| f.to_str())
                .ok_or_else(invalid)?
        ))
        || !control_suffix.ends_with(".shutdown")
        || ready != control.with_file_name(format!("{control_suffix}.ready"))
        || ready.try_exists()?
        || control.try_exists()?
    {
        return Err(invalid());
    }
    Ok(Options {
        pid,
        log,
        ready,
        control,
        launch,
    })
}

fn start(args: &Options) -> io::Result<()> {
    // A launcher has inheritable pipe handles even if the next process
    // redirects stdin, stdout and stderr. Disable *all* handle inheritance.
    // Otherwise Electron waits for EOF while its watcher waits for Electron.
    let image = std::env::current_exe()?;
    let path: Vec<u16> = image.as_os_str().encode_wide().chain(Some(0)).collect();
    fn operand(path: &Path) -> io::Result<&str> {
        path.to_str()
            .filter(|s| !s.contains('"') && !s.ends_with('\\'))
            .ok_or_else(invalid)
    }
    let mut line: Vec<u16> = format!(
        r#""{}" --pid {} --log "{}" --control "{}" --ready "{}""#,
        operand(&image)?,
        args.pid,
        operand(&args.log)?,
        operand(&args.control)?,
        operand(&args.ready)?
    )
    .encode_utf16()
    .chain(Some(0))
    .collect();
    let startup = STARTUPINFOW {
        cb: std::mem::size_of::<STARTUPINFOW>() as u32,
        ..Default::default()
    };
    let mut child = PROCESS_INFORMATION::default();
    // SAFETY: the fixed current executable and mutable command line are
    // NUL-terminated. No parent handles, shell or borrowed values escape.
    let success = unsafe {
        CreateProcessW(
            path.as_ptr(),
            line.as_mut_ptr(),
            null(),
            null(),
            0,
            DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            null(),
            null(),
            &startup,
            &mut child,
        )
    };
    if success == 0 {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: CreateProcessW returned two fresh handles, neither shared.
    let watcher = unsafe { OwnedHandle::from_raw_handle(child.hProcess) };
    drop(unsafe { OwnedHandle::from_raw_handle(child.hThread) });
    let pid = child.dwProcessId;
    let until = Instant::now() + Duration::from_secs(5);
    while Instant::now() < until {
        // SAFETY: watcher remains open until after the ready handshake.
        if unsafe { WaitForSingleObject(watcher.as_raw_handle(), 0) } == WAIT_OBJECT_0 {
            return Err(invalid());
        }
        if fs::read_to_string(&args.ready).is_ok_and(|s| s == pid.to_string()) {
            writeln!(io::stdout().lock(), "STARTED:{pid}")?;
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    // SAFETY: this handle targets only the watcher just launched here.
    unsafe {
        TerminateProcess(watcher.as_raw_handle(), 1);
    }
    Err(io::Error::from(io::ErrorKind::TimedOut))
}

fn append(log: &Path, value: &serde_json::Value) -> io::Result<()> {
    if fs::symlink_metadata(log).is_ok_and(|md| md.is_symlink() || !md.is_file()) {
        return Err(invalid());
    }
    if fs::metadata(log).is_ok_and(|md| md.len() > 1024 * 1024) {
        fs::rename(log, log.with_extension("previous.log"))?;
    }
    let mut output = OpenOptions::new().create(true).append(true).open(log)?;
    writeln!(output, "{value}")
}

pub fn run() -> io::Result<()> {
    let args = parse()?;
    fs::create_dir_all(args.log.parent().ok_or_else(invalid)?)?;
    if args.launch {
        return start(&args);
    }
    // SAFETY: Request only synchronization and exit status. The successful
    // noninheritable handle is uniquely owned and kept live across both calls.
    let raw = unsafe {
        OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SYNCHRONIZE,
            0,
            args.pid,
        )
    };
    if raw.is_null() {
        return Err(io::Error::last_os_error());
    }
    let process = unsafe { OwnedHandle::from_raw_handle(raw) };
    let mut marker = OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(&args.ready)?;
    write!(marker, "{}", process::id())?;
    drop(marker);
    let mut code = 0u32;
    // SAFETY: The process handle is valid and the exit status is writable.
    let observed = unsafe {
        WaitForSingleObject(process.as_raw_handle(), INFINITE) == WAIT_OBJECT_0
            && GetExitCodeProcess(process.as_raw_handle(), &mut code) != 0
    };
    let requested = fs::read(&args.control).is_ok_and(|body| body == b"shutdown\n");
    let result = if observed {
        append(
            &args.log,
            &serde_json::json!({
                "timestamp_ms":SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis(),
                "event":"desktop_process_exit","pid":args.pid,"exit_code":code,"shutdown_requested":requested
            }),
        )
    } else {
        Err(io::Error::last_os_error())
    };
    let _ = fs::remove_file(&args.ready);
    if requested {
        let _ = fs::remove_file(&args.control);
    }
    result
}
