//! A user project's WSGI process is a subordinate of one browser execution.
//! There is no user-selectable interpreter, startup switch or separate grant.
use super::{
    Access, CommandRequest, Effect, Error, FrozenInputs, Image, ImageSource, LaunchRecord, Pins,
    PreparedStdio, Result, Sandbox, StdioSession, Target, host::ScriptTool,
};
use sha2::{Digest, Sha256};
use std::{io, path::Path, sync::Mutex, time::Duration};
use zeekagent_security::{Authority, AuthorizedAction, Binding, ProposedAction, Targets};

/// Private worker role. Both the worker and the version-specific project DLL
/// stay open without write/delete sharing for the lifetime of this backend.
#[derive(serde::Serialize)]
pub(super) struct Runner {
    pub image: Image,
    runtime: &'static str,
    library: Target,
}

impl Runner {
    pub fn open(pins: &mut Pins, broker: &Target, host: &Image) -> Result<Self> {
        let root = &host.installation.as_ref().ok_or(Error::Unsupported)?.path;
        let runtime = ["314", "313", "312", "311"]
            .into_iter()
            .find(|version| root == Path::new(&format!(r"C:\Python{version}")))
            .ok_or(Error::Unsupported)?;
        if host.binary.path != root.join("python.exe") {
            return Err(Error::Unsupported);
        }
        let parent = std::env::current_exe()?;
        let sibling = if parent
            .file_name()
            .is_some_and(|f| f == "zeekagent-server.exe")
        {
            &parent
        } else {
            &broker.path
        };
        let (binary, sha256) =
            pins.executable(&sibling.with_file_name("zeekagent-browser-worker.exe"))?;
        let (library, digest) = pins.library(&root.join(format!("python{runtime}.dll")))?;
        let image = Image {
            binary,
            sha256,
            installation: None,
            bundled_bootstrap: None,
            tools: vec![ScriptTool {
                directory: root.clone(),
                readable: root.clone(),
                digest,
            }],
        };
        Ok(Self {
            image,
            runtime,
            library,
        })
    }
}

pub struct BrowserService(pub(super) PreparedStdio);

pub struct AuthorizedService {
    command: Mutex<Option<PreparedStdio>>,
    grant: AuthorizedAction,
}

impl FrozenInputs {
    pub fn browser_service(
        &self,
        sandbox: &Sandbox,
        parent: &ProposedAction,
        entry: &str,
        mount: &str,
        timeout: Duration,
    ) -> Result<BrowserService> {
        if parent.workspace_id != self.workspace_id()
            || parent.tool != "run_browser"
            || parent.high_risk
            || parent.targets != Targets::AllInside
            || !matches!(parent.effect, Effect::WorkspaceCommand { read_only: true })
            || !entry.ends_with(".py")
            || !self.manifest().files.iter().any(|f| f.path == entry)
            || !mount.starts_with('/')
            || mount.len() > 160
            || mount[1..].split('/').any(|s| {
                s.is_empty()
                    || !s
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
            })
        {
            return Err(Error::FileScope);
        }
        let runner = sandbox.0.project.as_ref().ok_or(Error::Unsupported)?;
        let mut command = self.browser_workspace(sandbox)?.prepare_command(
            CommandRequest {
                program: "project-http".into(),
                arguments: vec![
                    "--project-http-worker".into(),
                    runner.runtime.into(),
                    entry.into(),
                    mount.into(),
                ],
                cwd: ".".into(),
                access: Access::ReadOnly,
                timeout,
                output_limit: 2 * 1024 * 1024,
            },
            ImageSource::Project,
            false,
        )?;
        command.proposed.tool = parent.tool.clone();
        command.proposed.fingerprint = Sha256::digest(
            serde_json::to_vec(&(
                "browser-wsgi/2",
                parent.fingerprint,
                command.proposed.fingerprint,
                &runner.library,
                self.digest(),
            ))
            .map_err(io::Error::other)?,
        )
        .into();
        command.snapshot = Some(self.clone());
        Ok(BrowserService(PreparedStdio(command)))
    }
}

impl BrowserService {
    pub fn action(&self) -> &ProposedAction {
        self.0.action()
    }
    pub fn bind(self, grant: AuthorizedAction) -> Result<AuthorizedService> {
        grant.check_proposal(self.action())?;
        Ok(AuthorizedService {
            command: Mutex::new(Some(self.0)),
            grant,
        })
    }
}

impl AuthorizedService {
    pub fn binding(&self) -> &Binding {
        self.grant.binding()
    }

    pub fn verify(&self, authority: &Authority, action: &ProposedAction) -> Result<()> {
        self.grant.verify(authority, action)?;
        Ok(())
    }

    /// Taking the command consumes the sole start right even when launch fails.
    /// Remaining authority only gates this page's requests and final receipt.
    pub fn open(
        &self,
        register: impl FnOnce(&LaunchRecord) -> io::Result<()>,
        live: impl FnOnce() -> io::Result<Authority>,
    ) -> Result<StdioSession> {
        let one = self
            .command
            .lock()
            .map_err(|_| Error::Cancelled)?
            .take()
            .ok_or(Error::Cancelled)?;
        one.launch(&self.grant, register, live)
    }
}
