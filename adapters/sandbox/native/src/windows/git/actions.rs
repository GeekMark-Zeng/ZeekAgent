//! A typed request is frozen before approval. The process adapter cannot
//! provide an executable, arbitrary command line, environment or credentials.
use super::*;
use crate::{Error, Result, StopToken};
use zeekagent_security::{Authority, AuthorizedAction, Effect, ProposedAction, Targets};

pub(super) fn failed(code: u16) -> Error {
    match code {
        DENIED => Error::FileScope,
        LIMIT => Error::FileLimit,
        409 | 412 => Error::FileConflict,
        422 => Error::Invalid("Invalid Git operation or branch."),
        499 => Error::Cancelled,
        _ => Error::Unsupported,
    }
}
fn allowed_name(value: &str, branch: bool) -> bool {
    !value.is_empty()
        && value.len() <= if branch { 255 } else { 64 }
        && !value.starts_with(['-', '.', '/'])
        && !value.ends_with(['.', '/'])
        && !value.contains("..")
        && !value.contains("//")
        && value
            .split('/')
            .all(|p| !p.ends_with(".lock") && !p.starts_with('.') && clean_component(p))
        && value.chars().all(|c| {
            c.is_ascii_alphanumeric()
                || matches!(c, '-' | '_' | '.')
                || branch && (c == '/' || (!c.is_ascii() && !c.is_whitespace() && !c.is_control()))
        })
}

pub(super) fn oid(value: &str) -> bool {
    matches!(value.len(), 40 | 64)
        && value
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

#[derive(Clone)]
pub(super) enum Action {
    Status {
        limit: usize,
    },
    Diff {
        kind: String,
        context: u64,
    },
    Log {
        limit: usize,
        skip: u64,
    },
    Commit {
        message: String,
        paths: Option<Vec<String>>,
        time: Option<u64>,
    },
    Sync {
        remote: String,
        push: bool,
        force: bool,
        expected: Option<String>,
    },
}

impl Action {
    fn parse(name: &str, request: &Value) -> Local<Self> {
        let error = 422u16;
        let values = request.as_object().ok_or(error)?;
        let check = |keys: &[&str]| {
            if values
                .iter()
                .any(|(key, v)| !keys.contains(&key.as_str()) || v.is_null())
            {
                return Err(error);
            }
            Ok(())
        };
        let integer = |name: &str, low, high, default| match values.get(name) {
            Some(v) => v.as_u64().filter(|n| *n >= low && *n <= high).ok_or(error),
            None => Ok(default),
        };
        let action = match name {
            "git_status" => {
                check(&["path", "limit"])?;
                Self::Status {
                    limit: integer("limit", 1, 1000, 200)? as usize,
                }
            }
            "git_diff" => {
                check(&["path", "comparison", "context_lines"])?;
                let kind = values
                    .get("comparison")
                    .map_or(Some("head"), Value::as_str)
                    .filter(|v| matches!(*v, "head" | "unstaged" | "staged"))
                    .ok_or(error)?;
                Self::Diff {
                    kind: kind.into(),
                    context: integer("context_lines", 0, 20, 3)?,
                }
            }
            "git_log" => {
                check(&["path", "expected_head", "limit", "skip"])?;
                Self::Log {
                    limit: integer("limit", 1, 100, 20)? as usize,
                    skip: integer("skip", 0, 10000, 0)?,
                }
            }
            "git_commit" => {
                check(&["branch", "expected_head", "message"])?;
                let message = request["message"]
                    .as_str()
                    .filter(|v| {
                        !v.trim().is_empty() && v.chars().count() <= 8192 && !v.contains('\0')
                    })
                    .ok_or(error)?;
                Self::Commit {
                    message: message.into(),
                    paths: None,
                    time: None,
                }
            }
            "git_push" | "git_pull" => {
                check(&["branch", "expected_head", "remote", "force"])?;
                let force = values
                    .get("force")
                    .map_or(Some(false), Value::as_bool)
                    .ok_or(error)?;
                if force && name != "git_push" {
                    return Err(error);
                }
                let remote = request["remote"]
                    .as_str()
                    .filter(|v| allowed_name(v, false))
                    .ok_or(error)?;
                Self::Sync {
                    remote: remote.into(),
                    push: name == "git_push",
                    force,
                    expected: None,
                }
            }
            _ => return Err(error),
        };
        if action.writes()
            && request["branch"]
                .as_str()
                .is_none_or(|n| !allowed_name(n, true))
        {
            return Err(error);
        }
        if action.writes() || values.contains_key("expected_head") {
            let head = request["expected_head"].as_str().ok_or(error)?;
            if !oid(head) && !(matches!(action, Self::Commit { .. }) && head == "unborn") {
                return Err(error);
            }
        }
        Ok(action)
    }
    pub fn writes(&self) -> bool {
        matches!(self, Self::Commit { .. } | Self::Sync { .. })
    }
}

pub struct Prepared {
    scope: FileScope,
    root: PathBuf,
    identity: WorkspaceIdentity,
    denied: Vec<PathBuf>,
    reserved: Vec<PathBuf>,
    request: Value,
    metadata: Value,
    proposal: ProposedAction,
    pub(super) operation: Action,
    pub(super) selected: String,
}

fn checked_path(root: &Path, scope: &FileScope, request: &Value) -> Local<String> {
    let path = request
        .get("path")
        .map_or(Some("."), Value::as_str)
        .ok_or(422u16)?;
    if path == "." {
        if !scope.unrestricted_reads() {
            return Err(DENIED);
        }
        return Ok(String::new());
    }
    relative(path)?;
    if !scope.readable(path) {
        return Err(DENIED);
    }
    let mut local = root.to_owned();
    for name in path.split('/') {
        local.push(name);
        if present(&local)? {
            let directory = local.is_dir();
            ordinary(&local, directory)?;
        }
    }
    if local.is_dir()
        && !scope.unrestricted_reads()
        && !scope.allows_input(&zeekagent_security::PathTarget::subtree(path).map_err(|_| DENIED)?)
    {
        return Err(DENIED);
    }
    Ok(path.into())
}

fn target(
    tree: &Tree<'_>,
    scope: &mut Scope<'_>,
    view: &View<'_>,
    operation: &Action,
    request: &Value,
    copy: bool,
) -> Local<Value> {
    let (repo, git, common) = lookup(tree.root, scope)?.ok_or(SOURCE)?;
    let head = if view.head.is_empty() {
        "unborn"
    } else {
        &view.head
    };
    if request
        .get("expected_head")
        .is_some_and(|expected| expected != head)
    {
        return Err(412);
    }
    if operation.writes() {
        if !view.prefix.is_empty()
            || !tree.scope.unrestricted_reads()
            || *tree.scope != FileScope::default()
        {
            return Err(DENIED);
        }
        if request["branch"] != view.branch {
            return Err(412);
        }
        if view.branch == "HEAD" && !(copy && matches!(operation, Action::Commit { .. })) {
            return Err(422);
        }
        if !matches!(operation, Action::Commit { .. }) && view.head.is_empty() {
            return Err(422);
        }
    }
    let raw = scope.text(&common.join("config"), 1024 * 1024)?;
    let remote = if let Action::Sync { remote, push, .. } = operation {
        let url = super::remote::resolve(&raw, remote, *push)?;
        let path = Path::new(&url);
        if path.is_absolute() {
            scope.check_origin(path, repo)?;
        }
        Some(url)
    } else {
        None
    };
    let mut result = json!({
        "workspace_id":tree.workspace,"root":tree.root,"git_directory":git,"common_directory":common,
        "root_identity":tree.identity,"branch":view.branch,"expected_head":head,"remote_url":remote,
        "index_digest":format!("sha256:{}",view.index),"metadata_digest":hex::encode(Sha256::digest(&raw))
    });
    if !operation.writes() {
        result["path"] = request.get("path").cloned().unwrap_or(json!("."));
    }
    if let Action::Commit {
        message,
        paths,
        time,
    } = operation
        && (paths.is_some() || time.is_some())
    {
        let stop = StopToken::default();
        let host = super::broker::Host::new(scope, view, &stop)?;
        let (tree, commit) = super::mutation::material(
            view,
            &host,
            scope,
            &common,
            message,
            paths.as_deref(),
            *time,
        )?;
        result["prepared_tree"] = json!(tree);
        result["selection_digest"] = json!(hex::encode(Sha256::digest(
            serde_json::to_vec(paths).map_err(|_| DENIED)?
        )));
        if time.is_some() {
            result["prepared_commit"] = json!(commit);
        }
    }
    if let Action::Sync { expected, .. } = operation {
        if let Some(head) = expected {
            result["remote_head"] = json!(head);
        } else {
            result["phase"] = json!("read_remote_head");
        }
    }
    if repo != view.repo {
        return Err(STALE);
    }
    Ok(result)
}

pub struct Tree<'a> {
    pub workspace: &'a str,
    pub root: &'a Path,
    pub identity: WorkspaceIdentity,
    pub denied: &'a [PathBuf],
    pub reserved: &'a [PathBuf],
    pub scope: &'a FileScope,
}

impl Tree<'_> {
    fn verify(&self) -> Result<()> {
        Files::open(self.workspace, self.root, self.denied, self.scope.clone())?
            .require_identity(self.identity)?;
        Ok(())
    }
    /// Read the original index once, before a public job is admitted.
    /// Only the caller who owns the trusted job ledger sees these bytes.
    pub fn inspect(&self, tool: &str, args: &Value, copy: bool) -> Result<(Value, Vec<u8>)> {
        self.verify()?;
        let action = Action::parse(tool, args).map_err(failed)?;
        if !action.writes() {
            return Err(Error::FileScope);
        }
        let mut scope = Scope::new(self.denied, self.reserved);
        let view = View::prepare(self.root, &mut scope)
            .map_err(failed)?
            .ok_or(Error::Unsupported)?;
        let info = target(self, &mut scope, &view, &action, args, copy).map_err(failed)?;
        let path = view.private.path().join("index");
        let index = if present(&path).map_err(failed)? {
            bytes(&path, MAX_INDEX).map_err(failed)?
        } else {
            Vec::new()
        };
        scope.verify().map_err(failed)?;
        Ok((info, index))
    }
    pub fn prepare(
        &self,
        tool: &str,
        args: &Value,
        explicit_instruction: bool,
    ) -> Result<Prepared> {
        self.bind(tool, args, Some(explicit_instruction), None, None, None)
    }
    pub fn proposal(&self, tool: &str, args: &Value) -> Result<Prepared> {
        self.bind(tool, args, None, None, None, None)
    }
    pub fn sync(
        &self,
        tool: &str,
        args: &Value,
        head: &str,
        explicit: Option<bool>,
    ) -> Result<Prepared> {
        self.bind(tool, args, explicit, Some(head), None, None)
    }
    pub fn commit(
        &self,
        args: &Value,
        paths: Option<&[String]>,
        time: Option<u64>,
        explicit: Option<bool>,
    ) -> Result<Prepared> {
        self.bind("git_commit", args, explicit, None, paths, time)
    }
    fn bind(
        &self,
        tool: &str,
        args: &Value,
        explicit: Option<bool>,
        observed: Option<&str>,
        paths: Option<&[String]>,
        time: Option<u64>,
    ) -> Result<Prepared> {
        self.verify()?;
        let mut operation = Action::parse(tool, args).map_err(failed)?;
        if let Action::Commit {
            paths: selected,
            time: stamp,
            ..
        } = &mut operation
        {
            *selected = paths.map(<[String]>::to_vec);
            *stamp = time;
        }
        if let Some(observed) = observed {
            let Action::Sync { push, expected, .. } = &mut operation else {
                return Err(Error::FileScope);
            };
            if !oid(observed) && !(observed == "absent" && *push) {
                return Err(Error::FileConflict);
            }
            *expected = Some(observed.to_owned());
        }
        let selected = checked_path(self.root, self.scope, args).map_err(failed)?;
        let mut scope = Scope::new(self.denied, self.reserved);
        let view = View::prepare(self.root, &mut scope)
            .map_err(failed)?
            .ok_or(Error::Unsupported)?;
        let metadata =
            target(self, &mut scope, &view, &operation, args, paths.is_some()).map_err(failed)?;
        scope.verify().map_err(failed)?;
        let action = json!([
            "zeek.git.v1",
            tool,
            args,
            metadata,
            self.scope,
            self.identity,
            explicit
        ]);
        let trusted_origin = metadata["remote_url"].as_str().is_some_and(|url| {
            [
                "https://github.com/",
                "https://gitlab.com/",
                "https://bitbucket.org/",
            ]
            .iter()
            .any(|prefix| {
                url.strip_prefix(prefix)
                    .is_some_and(|path| path.split('/').filter(|p| !p.is_empty()).count() >= 2)
            })
        });
        let proposal = ProposedAction {
            workspace_id: self.workspace.into(),
            tool: tool.into(),
            effect: if operation.writes() && explicit.is_none() {
                Effect::GitProposal
            } else {
                Effect::Git {
                    read_only: !operation.writes(),
                    explicit_instruction: explicit.unwrap_or(false),
                }
            },
            targets: if trusted_origin {
                Targets::GitOrigin
            } else if matches!(operation, Action::Sync { .. }) {
                Targets::IncludesExternal
            } else {
                Targets::AllInside
            },
            high_risk: matches!(
                operation,
                Action::Sync {
                    force: true,
                    expected: Some(_),
                    ..
                }
            ) && matches!(view.branch.as_str(), "main" | "master"),
            fingerprint: Sha256::digest(serde_json::to_vec(&action).map_err(|_| Error::FileScope)?)
                .into(),
        };
        Ok(Prepared {
            operation,
            selected,
            scope: self.scope.clone(),
            root: self.root.into(),
            identity: self.identity,
            denied: self.denied.to_vec(),
            reserved: self.reserved.to_vec(),
            request: args.clone(),
            metadata,
            proposal,
        })
    }
}

impl Prepared {
    pub fn action(&self) -> &ProposedAction {
        &self.proposal
    }
    pub fn target(&self) -> Value {
        self.metadata.clone()
    }
    pub fn execute(
        self,
        grant: AuthorizedAction,
        stop: &StopToken,
        mut authority: impl FnMut() -> io::Result<Authority>,
    ) -> Result<Value> {
        if stop.is_cancelled() {
            return Err(Error::Cancelled);
        }
        let tree = Tree {
            workspace: &self.proposal.workspace_id,
            root: &self.root,
            identity: self.identity,
            denied: &self.denied,
            reserved: &self.reserved,
            scope: &self.scope,
        };
        tree.verify()?;
        if checked_path(&self.root, &self.scope, &self.request).map_err(failed)? != self.selected {
            return Err(Error::FileConflict);
        }
        let mut scope = Scope::new(tree.denied, tree.reserved);
        scope.deadline = Instant::now() + Duration::from_secs(120);
        let view = View::prepare(tree.root, &mut scope)
            .map_err(failed)?
            .ok_or(Error::Unsupported)?;
        let copy = matches!(self.operation, Action::Commit { paths: Some(_), .. });
        let actual = target(
            &tree,
            &mut scope,
            &view,
            &self.operation,
            &self.request,
            copy,
        )
        .map_err(failed)?;
        if self.metadata != actual {
            return Err(Error::FileConflict);
        }
        let live = authority()?;
        grant.verify(&live, &self.proposal)?;
        scope.verify().map_err(failed)?;
        let host = broker::Host::new(&scope, &view, stop).map_err(failed)?;
        let mut fence = || {
            if stop.is_cancelled() {
                return Err(499u16);
            }
            tree.verify().map_err(|_| DENIED)?;
            grant
                .verify(&authority().map_err(|_| DENIED)?, &self.proposal)
                .map_err(|_| DENIED)?;
            Ok(())
        };
        let value = if self.operation.writes() {
            super::mutation::apply(
                &view,
                &host,
                &mut scope,
                &self.operation,
                &actual,
                &live.binding.operation_id,
                &mut fence,
            )?
        } else {
            let read = super::tools::read(&view, &host, &self.operation, &self.selected)
                .map_err(failed)?;
            scope.verify().map_err(failed)?;
            fence().map_err(failed)?;
            read
        };
        Ok(value)
    }
}
