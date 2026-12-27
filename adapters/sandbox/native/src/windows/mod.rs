mod atomic;
pub use atomic::{RetiredCandidate, remove_cutover_guard, remove_runtime_reservation};
mod files;
pub mod git;
mod guard;
mod host;
mod job;
mod launch;
mod mount;
mod observe;
mod package;
mod pwsh;
mod webkit;
pub use package::capture_git_package;
mod application;
mod paths;
mod policy;
mod stdio;
pub use application::{AuthorizedService, BrowserService};
pub use stdio::{PreparedStdio, StdioSession};

use std::collections::BTreeMap;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde::Serialize;
use sha2::{Digest, Sha256};
use zeekagent_security::{Authority, AuthorizedAction, Denial, Effect, ProposedAction, Targets};

use crate::{
    Access, CommandRequest, Error, Execution, ExecutionReceipt, LaunchRecord, Result, StopToken,
    Toolchain,
};
mod registration;
pub use paths::WorkspaceIdentity;
use paths::{Pins, Target};
pub use registration::DirectoryPin;

pub use files::{
    CaptureSettings, Change, CommandOutput, ContainerOutput, ContainerSeal, ContentHit,
    DirectoryEntry, ExternalTarget, FileRead, FileResult, Files, FrozenInputs, ManifestEntry,
    Mutation, PreparedMutation, PreparedPreview, PreparedRead, PreparedRemoval, PreparedSearch,
    PreparedSnapshot, PreviewResult, PublishedFile, ScopedCommand, SearchQuery, SearchResult,
    SnapshotManifest,
};

#[derive(Serialize)]
struct Image {
    binary: Target,
    sha256: [u8; 32],
    installation: Option<Target>,
    #[serde(skip_serializing_if = "Option::is_none")]
    bundled_bootstrap: Option<[u8; 32]>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    tools: Vec<host::ScriptTool>,
}

struct Backend {
    broker: Target,
    windows: Target,
    programs: BTreeMap<String, Image>,
    project: Option<application::Runner>,
    node: mount::Cache,
    worker: mount::Cache,
    webkit: mount::Cache,
    pwsh: pwsh::Registry,
    _pins: Pins,
}

/// A trusted, verified process container. Keep this object shared over the service lifetime.
#[derive(Clone)]
pub struct Sandbox(Arc<Backend>);

impl Sandbox {
    /// Reusing an observation requires the same verified executable images,
    /// startup policy and Windows installation. Only the digest leaves this adapter.
    pub fn fingerprint(&self) -> Result<String> {
        let encoded = serde_json::to_vec(&(
            "workspace-command-v2",
            policy::MXC_SHA256,
            policy::NODE_STARTUP,
            &self.0.windows,
            &self.0.programs,
            &self.0.project,
            std::env::consts::ARCH,
        ))
        .map_err(io::Error::other)?;
        Ok(format!("sha256:{}", hex::encode(Sha256::digest(encoded))))
    }

    pub fn programs(&self) -> impl Iterator<Item = &str> {
        self.0.programs.keys().map(String::as_str)
    }

    /// Resolve only bundled host resources and independently registered toolchain bindings.
    /// The model never chooses a broker or grants an installation directory.
    pub fn probe(binary: &Path, tools: impl IntoIterator<Item = Toolchain>) -> Result<Self> {
        Self::open(binary, tools, None)
    }

    /// Register only the installed, pinned image when no system Node was selected.
    /// Never expose its companion scripts, package cache or service directory.
    pub fn probe_bundled(
        binary: &Path,
        tools: impl IntoIterator<Item = Toolchain>,
        expected_node: [u8; 32],
    ) -> Result<Self> {
        Self::open(binary, tools, Some(expected_node))
    }

    fn open(
        binary: &Path,
        tools: impl IntoIterator<Item = Toolchain>,
        expected_node: Option<[u8; 32]>,
    ) -> Result<Self> {
        let mut pins = Pins::default();
        let (broker, digest) = pins.executable(binary)?;
        if hex::encode(digest) != policy::MXC_SHA256 {
            return Err(Error::Unsupported);
        }
        let windows = policy::windows_directory(&mut pins)?;
        let mut programs = BTreeMap::new();
        for tool in tools {
            if tool.name.is_empty() || programs.contains_key(&tool.name) {
                return Err(Error::Invalid("Duplicate or missing toolchain identity."));
            }
            let (binary, sha256) = pins.executable(&tool.executable)?;
            let installation = tool.installation.map(|p| pins.directory(&p)).transpose()?;
            if installation
                .as_ref()
                .is_some_and(|p| !binary.path.starts_with(&p.path))
            {
                return Err(Error::Invalid(
                    "Executable outside the trusted toolchain directory.",
                ));
            }
            programs.insert(
                tool.name,
                Image {
                    binary,
                    sha256,
                    installation,
                    bundled_bootstrap: None,
                    tools: vec![],
                },
            );
        }
        if let Some(pin) = expected_node
            && !programs.contains_key("node")
        {
            let root = broker.path.parent().ok_or(Error::Unsupported)?;
            let node = root.join("browser_sdk/node.exe");
            if let Ok((binary, sha256)) = pins.verified_executable(&node, Some(pin)) {
                programs.insert(
                    "node".into(),
                    Image {
                        binary,
                        sha256,
                        installation: None,
                        bundled_bootstrap: Some(
                            Sha256::digest(policy::BUNDLED_NODE_STARTUP).into(),
                        ),
                        tools: vec![],
                    },
                );
            } else if programs.is_empty() {
                return Err(Error::Unsupported);
            }
        }
        // This optional image is never a runnable tool or a shell selection.
        let project = programs
            .get("python")
            .and_then(|host| application::Runner::open(&mut pins, &broker, host).ok());
        let backend = Backend {
            broker,
            windows,
            programs,
            project,
            node: mount::Cache::default(),
            worker: mount::Cache::default(),
            webkit: mount::Cache::default(),
            pwsh: pwsh::Registry::default(),
            _pins: pins,
        };
        policy::probe(&backend)?;
        Ok(Self(Arc::new(backend)))
    }

    pub fn workspace(&self, id: &str, root: &Path, denied: &[PathBuf]) -> Result<Workspace> {
        if id.trim().is_empty() {
            return Err(Error::Invalid("A workspace identity is required."));
        }
        let mut pins = Pins::default();
        let root = pins.directory(root)?;
        let denied = denied
            .iter()
            .map(|p| pins.directory(p))
            .collect::<Result<Vec<_>>>()?;
        if denied.iter().any(|p| root.path.starts_with(&p.path))
            || overlaps(&root.path, &self.0.windows.path)
            || self.0.broker.path.starts_with(&root.path)
            || self.0.programs.values().any(|image| {
                image.installation.is_none()
                    && image
                        .binary
                        .path
                        .parent()
                        .is_some_and(|dir| overlaps(dir, &root.path))
            })
        {
            return Err(Error::Invalid(
                "The workspace overlaps a protected location.",
            ));
        }
        Ok(Workspace {
            backend: self.0.clone(),
            id: id.to_owned(),
            root,
            denied,
        })
    }
}

fn overlaps(first: &Path, second: &Path) -> bool {
    first.starts_with(second) || second.starts_with(first)
}

#[derive(Clone)]
pub struct Workspace {
    backend: Arc<Backend>,
    id: String,
    root: Target,
    denied: Vec<Target>,
}

#[derive(Eq, PartialEq, Serialize)]
struct Scope {
    workspace: Target,
    cwd: Target,
    denied: Vec<Target>,
}

enum ImageSource {
    Registry,
    Shell(Box<host::Script>),
    Project,
    WebKit,
}

impl Workspace {
    /// Check the originally admitted identity before binding the workspace to an existing run.
    pub fn require_identity(self, expected: WorkspaceIdentity) -> Result<Self> {
        if self.root.identity.directory_id() != expected {
            return Err(Error::FileConflict);
        }
        Ok(self)
    }

    fn image<'a>(&'a self, request: &CommandRequest, source: &'a ImageSource) -> Result<&'a Image> {
        match source {
            ImageSource::Shell(script) => Ok(&script.image),
            ImageSource::WebKit => self.webkit_worker(),
            ImageSource::Project => self.project_worker(),
            ImageSource::Registry => self.installed(&request.program),
        }
    }

    fn capture_command(
        &self,
        request: &CommandRequest,
        image: &Image,
        host: bool,
        pins: &mut Pins,
    ) -> Result<Scope> {
        let workspace = pins.directory(&self.root.path)?;
        let cwd = if host && request.cwd.is_absolute() {
            pins.directory(&paths::absolute(&request.cwd)?)?
        } else {
            pins.directory(&paths::inside(&workspace.path, &request.cwd)?)?
        };
        let denied = self
            .denied
            .iter()
            .map(|p| pins.directory(&p.path))
            .collect::<Result<Vec<_>>>()?;
        if workspace != self.root
            || denied != self.denied
            || (!host && !cwd.path.starts_with(&workspace.path))
        {
            return Err(Error::Denied(Denial::Changed));
        }
        if denied.iter().any(|p| {
            cwd.path.starts_with(&p.path)
                || image.binary.path.starts_with(&p.path)
                || image
                    .tools
                    .iter()
                    .any(|tool| overlaps(&tool.readable, &p.path))
                || image
                    .installation
                    .as_ref()
                    .is_some_and(|t| overlaps(&t.path, &p.path))
                || overlaps(&self.backend.windows.path, &p.path)
        }) || image
            .tools
            .iter()
            .any(|tool| overlaps(&tool.readable, &workspace.path))
            || image
                .installation
                .as_ref()
                .is_some_and(|t| overlaps(&t.path, &workspace.path))
        {
            return Err(Error::Invalid(
                "The execution boundary overlaps a protected source.",
            ));
        }
        Ok(Scope {
            workspace,
            cwd,
            denied,
        })
    }

    /// The caller supplies the real worktree or its authorized snapshot. Discovery and
    /// input closure must take place before registering this directory with the adapter.
    pub fn prepare(&self, request: CommandRequest) -> Result<PreparedCommand> {
        self.prepare_command(request, ImageSource::Registry, false)
    }

    /// Host and script launches are reserved for a reviewed, unrestricted
    /// workspace command. They cannot be used to execute a validation.
    pub fn prepare_shell(
        &self,
        request: CommandRequest,
        script: bool,
        host: bool,
    ) -> Result<PreparedCommand> {
        if request.access != Access::WorkspaceWrite
            || (host && script && !matches!(request.program.as_str(), "powershell" | "cmd"))
        {
            return Err(Error::FileScope);
        }
        let image = if script {
            ImageSource::Shell(Box::new(host::Script::open(self, &request.program)?))
        } else {
            ImageSource::Registry
        };
        self.prepare_command(request, image, host)
    }

    fn prepare_command(
        &self,
        request: CommandRequest,
        source: ImageSource,
        host: bool,
    ) -> Result<PreparedCommand> {
        if !(1..=u32::MAX as u128 - 5000).contains(&request.timeout.as_millis())
            || request.output_limit == 0
        {
            return Err(Error::Invalid("Invalid command timeout or output limit."));
        }
        let image = self.image(&request, &source)?;
        let scope = self.capture_command(&request, image, host, &mut Pins::default())?;
        let line = match &source {
            ImageSource::Shell(script) => script.line(&request)?,
            _ => policy::command(&image.binary.path, &request.arguments)?,
        };
        let fixed = serde_json::to_vec(&(
            if host {
                "approved-host-v1"
            } else if matches!(source, ImageSource::Project) {
                "browser-project-v1"
            } else if matches!(source, ImageSource::WebKit) {
                "browser-webkit-v1"
            } else if matches!(source, ImageSource::Shell(_)) {
                "workspace-script-v1"
            } else {
                "workspace-command-v2"
            },
            policy::MXC_SHA256,
            policy::NODE_STARTUP,
            &self.backend.windows,
            &self.id,
            &scope,
            &request.program,
            image,
            &request.arguments,
            request.access,
            request.timeout,
            request.output_limit,
        ))
        .map_err(io::Error::other)?;
        let read_only = request.access == Access::ReadOnly;
        let proposed = ProposedAction {
            workspace_id: self.id.clone(),
            tool: if read_only {
                "run_validation"
            } else {
                "run_shell"
            }
            .into(),
            effect: if host {
                Effect::Shell { read_only: false }
            } else {
                Effect::WorkspaceCommand { read_only }
            },
            targets: if host {
                Targets::IncludesExternal
            } else {
                Targets::AllInside
            },
            high_risk: host,
            fingerprint: Sha256::digest(fixed).into(),
        };
        Ok(PreparedCommand {
            snapshot: None,
            source,
            workspace: self.clone(),
            scope,
            line,
            request,
            proposed,
        })
    }
}

/// A prepared command is immutable and grants no permission by itself.
pub struct PreparedCommand {
    snapshot: Option<FrozenInputs>,
    source: ImageSource,
    workspace: Workspace,
    scope: Scope,
    line: String,
    request: CommandRequest,
    proposed: ProposedAction,
}

impl PreparedCommand {
    pub fn action(&self) -> &ProposedAction {
        &self.proposed
    }

    /// Approval text comes from the same pinned image and directory as launch.
    pub fn host_paths(&self) -> Result<(&Path, &Path)> {
        if !matches!(self.proposed.effect, Effect::Shell { .. }) {
            return Err(Error::FileScope);
        }
        let image = self.workspace.image(&self.request, &self.source)?;
        Ok((&image.binary.path, &self.scope.cwd.path))
    }

    /// Execute on a blocking worker. The owner must durably reserve the operation first.
    /// `register` persists the suspended broker's identity. Failure prevents user execution.
    /// `live` must consult the authoritative lease again after registration.
    pub fn run(
        self,
        grant: AuthorizedAction,
        stop: &StopToken,
        register: impl FnOnce(&LaunchRecord) -> io::Result<()>,
        live: impl FnOnce() -> io::Result<Authority>,
    ) -> Result<Execution> {
        if stop.is_cancelled() {
            return Err(Error::Cancelled);
        }
        grant.check_proposal(&self.proposed)?;
        if let Some(snapshot) = &self.snapshot {
            snapshot.check_owner(grant.binding(), &self.proposed.tool)?;
        }
        let mut pins = Pins::default();
        let image = self.workspace.image(&self.request, &self.source)?;
        let host = matches!(self.proposed.effect, Effect::Shell { .. });
        if self
            .workspace
            .capture_command(&self.request, image, host, &mut pins)?
            != self.scope
        {
            return Err(Error::Denied(Denial::Changed));
        }
        let backend = &self.workspace.backend;
        let _scratch;
        let _policy;
        let mut node_option = None;
        let process = if host {
            let (process, scratch) = host::launch(backend, image, &self.scope, &self.line)?;
            _scratch = scratch;
            process
        } else {
            _policy =
                policy::PolicyFile::create(backend, image, &self.scope, &self.request, &self.line)?;
            node_option = _policy.node_option.clone();
            policy::launch(backend, &_policy.filename)?
        };
        let binding = grant.binding();
        let launch = LaunchRecord {
            workspace_id: binding.workspace_id.clone(),
            session_id: binding.session_id.clone(),
            run_id: binding.run_id.clone(),
            operation_id: binding.operation_id.clone(),
            database_generation: binding.database_generation,
            run_generation: binding.run_generation,
            permission_revision: binding.permission_revision,
            action_fingerprint: self.proposed.fingerprint,
            input_digest: self.snapshot.as_ref().map(|s| s.digest().to_owned()),
            process: process.identity.clone(),
        };
        register(&launch)?;
        if let Some(snapshot) = &self.snapshot {
            snapshot.verify(stop)?;
        }
        grant.consume(&live()?, &self.proposed)?;
        if stop.is_cancelled() {
            return Err(Error::Cancelled);
        }
        let validation = self
            .snapshot
            .as_ref()
            .filter(|_| self.request.access == Access::ReadOnly)
            .and_then(|_| {
                launch::Monitor::attach(
                    &process,
                    &self.scope.workspace.path,
                    &self.scope.cwd.path,
                    &image.binary.path,
                    &self.request.arguments,
                    node_option,
                )
            });
        let result = observe::resume(
            process,
            self.request.timeout,
            self.request.output_limit,
            stop,
            validation,
        )?;
        if let Some(snapshot) = &self.snapshot
            && self.request.access == Access::ReadOnly
        {
            snapshot
                .verify(&StopToken::default())
                .map_err(|_| Error::Unknown(launch.process.clone()))?;
        }
        Ok(Execution {
            receipt: ExecutionReceipt {
                launch,
                termination: result.termination,
                exit_code: result.exit_code,
                owned_processes: result.owned_processes,
            },
            stdout: result.stdout,
            stderr: result.stderr,
            launches: result.launches,
            node_launches: result.node_launches,
        })
    }
}
