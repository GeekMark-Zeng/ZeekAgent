use serde_json::Value;
use std::{io, path::PathBuf, time::Duration};
use zeekagent_sandbox::{PreparedCommand, PreparedMutation, PreparedRead, PreparedSearch};

use super::*;

/// All paths, policy layers and root identities are supplied by the owner
/// of the run, never by a provider or by an untrusted project.
pub struct Worktree {
    pub workspace_id: String,
    pub root: PathBuf,
    pub identity: WorkspaceIdentity,
    pub denied: Vec<PathBuf>,
    pub scope: FileScope,
}

impl Worktree {
    pub fn files(&self) -> Result<Files> {
        Files::open(
            &self.workspace_id,
            &self.root,
            &self.denied,
            self.scope.clone(),
        )?
        .require_identity(self.identity)
    }

    /// A snapshot uses exactly the configured bounds. The project cannot grant
    /// itself additional reads or place the service configuration in a model view.
    pub fn capture(
        &self,
        settings: &Value,
        inputs: Option<Vec<PathTarget>>,
        browser: bool,
    ) -> Result<PreparedSnapshot> {
        let mut settings = capture_settings(settings)?;
        settings.inputs = inputs;
        let files = self.files()?;
        if browser {
            files.prepare_browser_snapshot(settings)
        } else {
            files.prepare_snapshot(settings)
        }
    }
}

pub fn capture_settings(config: &Value) -> Result<CaptureSettings> {
    let invalid = || Error::Invalid("Invalid working-copy limits.");
    let number = |key: &str| config[key].as_u64().filter(|n| *n > 0).ok_or_else(invalid);
    let patterns = |key: &str| {
        serde_json::from_value::<Vec<String>>(config[key].clone()).map_err(|_| invalid())
    };
    let mut exclude = patterns("exclude")?;
    exclude.extend([".zeek/".into(), ".git/".into()]);
    Ok(CaptureSettings {
        max_file_bytes: usize::try_from(number("max_file_bytes")?).map_err(|_| invalid())?,
        max_files: usize::try_from(number("max_files")?).map_err(|_| invalid())?,
        max_total_bytes: number("max_total_bytes")?,
        timeout: Duration::from_secs(number("prepare_timeout_seconds")?),
        attempts: u32::try_from(number("capture_attempts")?).map_err(|_| invalid())?,
        include: patterns("include")?,
        exclude,
        inputs: None,
    })
}

#[derive(Clone)]
pub struct Executor {
    backend: Option<Sandbox>,
}

pub enum Request {
    Read {
        path: String,
        read: FileRead,
    },
    Mutate {
        path: String,
        change: Mutation,
    },
    Search {
        path: String,
        query: SearchQuery,
        limit: usize,
    },
    Validate {
        inputs: FrozenInputs,
        command: CommandRequest,
    },
    Workspace(CommandRequest),
}
enum Kind {
    Read(PreparedRead),
    Mutate(PreparedMutation),
    Search(PreparedSearch),
    Command(PreparedCommand),
}
pub struct Prepared(Box<Kind>);

pub trait Journal: Sync {
    fn authority(&self) -> io::Result<Authority>;
    fn changing(
        &self,
        change: &Change,
        before: Option<&[u8]>,
        after: Option<&[u8]>,
    ) -> io::Result<()>;
    fn launching(&self, record: &LaunchRecord) -> io::Result<()>;
}

pub enum Outcome {
    Read(FileResult),
    Changed(Change),
    Search(SearchResult),
    Process(Execution),
}

impl Executor {
    pub fn new(backend: Option<Sandbox>) -> Self {
        Self { backend }
    }
    pub fn can_execute(&self) -> bool {
        self.backend.is_some()
    }

    pub fn prepare_external(
        subject: &str,
        target: &ExternalTarget,
        request: Request,
    ) -> Result<Prepared> {
        let path = match &request {
            Request::Read { path, .. }
            | Request::Mutate { path, .. }
            | Request::Search { path, .. } => path,
            Request::Validate { .. } | Request::Workspace(_) => return Err(Error::FileScope),
        };
        if ExternalTarget::local_path(path)? != target.path() {
            return Err(Error::FileScope);
        }
        let kind = match request {
            Request::Read { read, .. } => Kind::Read(target.prepare_read(subject, read)?),
            Request::Mutate { change, .. } => {
                Kind::Mutate(target.prepare_mutation(subject, change)?)
            }
            Request::Search { query, limit, .. } => {
                Kind::Search(target.prepare_search(subject, query, limit)?)
            }
            Request::Validate { .. } | Request::Workspace(_) => return Err(Error::FileScope),
        };
        Ok(Prepared(Box::new(kind)))
    }

    /// A command can address the whole working copy. Scoped roles use
    /// a separately verified snapshot and cannot request this entry point.
    pub fn prepare_shell(
        &self,
        tree: &Worktree,
        request: CommandRequest,
        script: bool,
        host: bool,
    ) -> Result<Prepared> {
        if tree.scope != FileScope::default() || request.access != Access::WorkspaceWrite {
            return Err(Error::FileScope);
        }
        let command = self
            .backend
            .as_ref()
            .ok_or(Error::Unsupported)?
            .workspace(&tree.workspace_id, &tree.root, &tree.denied)?
            .require_identity(tree.identity)?
            .prepare_shell(request, script, host)?;
        Ok(Prepared(Box::new(Kind::Command(command))))
    }

    pub fn prepare(&self, tree: &Worktree, request: Request) -> Result<Prepared> {
        let backend = || self.backend.as_ref().ok_or(Error::Unsupported);
        let inner = match request {
            Request::Read { path, read } => Kind::Read(tree.files()?.prepare_read(&path, read)?),
            Request::Mutate { path, change } => {
                Kind::Mutate(tree.files()?.prepare_mutation(&path, change)?)
            }
            Request::Search { path, query, limit } => {
                Kind::Search(tree.files()?.prepare_search(&path, query, limit)?)
            }
            Request::Validate { inputs, command } => {
                if inputs.workspace_id() != tree.workspace_id
                    || inputs.workspace_identity() != tree.identity
                    || command.access != Access::ReadOnly
                    || inputs
                        .manifest()
                        .files
                        .iter()
                        .any(|entry| !tree.scope.readable(&entry.path))
                    || inputs
                        .manifest()
                        .directories
                        .iter()
                        .any(|dir| !tree.scope.visible_directory(dir))
                {
                    return Err(Error::FileScope);
                }
                tree.files()?;
                Kind::Command(inputs.prepare_validation(backend()?, command)?)
            }
            Request::Workspace(command) => return self.prepare_shell(tree, command, false, false),
        };
        Ok(Prepared(Box::new(inner)))
    }
}

impl Prepared {
    pub fn host_paths(&self) -> Result<(&std::path::Path, &std::path::Path)> {
        match &*self.0 {
            Kind::Command(plan) => plan.host_paths(),
            _ => Err(Error::FileScope),
        }
    }

    pub fn action(&self) -> &ProposedAction {
        match &*self.0 {
            Kind::Read(plan) => plan.action(),
            Kind::Mutate(plan) => plan.action(),
            Kind::Search(plan) => plan.action(),
            Kind::Command(plan) => plan.action(),
        }
    }

    /// The transaction registering intent must have committed before this call.
    /// Each implementation reopens the identified target and consumes live authority.
    pub fn execute(
        self,
        grant: AuthorizedAction,
        stop: &StopToken,
        journal: &impl Journal,
    ) -> Result<Outcome> {
        if stop.is_cancelled() {
            return Err(Error::Cancelled);
        }
        let live = || {
            if stop.is_cancelled() {
                return Err(io::ErrorKind::Interrupted.into());
            }
            journal.authority()
        };
        match *self.0 {
            Kind::Read(plan) => plan.read(grant, live).map(Outcome::Read),
            Kind::Mutate(plan) => plan
                .apply(grant, live, |c, b, a| journal.changing(c, b, a))
                .map(Outcome::Changed),
            Kind::Search(plan) => plan.search(grant, stop, live).map(Outcome::Search),
            Kind::Command(plan) => plan
                .run(grant, stop, |r| journal.launching(r), live)
                .map(Outcome::Process),
        }
    }
}
