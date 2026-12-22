//! A user project's WSGI process is a subordinate of one browser execution.
//! There is no user-selectable interpreter, startup switch or separate grant.
use super::{
    Access, CommandRequest, Effect, Error, FrozenInputs, LaunchRecord, PreparedStdio, Result,
    Sandbox, StdioSession,
};
use sha2::{Digest, Sha256};
use std::{io, sync::Mutex, time::Duration};
use zeekagent_security::{Authority, AuthorizedAction, Binding, ProposedAction, Targets};

const RUNNER: &str = include_str!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../../resources/project-runners/wsgi_adapter.py"
));

pub struct BrowserService(PreparedStdio);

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
        let mut command = self.browser_workspace(sandbox)?.prepare(CommandRequest {
            program: "python".into(),
            arguments: vec![
                "-I".into(),
                "-S".into(),
                "-B".into(),
                "-u".into(),
                "-c".into(),
                RUNNER.into(),
                entry.into(),
                mount.into(),
            ],
            cwd: ".".into(),
            access: Access::ReadOnly,
            timeout,
            output_limit: 2 * 1024 * 1024,
        })?;
        command.proposed.tool = parent.tool.clone();
        command.proposed.fingerprint = Sha256::digest(
            serde_json::to_vec(&(
                "browser-wsgi/1",
                parent.fingerprint,
                command.proposed.fingerprint,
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
