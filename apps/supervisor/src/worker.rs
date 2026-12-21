use std::ffi::{OsStr, OsString};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::mem::size_of;
use std::os::windows::ffi::OsStringExt;
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use windows_sys::Win32::Foundation::{
    FILETIME, GetLastError, HANDLE, HWND, INVALID_HANDLE_VALUE, SetLastError, WAIT_TIMEOUT,
};
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, PROCESSENTRY32W, Process32FirstW, Process32NextW, TH32CS_SNAPPROCESS,
};
use windows_sys::Win32::System::Threading::{
    CREATE_NO_WINDOW, GetCurrentProcess, GetProcessTimes, INFINITE, OpenProcess,
    PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SYNCHRONIZE, QueryFullProcessImageNameW,
    WaitForSingleObject,
};
use windows_sys::Win32::UI::HiDpi::{AreDpiAwarenessContextsEqual, GetWindowDpiAwarenessContext};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    GW_OWNER, GWL_STYLE, GWLP_HWNDPARENT, GetWindow, GetWindowLongPtrW, GetWindowThreadProcessId,
    IsWindowVisible, SetWindowLongPtrW, WS_CHILD,
};
use zeekagent_supervisor::owner::BrowserFiles;

const PRIVATE_PIPE: &str = r"\\.\pipe\zeek-browser-";

fn invalid() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        "Invalid browser supervisor request.",
    )
}

struct Options {
    owner: HWND,
    profile: PathBuf,
    development: Option<PathBuf>,
    scale: Option<f64>,
}

fn handle(value: &str) -> io::Result<HWND> {
    if !value.bytes().all(|b| b.is_ascii_digit()) {
        return Err(invalid());
    }
    value
        .parse::<usize>()
        .ok()
        .filter(|v| *v != 0)
        .map(|v| v as HWND)
        .ok_or_else(invalid)
}

impl Options {
    fn parse(mut args: impl Iterator<Item = OsString>) -> io::Result<Self> {
        let (mut owner, mut profile, mut development, mut scale) = (None, None, None, None);
        while let Some(key) = args.next() {
            let value = args.next().ok_or_else(invalid)?;
            match key.to_str() {
                Some("--owner") if owner.is_none() => {
                    owner = Some(handle(value.to_str().ok_or_else(invalid)?)?)
                }
                Some("--profile") if profile.is_none() => profile = Some(PathBuf::from(value)),
                Some("--development-app") if development.is_none() => {
                    development = Some(PathBuf::from(value))
                }
                Some("--device-scale-factor") if scale.is_none() => {
                    let number = value
                        .to_str()
                        .and_then(|s| s.parse::<f64>().ok())
                        .filter(|s| s.is_finite() && *s > 0.0)
                        .ok_or_else(invalid)?;
                    scale = Some(number);
                }
                _ => return Err(invalid()),
            }
        }
        let profile = profile.ok_or_else(invalid)?;
        if !profile.is_absolute()
            || profile.file_name() != Some(OsStr::new("profile"))
            || development.as_ref().is_some_and(|file| {
                !file.is_absolute()
                    || !matches!(
                        file.extension().and_then(|v| v.to_str()),
                        Some("js" | "cjs" | "mjs")
                    )
            })
        {
            return Err(invalid());
        }
        Ok(Self {
            owner: owner.ok_or_else(invalid)?,
            profile,
            development,
            scale,
        })
    }
}

fn parent_pid() -> io::Result<u32> {
    // SAFETY: the process list snapshot is read-only and owned below.
    let raw = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
    if raw == INVALID_HANDLE_VALUE {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: a successful snapshot must be released with CloseHandle.
    let snapshot = unsafe { OwnedHandle::from_raw_handle(raw) };
    let mut info = PROCESSENTRY32W {
        dwSize: size_of::<PROCESSENTRY32W>() as u32,
        ..Default::default()
    };
    // SAFETY: the initialized structure and snapshot live through enumeration.
    unsafe {
        let mut ok = Process32FirstW(snapshot.as_raw_handle(), &mut info);
        while ok != 0 {
            if info.th32ProcessID == std::process::id() && info.th32ParentProcessID != 0 {
                return Ok(info.th32ParentProcessID);
            }
            ok = Process32NextW(snapshot.as_raw_handle(), &mut info);
        }
    }
    Err(invalid())
}

fn creation(handle: HANDLE) -> io::Result<u64> {
    let [mut created, mut exit, mut kernel, mut user] = [FILETIME::default(); 4];
    // SAFETY: all four outputs are initialized and handle is a borrowed live process.
    if unsafe { GetProcessTimes(handle, &mut created, &mut exit, &mut kernel, &mut user) } == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(((created.dwHighDateTime as u64) << 32) | created.dwLowDateTime as u64)
}

fn owning_process(window: HWND) -> io::Result<u32> {
    let mut owner = 0;
    // SAFETY: Windows validates the opaque HWND, owner points to a writable u32.
    if unsafe { GetWindowThreadProcessId(window, &mut owner) } == 0 || owner == 0 {
        return Err(invalid());
    }
    Ok(owner)
}

fn studio(window: HWND) -> io::Result<(u32, OwnedHandle, PathBuf)> {
    let id = parent_pid()?;
    if owning_process(window)? != id {
        return Err(invalid());
    }
    // SAFETY: only a non-inheritable read/synchronize handle to the parent is requested.
    let raw = unsafe {
        OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SYNCHRONIZE,
            0,
            id,
        )
    };
    if raw.is_null() {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: OpenProcess transferred a real handle.
    let parent = unsafe { OwnedHandle::from_raw_handle(raw) };
    let mut buffer = vec![0u16; 32_768];
    let mut size = buffer.len() as u32;
    // SAFETY: the parent's handle remains live, the pseudo-handle is borrowed
    // and buffer spans the supplied UTF-16 code-unit count.
    unsafe {
        if creation(raw)? > creation(GetCurrentProcess())?
            || WaitForSingleObject(raw, 0) != WAIT_TIMEOUT
        {
            return Err(invalid());
        }
        if QueryFullProcessImageNameW(raw, 0, buffer.as_mut_ptr(), &mut size) == 0 {
            return Err(io::Error::last_os_error());
        }
    }
    let path = PathBuf::from(OsString::from_wide(&buffer[..size as usize]));
    Ok((id, parent, path))
}

fn bind(owner: HWND, source: HWND, parent: u32, worker: u32) -> io::Result<()> {
    if owning_process(owner)? != parent || owning_process(source)? != worker {
        return Err(invalid());
    }
    // SAFETY: the hidden top-level window was announced on this child's private
    // stdout. Check owner PID, child PID, DPI, visibility and absence of an owner
    // before assigning GWLP_HWNDPARENT. Never turn either window into a child.
    unsafe {
        let a = GetWindowDpiAwarenessContext(owner);
        let b = GetWindowDpiAwarenessContext(source);
        SetLastError(0);
        let style = GetWindowLongPtrW(source, GWL_STYLE);
        if (style == 0 && GetLastError() != 0)
            || style as u32 & WS_CHILD != 0
            || !GetWindow(source, GW_OWNER).is_null()
            || IsWindowVisible(source) != 0
            || a.is_null()
            || b.is_null()
            || AreDpiAwarenessContextsEqual(a, b) == 0
            || owning_process(source)? != worker
            || owning_process(owner)? != parent
        {
            return Err(invalid());
        }
        SetLastError(0);
        let previous = SetWindowLongPtrW(source, GWLP_HWNDPARENT, owner as isize);
        if previous != 0
            || GetLastError() != 0
            || GetWindow(source, GW_OWNER) != owner
            || owning_process(source)? != worker
            || owning_process(owner)? != parent
        {
            return Err(invalid());
        }
    }
    Ok(())
}

fn private_hex(value: &str, length: usize) -> bool {
    value.len() == length
        && value
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn channel(command: &mut Command) -> io::Result<()> {
    let pipe = std::env::var("ZEEK_BROWSER_PIPE").map_err(|_| invalid())?;
    let ticket = std::env::var("ZEEK_BROWSER_TICKET").map_err(|_| invalid())?;
    if !pipe
        .strip_prefix(PRIVATE_PIPE)
        .is_some_and(|s| private_hex(s, 48))
        || !private_hex(&ticket, 64)
    {
        return Err(invalid());
    }
    command.env_clear();
    for key in [
        "SystemRoot",
        "WINDIR",
        "SystemDrive",
        "TEMP",
        "TMP",
        "LOCALAPPDATA",
        "APPDATA",
        "ProgramData",
        "USERPROFILE",
        "USERNAME",
        "USERDOMAIN",
        "HOMEDRIVE",
        "HOMEPATH",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
    ] {
        if let Some(value) = std::env::var_os(key) {
            command.env(key, value);
        }
    }
    let system = PathBuf::from(std::env::var_os("SystemRoot").ok_or_else(invalid)?);
    if !system.is_absolute() {
        return Err(invalid());
    }
    let search = std::env::join_paths([system.join("System32"), system]).map_err(|_| invalid())?;
    command
        .env("Path", search)
        .env("ZEEK_BROWSER_PIPE", pipe)
        .env("ZEEK_BROWSER_TICKET", ticket);
    Ok(())
}

fn announcement(input: impl Read) -> io::Result<HWND> {
    let mut reader = BufReader::new(input.take(128));
    let mut text = String::new();
    while reader.read_line(&mut text)? > 0 {
        if !text.ends_with('\n') {
            return Err(invalid());
        }
        let line = text.trim_end_matches(['\r', '\n']);
        if !line.is_empty() {
            return handle(
                line.strip_prefix("ZEEK_BROWSER_WINDOW ")
                    .ok_or_else(invalid)?,
            );
        }
        text.clear();
    }
    Err(invalid())
}

fn check_profile(profile: &Path, pid: u32) -> io::Result<()> {
    let prefix = format!("worker-{pid}-");
    let suffix = profile
        .parent()
        .and_then(Path::file_name)
        .and_then(OsStr::to_str)
        .and_then(|v| v.strip_prefix(&prefix))
        .ok_or_else(invalid)?;
    let fields: Vec<_> = suffix.split('-').collect();
    if fields.len() != 5
        || !fields
            .iter()
            .zip([8, 4, 4, 4, 12])
            .all(|(field, width)| private_hex(field, width))
    {
        return Err(invalid());
    }
    Ok(())
}

pub fn run() -> io::Result<i32> {
    let options = Options::parse(std::env::args_os().skip(1))?;
    let (pid, parent, image) = studio(options.owner)?;
    check_profile(&options.profile, pid)?;
    let _files = BrowserFiles::open(&image, &options.profile, options.development.as_deref())?;
    let mut launch = Command::new(image);
    channel(&mut launch)?;
    if let Some(entry) = options.development {
        launch.arg(entry);
    }
    launch.arg("--zeek-browser-worker").arg(format!(
        "--user-data-dir={}",
        options.profile.to_str().ok_or_else(invalid)?
    ));
    if let Some(scale) = options.scale {
        launch.arg(format!("--force-device-scale-factor={scale}"));
    }
    std::thread::Builder::new()
        .name("browser-parent".into())
        .spawn(move || {
            // SAFETY: this thread owns the original process handle, preventing PID reuse.
            unsafe {
                WaitForSingleObject(parent.as_raw_handle(), INFINITE);
            }
            std::process::exit(1);
        })?;
    let mut child = launch
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    eprintln!("BROWSER_STAGE awaiting-window");
    let window = announcement(child.stdout.take().ok_or_else(invalid)?)?;
    eprintln!("BROWSER_STAGE binding-window");
    if child.try_wait()?.is_some() {
        return Err(invalid());
    }
    bind(options.owner, window, pid, child.id())?;
    writeln!(io::stdout(), "BOUND {}", child.id())?;
    io::stdout().flush()?;
    let code = child.wait()?.code().unwrap_or(1);
    Ok(if (0..=255).contains(&code) { code } else { 1 })
}
