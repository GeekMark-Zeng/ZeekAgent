//! MXC is the policy enforcement boundary. Never substitute an unconfined host command.

use std::ffi::OsString;
use std::fs::OpenOptions;
use std::io::{self, Write};
use std::os::windows::ffi::OsStringExt;
use std::os::windows::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::time::Duration;

use serde_json::{Value, json};
use windows_sys::Win32::Storage::FileSystem::{FILE_FLAG_OPEN_REPARSE_POINT, FILE_SHARE_READ};
use windows_sys::Win32::System::SystemInformation::GetSystemWindowsDirectoryW;

use super::job::Process;
use super::observe;
use super::paths::{Pins, Target};
use super::{Backend, Image, Scope};
use crate::{Access, CommandRequest, Error, Result, StopToken, Termination};

pub(super) const MXC_SHA256: &str =
    "8a6d1db4dd1846981127d9014741be18b094d07be967765dff6754bda1d40259";
const UI_CONTROLS: &[&str] = &[
    "canBlockClipboardRead",
    "canBlockClipboardWrite",
    "canBlockInputInjection",
    "canBlockInputMethodChanges",
    "canBlockExternalUiObjects",
    "canBlockGlobalUiNamespace",
    "canBlockDesktopSwitching",
    "canBlockLogoffOrShutdown",
    "canBlockSystemParameterChanges",
    "canBlockDisplaySettingsChanges",
];

pub(super) fn windows_directory(pins: &mut Pins) -> Result<Target> {
    let mut text = vec![0; 32768];
    // SAFETY: the OS receives the capacity of a valid, writable UTF-16 buffer.
    let len = unsafe { GetSystemWindowsDirectoryW(text.as_mut_ptr(), text.len() as u32) } as usize;
    if len == 0 || len >= text.len() {
        return Err(Error::Unsupported);
    }
    pins.directory(Path::new(&OsString::from_wide(&text[..len])))
}

fn unicode(path: &Path) -> Result<&str> {
    path.to_str()
        .ok_or(Error::Invalid("Invalid Unicode in a native path."))
}

/// Quote argv using the Windows C runtime rules, including empty strings and trailing backslashes.
fn argument(text: &str) -> Result<String> {
    if text.contains('\0') {
        return Err(Error::Invalid("NUL in a command argument."));
    }
    if !text.is_empty() && !text.contains([' ', '\t', '"']) {
        return Ok(text.to_owned());
    }
    let mut result = String::from("\"");
    let mut slashes = 0;
    for ch in text.chars() {
        if ch == '\\' {
            slashes += 1;
            continue;
        }
        let count = if ch == '"' { slashes * 2 + 1 } else { slashes };
        result.extend(std::iter::repeat_n('\\', count));
        result.push(ch);
        slashes = 0;
    }
    result.extend(std::iter::repeat_n('\\', slashes * 2));
    result.push('"');
    Ok(result)
}

pub(super) fn command(program: &Path, args: &[String]) -> Result<String> {
    let mut line = argument(unicode(program)?)?;
    for value in args {
        if line.len().saturating_add(value.len()) > 32767 * 4 {
            return Err(Error::Invalid(
                "Command line exceeds the Windows size limit.",
            ));
        }
        line.push(' ');
        line.push_str(&argument(value)?);
    }
    if line.encode_utf16().count() >= 32767 {
        return Err(Error::Invalid(
            "Command line exceeds the Windows size limit.",
        ));
    }
    Ok(line)
}

pub(super) fn launch(backend: &Backend, arg: &str) -> Result<Process> {
    launch_piped(backend, arg, false)
}

pub(super) fn launch_piped(backend: &Backend, arg: &str, interactive: bool) -> Result<Process> {
    let binary = &backend.broker.path;
    let windows = unicode(&backend.windows.path)?;
    let env =
        format!("PATH={windows}\\System32;{windows}\0SYSTEMROOT={windows}\0WINDIR={windows}\0\0");
    let command = command(binary, &[arg.to_owned()])?;
    let cwd = binary.parent().ok_or(Error::Unsupported)?;
    Ok(Process::suspended(
        binary,
        &command,
        cwd,
        &env.encode_utf16().collect::<Vec<_>>(),
        interactive,
    )?)
}

pub(super) fn probe(backend: &Backend) -> Result<()> {
    let probe = launch(backend, "--probe")?;
    let output = observe::resume(
        probe,
        Duration::from_secs(5),
        32768,
        &StopToken::default(),
        None,
    )?;
    let value: Value = serde_json::from_slice(&output.stdout).map_err(|_| Error::Unsupported)?;
    let facts = &value["probes"];
    if output.exit_code != 0
        || output.termination != Termination::Completed
        || value["tier"] != "base-container"
        || value["needsDaclAugmentation"] != false
        || facts["baseContainerApiPresent"] != true
        || facts["baseContainerSupportsDenyPaths"] != true
        || !UI_CONTROLS
            .iter()
            .all(|key| facts["uiCapabilities"][*key] == true)
    {
        return Err(Error::Unsupported);
    }
    Ok(())
}

pub(super) fn environment(
    windows: &Path,
    program: &Image,
    scratch: &Path,
    read_only: bool,
    node_startup: Option<(&Path, &Path)>,
) -> Result<Vec<String>> {
    let win = unicode(windows)?;
    let temp = unicode(scratch)?;
    let mut path = format!("{win}\\System32;{win}");
    if let Some(location) = &program.installation {
        let parent = unicode(program.binary.path.parent().ok_or(Error::Unsupported)?)?;
        if parent.contains(';') || !program.binary.path.starts_with(&location.path) {
            return Err(Error::Invalid("Invalid registered toolchain path."));
        }
        path = format!("{parent};{path}");
    }
    let mut previous = None;
    for tool in program.tools.iter().rev() {
        // A mounted SDK can require many pinned files in one installation.
        if previous == Some(&tool.directory) {
            continue;
        }
        previous = Some(&tool.directory);
        let parent = unicode(&tool.directory)?;
        if parent.contains(';') {
            return Err(Error::Invalid("Invalid registered toolchain path."));
        }
        path = format!("{parent};{path}");
    }
    let mut entries = vec![
        format!("PATH={path}"),
        "PATHEXT=.COM;.EXE;.BAT;.CMD".into(),
        format!("SYSTEMROOT={win}"),
        format!("WINDIR={win}"),
        format!("COMSPEC={win}\\System32\\cmd.exe"),
        "GIT_TERMINAL_PROMPT=0".into(),
        "PYTHONIOENCODING=utf-8".into(),
        "PYTHONUNBUFFERED=1".into(),
        "PYTHONDONTWRITEBYTECODE=1".into(),
        "PYTHONUTF8=1".into(),
        format!("npm_config_cache={temp}\\npm-cache"),
    ];
    for key in [
        "TEMP",
        "TMP",
        "TMPDIR",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "HOME",
    ] {
        entries.push(format!("{key}={temp}"));
    }
    if read_only {
        entries.push(format!("ZEEK_VALIDATION_SCRATCH={temp}"));
    }
    if program
        .binary
        .path
        .file_name()
        .is_some_and(|name| name.eq_ignore_ascii_case("pwsh.exe"))
    {
        entries.push("POWERSHELL_TELEMETRY_OPTOUT=1".into());
        entries.push("POWERSHELL_UPDATECHECK=Off".into());
        entries.push("DOTNET_MULTILEVEL_LOOKUP=0".into());
    }
    if let Some((file, root)) = node_startup {
        let flags = if read_only {
            "--preserve-symlinks --preserve-symlinks-main "
        } else {
            ""
        };
        if program.bundled_bootstrap.is_some() {
            let url = url::Url::from_file_path(file).map_err(|_| Error::FileScope)?;
            entries.push(format!(
                "NODE_OPTIONS={flags}--experimental-vfs --import={url}"
            ));
            entries.push(format!("ZEEK_NODE_WORKSPACE={}", unicode(root)?));
        } else {
            let file = unicode(file)?.replace('\\', "/");
            entries.push(format!("NODE_OPTIONS={flags}--require=\"{file}\""));
        }
        entries.push(format!("ZEEK_COMMAND_SCRATCH={temp}"));
    } else if read_only {
        entries.push("NODE_OPTIONS=--preserve-symlinks --preserve-symlinks-main".into());
    }
    entries.sort_unstable();
    Ok(entries)
}

// PSEC may rewrite TEMP/TMP to a nonexistent per-container package path. Never create a
// directory based on that untrusted path. Bind Node's TEMP to its already authorized scratch.
pub(super) const NODE_STARTUP: &[u8] =
    b"process.env.TEMP = process.env.TMP = process.env.TMPDIR = process.env.ZEEK_COMMAND_SCRATCH;\n";

// This path is available only to the Node image verified against the build pin.
pub(super) const BUNDLED_NODE_STARTUP: &[u8] = include_bytes!("bundled-node.mjs");

fn immutable_file(path: &Path, bytes: &[u8]) -> Result<std::fs::File> {
    let mut file = OpenOptions::new()
        .create_new(true)
        .write(true)
        .share_mode(0)
        .open(path)?;
    file.write_all(bytes)?;
    drop(file);
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .share_mode(FILE_SHARE_READ)
        .open(path)?;
    super::paths::identity(&file, false)?;
    if file.metadata()?.len() != bytes.len() as u64 || std::fs::read(path)? != bytes {
        return Err(Error::Invalid(
            "Private process inputs changed before execution.",
        ));
    }
    Ok(file)
}

/// Pin the policy without write or delete sharing. Keep the enclosing directory and scratch
/// outside the workspace, and grant only scratch to the contained process.
pub(super) struct PolicyFile {
    pub node_option: Option<String>,
    _file: std::fs::File,
    _node_startup: Option<std::fs::File>,
    _pins: Pins,
    _owned: tempfile::TempDir,
    pub filename: String,
}

impl PolicyFile {
    pub fn create(
        backend: &Backend,
        image: &Image,
        scope: &Scope,
        request: &CommandRequest,
        line: &str,
    ) -> Result<Self> {
        let mut pins = Pins::default();
        let temp = pins.directory(&std::env::temp_dir())?;
        let root = &scope.workspace.path;
        if std::iter::once(root)
            .chain(scope.denied.iter().map(|t| &t.path))
            .any(|source| temp.path.starts_with(source))
        {
            return Err(Error::Invalid(
                "Process scratch would overlap an input or protected source.",
            ));
        }
        let owned = tempfile::Builder::new()
            .prefix("zeek-native-")
            .tempdir_in(&temp.path)?;
        let owner = pins.directory(owned.path())?;
        let scratch = owner.path.join("scratch");
        std::fs::create_dir(&scratch)?;
        let scratch = pins.directory(&scratch)?.path;
        let read_only = request.access == Access::ReadOnly;
        let mut writable = vec![&scratch];
        let mut readable = vec![&backend.windows.path];
        readable.extend(image.tools.iter().map(|tool| &tool.readable));
        if read_only {
            readable.push(root);
        } else {
            writable.push(root);
        }
        if !image.binary.path.starts_with(root) {
            readable.push(&image.binary.path);
        }
        if let Some(location) = &image.installation {
            readable.push(&location.path);
        }
        let (filename, module) = if image.bundled_bootstrap.is_some() {
            ("scratch-path.mjs", BUNDLED_NODE_STARTUP)
        } else {
            ("scratch-path.cjs", NODE_STARTUP)
        };
        let startup = owner.path.join(filename);
        let node_startup = if image
            .binary
            .path
            .file_name()
            .is_some_and(|name| name.eq_ignore_ascii_case("node.exe"))
        {
            let handle = immutable_file(&startup, module)?;
            readable.push(&startup);
            Some(handle)
        } else {
            None
        };
        let mut denied: Vec<PathBuf> = scope.denied.iter().map(|t| t.path.clone()).collect();
        denied.push(root.join(".git"));
        denied.push(root.join(".zeek"));
        let startup_path = node_startup
            .as_ref()
            .map(|_| (startup.as_path(), root.as_path()));
        let node_option = if let Some((file, _)) = startup_path {
            Some(if image.bundled_bootstrap.is_some() {
                format!(
                    "--import={}",
                    url::Url::from_file_path(file).map_err(|_| Error::FileScope)?
                )
            } else {
                format!("--require={}", unicode(file)?.replace('\\', "/"))
            })
        } else {
            None
        };
        let config = json!({
            "version": "1.0.0",
            "containerId": format!("zeek-workspace-{}", uuid::Uuid::new_v4().simple()),
            "containment": "processcontainer",
            "process": {
                "commandLine": line,
                "cwd": &scope.cwd.path,
                "env": environment(&backend.windows.path, image, &scratch, read_only, startup_path)?,
                "inheritDefaultEnv": false,
                // The host enforces the shorter request deadline. This protects against owner loss.
                "timeout": request.timeout.as_millis() as u64 + 5000,
            },
            "filesystem": { "readwritePaths": writable, "readonlyPaths": readable, "deniedPaths": denied },
            "network": {
                "egress": {"default": "deny"},
                "ingress": {"default": "deny", "hostLoopback": "deny"},
            },
            "processContainer": {
                "capabilities": [],
                "ui": {
                    "isolation": "container", "desktopSystemControl": false,
                    "systemSettings": "none", "ime": false,
                },
            },
            "fallback": {"allowDaclMutation": false},
            "lifecycle": {"destroyOnExit": true, "preservePolicy": false},
            "ui": {"disable": false, "injection": false, "clipboard": "none"},
            "telemetry": {"enabled": false},
        });
        let path = owner.path.join("policy.json");
        let bytes = serde_json::to_vec(&config).map_err(io::Error::other)?;
        let file = immutable_file(&path, &bytes)?;
        Ok(Self {
            node_option,
            _file: file,
            _node_startup: node_startup,
            _pins: pins,
            _owned: owned,
            filename: unicode(&path)?.to_owned(),
        })
    }
}
