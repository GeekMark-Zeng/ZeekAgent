//! Native process ownership and trusted resource paths for the dedicated supervisor.

use std::fs::{File, OpenOptions};
use std::io;
use std::mem::size_of_val;
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::path::{Component, Path, PathBuf, Prefix};
use std::ptr::null;

use windows_sys::Win32::Foundation::{HANDLE_FLAG_INHERIT, SetHandleInformation};
use windows_sys::Win32::Storage::FileSystem::{
    FILE_ATTRIBUTE_REPARSE_POINT, FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT,
    FILE_READ_ATTRIBUTES, FILE_SHARE_READ, FILE_SHARE_WRITE, FILE_TRAVERSE, FILE_TYPE_PIPE,
    GetFileType,
};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation,
    SetInformationJobObject,
};
use windows_sys::Win32::System::Threading::GetCurrentProcess;

fn invalid() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidInput,
        "Invalid private supervisor resource.",
    )
}

/// Call once in the supervisor process, before launching anything. The OS releases the
/// sole non-inheritable handle at ExitProcess, including on a forced desktop shutdown.
pub fn own_tree() -> io::Result<OwnedHandle> {
    let stdin = io::stdin();
    let input = stdin.as_raw_handle();
    // SAFETY: input is borrowed from this process. No child may inherit the desktop control channel.
    unsafe {
        if GetFileType(input) != FILE_TYPE_PIPE {
            return Err(invalid());
        }
        if SetHandleInformation(input, HANDLE_FLAG_INHERIT, 0) == 0 {
            return Err(io::Error::last_os_error());
        }
    }
    own_process_tree()
}

/// Assign the current trusted supervisor before creating any descendants.
/// The service entry additionally requires its private parent pipe.
pub fn own_process_tree() -> io::Result<OwnedHandle> {
    // SAFETY: null attributes and name produce a new private, non-inheritable job.
    let raw = unsafe { CreateJobObjectW(null(), null()) };
    if raw.is_null() {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: successful CreateJobObjectW gave the supervisor ownership of this handle.
    let job = unsafe { OwnedHandle::from_raw_handle(raw) };
    let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    // SAFETY: the job remains open, the class matches this structure and the only assigned
    // process is this supervisor. Its children inherit membership from their first instruction.
    unsafe {
        if SetInformationJobObject(
            raw,
            JobObjectExtendedLimitInformation,
            (&info as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
            size_of_val(&info) as u32,
        ) == 0
            || AssignProcessToJobObject(raw, GetCurrentProcess()) == 0
        {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(job)
}

pub struct Resources {
    pub server: PathBuf,
    pub root: PathBuf,
    _guards: Vec<File>,
}

fn location(path: &Path, guards: &mut Vec<File>) -> io::Result<()> {
    match path.components().next() {
        Some(Component::Prefix(prefix))
            if matches!(prefix.kind(), Prefix::Disk(_) | Prefix::VerbatimDisk(_)) => {}
        _ => return Err(invalid()),
    }
    if !path.is_absolute() || path.parent().is_none() {
        return Err(invalid());
    }
    for component in path.components().skip(2) {
        let Component::Normal(name) = component else {
            return Err(invalid());
        };
        let name = name.to_str().ok_or_else(invalid)?;
        if name.ends_with([' ', '.']) || name.contains(':') {
            return Err(invalid());
        }
    }
    let parents: Vec<_> = path.ancestors().filter(|p| p.parent().is_some()).collect();
    for part in parents.into_iter().rev() {
        // Attribute-only access does not deny a concurrent directory rename.
        let dir = OpenOptions::new()
            .access_mode(FILE_READ_ATTRIBUTES | FILE_TRAVERSE)
            .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
            .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE)
            .open(part)?;
        let meta = dir.metadata()?;
        if !meta.is_dir() || meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err(invalid());
        }
        guards.push(dir);
    }
    Ok(())
}

impl Resources {
    /// The executable is fixed relative to this app, never resolved via the profile, CWD or PATH.
    pub fn open(data_dir: &Path) -> io::Result<Self> {
        let owner = std::env::current_exe()?;
        let root = owner.parent().ok_or_else(invalid)?.to_path_buf();
        let mut guards = Vec::new();
        location(&root, &mut guards)?;
        location(data_dir, &mut guards)?;
        let package = root.canonicalize()?;
        let profile = data_dir.canonicalize()?;
        if package.starts_with(&profile) || profile.starts_with(&package) {
            return Err(invalid());
        }
        // Pin both ends before launching the server. The server verifies
        // the offline binding and could still reject this directory.
        if let Some(name) = data_dir.file_name().and_then(|s| s.to_str())
            && (name.eq_ignore_ascii_case("core") || name.eq_ignore_ascii_case("core-dev"))
        {
            let sibling = data_dir.with_extension("native");
            match sibling.symlink_metadata() {
                Ok(_) => {
                    location(&sibling, &mut guards)?;
                    let candidate = sibling.canonicalize()?;
                    if package.starts_with(&candidate) || candidate.starts_with(&package) {
                        return Err(invalid());
                    }
                }
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                Err(e) => return Err(e),
            }
        }
        let server = root.join("zeekagent-server.exe");
        let file = OpenOptions::new()
            .read(true)
            .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
            .share_mode(FILE_SHARE_READ)
            .open(&server)?;
        let metadata = file.metadata()?;
        if !metadata.is_file() || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err(invalid());
        }
        guards.push(file);
        Ok(Self {
            server,
            root,
            _guards: guards,
        })
    }
}

/// Keep the actual parent image, optional development entry and isolated
/// Chromium profile stable until Windows has retired their worker.
pub struct BrowserFiles(Vec<File>);

impl BrowserFiles {
    pub fn open(image: &Path, profile: &Path, development: Option<&Path>) -> io::Result<Self> {
        if profile.file_name() != Some("profile".as_ref()) {
            return Err(invalid());
        }
        let mut pinned = Self(Vec::new());
        location(profile, &mut pinned.0)?;
        if profile.read_dir()?.next().is_some() {
            return Err(invalid());
        }
        for source in [Some(image), development].into_iter().flatten() {
            location(source.parent().ok_or_else(invalid)?, &mut pinned.0)?;
            let filename = source
                .file_name()
                .and_then(|s| s.to_str())
                .ok_or_else(invalid)?;
            if filename.ends_with(['.', ' ']) || filename.contains(':') {
                return Err(invalid());
            }
            let file = OpenOptions::new()
                .read(true)
                .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
                .share_mode(FILE_SHARE_READ)
                .open(source)?;
            let metadata = file.metadata()?;
            if !metadata.is_file() || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0
            {
                return Err(invalid());
            }
            pinned.0.push(file);
        }
        Ok(pinned)
    }
}
