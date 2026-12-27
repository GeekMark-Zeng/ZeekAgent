//! The caller must select an exact host proposal before admission. There is no
//! transition here from a failed container launch to a native process.
use super::{Backend, CommandRequest, Error, Image, Pins, Result, Scope, job::Process, policy};
use base64::{Engine as _, engine::general_purpose::STANDARD};
use std::{io, path::Path};

/// Shell PATH and read rights are bound to explicit install roots or
/// a single executable. Never include an ambient PATH entry.
#[derive(serde::Serialize, Clone)]
pub(super) struct ScriptTool {
    pub directory: std::path::PathBuf,
    pub readable: std::path::PathBuf,
    pub digest: [u8; 32],
}

impl ScriptTool {
    fn registered(workspace: &super::Workspace) -> Result<Vec<Self>> {
        ["node", "python"]
            .into_iter()
            .filter(|name| workspace.backend.programs.contains_key(*name))
            .map(|name| {
                let tool = workspace.installed(name)?;
                let directory = tool
                    .binary
                    .path
                    .parent()
                    .ok_or(Error::Unsupported)?
                    .to_owned();
                let readable = tool
                    .installation
                    .as_ref()
                    .unwrap_or(&tool.binary)
                    .path
                    .clone();
                Ok(Self {
                    directory,
                    readable,
                    digest: tool.sha256,
                })
            })
            .collect()
    }
}

/// A system shell is available only for a literal script, never to the
/// validation or MCP entry points. Its module and profile are not configurable.
pub(super) struct Script {
    pub image: Image,
    _pins: Pins,
}

impl Script {
    pub fn open(workspace: &super::Workspace, name: &str) -> Result<Self> {
        let backend = &workspace.backend;
        if name == "pwsh" {
            let pinned = backend.pwsh.resolve()?;
            let mut tools = ScriptTool::registered(workspace)?;
            tools.extend_from_slice(&pinned.dependencies);
            return Ok(Self {
                image: Image {
                    binary: pinned.binary.clone(),
                    sha256: pinned.digest,
                    installation: None,
                    bundled_bootstrap: None,
                    tools,
                },
                _pins: Pins::default(),
            });
        }
        let binary = match name {
            "powershell" => r"System32\WindowsPowerShell\v1.0\powershell.exe",
            "cmd" => r"System32\cmd.exe",
            _ => return Err(Error::Invalid("The selected shell is not installed.")),
        };
        let mut pins = Pins::default();
        let (binary, sha256) = pins.executable(&backend.windows.path.join(binary))?;
        Ok(Self {
            image: Image {
                binary,
                sha256,
                installation: None,
                bundled_bootstrap: None,
                tools: ScriptTool::registered(workspace)?,
            },
            _pins: pins,
        })
    }

    pub fn line(&self, request: &CommandRequest) -> Result<String> {
        let [body] = request.arguments.as_slice() else {
            return Err(Error::Invalid("A literal script is required."));
        };
        if body.trim().is_empty() || body.contains('\0') {
            return Err(Error::Invalid("Invalid script."));
        }
        let program = &self.image.binary.path;
        if request.program == "cmd" {
            // cmd /s /c consumes a raw tail. CRT escaping is not an inverse of
            // its quote parser. Only the single reviewed script may go here.
            let line = format!("{} /d /s /c \"{body}\"", policy::command(program, &[])?);
            if line.encode_utf16().count() > 8191 || body.contains(['\r', '\n']) {
                return Err(Error::Invalid(
                    "Use PowerShell for multiline or longer commands.",
                ));
            }
            return Ok(line);
        }
        let bytes: Vec<u8> = body.encode_utf16().flat_map(u16::to_le_bytes).collect();
        policy::command(
            program,
            &[
                "-NoLogo".into(),
                "-NoProfile".into(),
                "-NonInteractive".into(),
                "-OutputFormat".into(),
                "Text".into(),
                "-EncodedCommand".into(),
                STANDARD.encode(bytes),
            ],
        )
    }
}

pub(super) fn launch(
    backend: &Backend,
    image: &Image,
    scope: &Scope,
    line: &str,
) -> Result<(Process, tempfile::TempDir)> {
    let mut pins = Pins::default();
    let temp = pins.directory(&std::env::temp_dir())?;
    if temp.path.starts_with(&scope.workspace.path)
        || scope
            .denied
            .iter()
            .any(|dir| temp.path.starts_with(&dir.path))
    {
        return Err(Error::Invalid("Unsafe command scratch directory."));
    }
    let scratch = tempfile::Builder::new()
        .prefix("zeek-reviewed-")
        .tempdir_in(temp.path)?;
    let scratch_path = pins.directory(scratch.path())?.path;
    let environment = environment_block(&backend.windows.path, image, &scratch_path)?;
    let process = Process::suspended(
        &image.binary.path,
        line,
        &scope.cwd.path,
        &environment,
        false,
    )?;
    Ok((process, scratch))
}

fn environment_block(windows: &Path, image: &Image, scratch: &Path) -> Result<Vec<u16>> {
    let entries = policy::environment(windows, image, scratch, false, None)?;
    let block = entries.join("\0") + "\0\0";
    if block.encode_utf16().count() > 32767 {
        return Err(io::Error::other("Command environment is too large.").into());
    }
    Ok(block.encode_utf16().collect())
}
