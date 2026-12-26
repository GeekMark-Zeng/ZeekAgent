//! Freeze and publish the same bytes that are handed to a process or a
//! browser. Capture runs on a blocking thread, outside the SQLite writer.
use super::*;
use native::{Binding, Decision, FrozenInputs, HardLimit, PermissionLevel, Sandbox, Toolchain};
use std::collections::BTreeSet;
use std::{
    path::{Path, PathBuf},
    time::SystemTime,
};
use zeekagent_verification::digest;

pub(in crate::runtime) struct Programs {
    pub(in crate::runtime) sandbox: Option<Sandbox>,
    pub(super) digest: String,
}

impl Programs {
    fn open() -> Self {
        let sandbox = Self::probe().ok();
        let fingerprint = sandbox.as_ref().and_then(|v| v.fingerprint().ok());
        let digest = digest(&json!([
            "native-executors/1",
            std::env::consts::OS,
            std::env::consts::ARCH,
            fingerprint,
            zeekagent_browser::asset_digest()
        ]));
        Self { sandbox, digest }
    }

    fn probe() -> native::Result<Sandbox> {
        let image = std::env::current_exe()?;
        let dir = image.parent().ok_or(native::Error::Unsupported)?;
        let installed = dir.join("wxc-exec.exe");
        let source = Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .ok_or(native::Error::Unsupported)?;
        let dev = dir.parent() == Some(source.join("target").as_path());
        let packaged = installed.is_file();
        let broker = if packaged {
            installed
        } else if dev {
            source.join("resources/vendor/mxc/win32-x86_64/wxc-exec.exe")
        } else {
            return Err(native::Error::Unsupported);
        };
        let mut tools = vec![];
        let mut add = |name: &str, home: PathBuf, filename: &str| {
            let path = home.join(filename);
            if home.is_absolute() && path.is_file() {
                tools.push(Toolchain {
                    name: name.into(),
                    executable: path,
                    installation: Some(home),
                });
            }
        };
        // No search through the working directory, user aliases or PATH.
        if let Some(base) = std::env::var_os("ProgramFiles") {
            add("node", PathBuf::from(base).join("nodejs"), "node.exe");
        }
        let python = if dev {
            std::fs::read_to_string(source.join(".venv/pyvenv.cfg"))
                .ok()
                .and_then(|data| {
                    data.lines()
                        .find_map(|s| s.strip_prefix("home = ").map(PathBuf::from))
                })
        } else {
            None
        };
        if let Some(home) = python.or_else(|| {
            [
                "C:/Python314",
                "C:/Python313",
                "C:/Python312",
                "C:/Python311",
            ]
            .into_iter()
            .map(PathBuf::from)
            .find(|path| path.join("python.exe").is_file())
        }) {
            add("python", home, "python.exe");
        }
        Self::select(&broker, tools, packaged)
    }

    fn select(broker: &Path, tools: Vec<Toolchain>, packaged: bool) -> native::Result<Sandbox> {
        if packaged && !tools.iter().any(|tool| tool.name == "node") {
            // Compile the build's pin into the service. Do not trust a digest
            // read from the installed directory or from a workspace.
            let manifest: Value = serde_json::from_str(include_str!(concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../../resources/browser_sdk/node-runtime.json"
            )))
            .map_err(|_| native::Error::Unsupported)?;
            let mut expected = [0; 32];
            hex::decode_to_slice(
                manifest["sha256"]
                    .as_str()
                    .ok_or(native::Error::Unsupported)?,
                &mut expected,
            )
            .map_err(|_| native::Error::Unsupported)?;
            return Sandbox::probe_bundled(broker, tools, expected);
        }
        if tools.is_empty() {
            return Err(native::Error::Unsupported);
        }
        Sandbox::probe(broker, tools)
    }
}

#[cfg(test)]
mod bundled_node;

impl Runs {
    pub(in crate::runtime) async fn programs(&self) -> Result<&Programs> {
        self.programs
            .get_or_try_init(|| async {
                tokio::task::spawn_blocking(Programs::open)
                    .await
                    .map_err(|_| Error::unavailable())
            })
            .await
    }

    pub(in crate::runtime) fn executable(&self) -> bool {
        self.programs.get().is_some_and(|p| p.sandbox.is_some())
    }
}

pub(super) fn capture_digest(target: &Target) -> String {
    let candidate = target
        .actor
        .as_deref()
        .and_then(|a| a.candidate.as_deref())
        .map(|id| (id, &target.tree.scope));
    execution::input_digest::capture(&target.config, &target.policy, candidate)
}

pub(super) fn policy_digest(target: &Target, owner: &Lease) -> String {
    let candidate = target
        .actor
        .as_deref()
        .and_then(|a| a.candidate.as_deref())
        .map(|id| (id, &target.tree.scope));
    execution::input_digest::policy(&target.config, &target.policy, candidate, owner)
}

#[derive(Clone)]
pub(super) enum Stage {
    Current,
    Inputs(Arc<Actor>),
    Command(Arc<Actor>, Arc<Value>, Arc<effects::command_snapshot::View>),
    Before(String),
    After(String),
}
impl Stage {
    fn observed(&self, db: &Connection, lease: &Lease) -> Result<Vec<String>> {
        if matches!(self, Self::Current) {
            effects::command_snapshot::published(db, lease)
        } else {
            Ok(Vec::new())
        }
    }
    fn actor(&self) -> Option<Arc<Actor>> {
        if let Self::Inputs(actor) | Self::Command(actor, ..) = self {
            Some(actor.clone())
        } else {
            None
        }
    }
    fn permissions(&self, db: &Connection, lease: &Lease) -> Result<(FileScope, FileScope)> {
        let policy = mandate(db, lease)?;
        let scope = match self {
            Self::Inputs(actor) => actor.scope(db, lease)?,
            Self::Command(actor, arguments, view) => {
                let current = effects::command_snapshot::view(
                    db,
                    lease,
                    &actor.invocation,
                    &actor.key,
                    arguments,
                )?;
                if current != **view
                    || actor.candidate != delegations::candidate_task_id(db, &actor.invocation)?
                {
                    return Err(invalid());
                }
                current.files
            }
            _ => policy.clone(),
        };
        Ok((scope, policy))
    }
    fn stage(&self) -> CaptureStage<'_> {
        match self {
            Self::Current | Self::Inputs(_) | Self::Command(..) => CaptureStage::Current,
            Self::Before(id) => CaptureStage::Before(id),
            Self::After(id) => CaptureStage::After(id),
        }
    }
}
pub(super) struct Capture {
    pub(super) files: FrozenInputs,
    pub(super) id: String,
    pub(super) scope: crate::review::Scope,
}

fn freeze(
    store: Arc<Store>,
    owner: Arc<Lease>,
    stage: Stage,
    paths: Option<Vec<String>>,
    browser: bool,
    environment: String,
    stop: StopToken,
) -> Result<Capture> {
    let mut commits = store.subscribe();
    let handle = Handle::current();
    let fetch = || {
        let req = call(&store, "selectCaptureInputs");
        let lease = owner.clone();
        let selected = stage.clone();
        handle.block_on(store.read(move |db| {
            let config = execution::capture_target(db, &req, Owner::Run(&lease), selected.stage())?;
            Ok((
                config,
                selected.permissions(db, &lease)?,
                selected.observed(db, &lease)?,
            ))
        }))
    };
    let (config, (scope, policy), observed) = fetch()?;
    let target = Target::open(&store, config, scope, policy, stage.actor())?;
    let cfg = &target.config;
    if paths
        .as_ref()
        .is_some_and(|items| items.iter().any(|v| v == "."))
        && !target.tree.scope.unrestricted_reads()
    {
        return Err(denied(
            "Use explicitly authorized input files for this assignment.",
        ));
    }
    let tool = if matches!(stage, Stage::Command(..)) {
        "run_shell"
    } else if browser {
        "run_browser"
    } else {
        "run_validation"
    };
    let to_error = |e: native::Error| Error::new(422, "invalid_request", &reason(&e));
    let timeout = native::capture_settings(&cfg.settings)
        .map_err(to_error)?
        .timeout;
    let auth = Authority {
        binding: Binding {
            workspace_id: cfg.workspace_id.clone(),
            session_id: owner.session_id.clone(),
            run_id: owner.run_id.clone(),
            operation_id: cfg.snapshot_id.clone(),
            lease_token: owner.token.clone(),
            database_generation: effects::database_generation(&owner.epoch)?,
            run_generation: owner.generation.try_into().map_err(|_| invalid())?,
            permission_revision: cfg.permission_revision,
        },
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: vec![HardLimit {
            source: "capture".into(),
            permission: PermissionLevel::WorkspaceReadonly,
            allowed_tools: Some(BTreeSet::from([tool.into()])),
        }],
        expires_at: SystemTime::now().checked_add(timeout).ok_or_else(invalid)?,
    };
    let allowed = paths
        .as_deref()
        .map(|items| target.tree.files()?.input_targets(items))
        .transpose()
        .map_err(to_error)?
        .flatten();
    let plan = if let Stage::Command(_, _, view) = &stage {
        target
            .tree
            .files()
            .map_err(to_error)?
            .prepare_scoped_snapshot(
                native::capture_settings(&cfg.settings).map_err(to_error)?,
                &view.writes,
                &view.excluded,
            )
    } else if !observed.is_empty() && !browser && paths.is_none() {
        target
            .tree
            .files()
            .map_err(to_error)?
            .prepare_observed_snapshot(
                native::capture_settings(&cfg.settings).map_err(to_error)?,
                &observed,
            )
    } else {
        target.tree.capture(&cfg.settings, allowed, browser)
    }
    .map_err(to_error)?;
    let Decision::Allow(permit) = auth.decide(plan.action()) else {
        return Err(invalid());
    };
    let frozen = plan
        .capture(permit, &stop, || {
            if commits.has_changed().map_err(io::Error::other)? {
                commits = store.subscribe();
                let (mut checked, (scope, policy), current) = fetch().map_err(io::Error::other)?;
                checked.snapshot_id.clone_from(&cfg.snapshot_id);
                if checked != *cfg
                    || scope != target.tree.scope
                    || policy != target.policy
                    || current != observed
                {
                    return Err(io::ErrorKind::PermissionDenied.into());
                }
            }
            Ok(auth.clone())
        })
        .map_err(to_error)?;
    let current = crate::review::Scope {
        snapshot_id: cfg.snapshot_id.clone(),
        capture_digest: capture_digest(&target),
        policy_digest: policy_digest(&target, &owner),
        environment_digest: environment,
        readable: frozen
            .manifest()
            .files
            .iter()
            .map(|f| f.path.clone())
            .collect(),
    };
    let mut output = execution::prepare_copy(
        &store,
        target.config,
        serde_json::to_value(frozen.manifest())?,
        frozen.digest(),
    )?;
    if browser {
        for entry in &frozen.manifest().files {
            if stop.is_cancelled() {
                return Err(invalid());
            }
            let bytes = frozen
                .browser_resource(&auth.binding, &entry.path)
                .map_err(to_error)?;
            output.file(&entry.path, &bytes)?;
        }
    } else {
        frozen
            .visit_files(&auth.binding, |entry, bytes| {
                if stop.is_cancelled() {
                    return Err(io::ErrorKind::Interrupted.into());
                }
                output.file(&entry.path, bytes).map_err(io::Error::other)
            })
            .map_err(to_error)?;
    }
    let prepared = output.finish()?;
    let req = call(&store, "confirmCapture");
    let saved = handle.block_on(store.write(move |db| {
        let (scope, policy) = stage.permissions(db, &owner)?;
        if scope != target.tree.scope
            || policy != target.policy
            || observed != stage.observed(db, &owner)?
        {
            return Err(invalid());
        }
        let row = execution::complete_capture(db, &req, Owner::Run(&owner), &prepared)?;
        if matches!(stage, Stage::Command(..)) {
            effects::command_snapshot::retain(
                db,
                &owner,
                row["snapshot_id"].as_str().ok_or_else(invalid)?,
                None,
            )?;
        }
        if let Some(actor) = stage.actor()
            && let Some(task) = actor.candidate.as_deref()
        {
            db.execute(
                "INSERT INTO zeek_candidate_inputs(snapshot_id,task_id) VALUES(?,?)",
                [row["snapshot_id"].as_str().ok_or_else(invalid)?, task],
            )?;
        }
        Ok(row)
    }))?;
    if saved["snapshot_id"] != current.snapshot_id || saved["manifest"]["digest"] != frozen.digest()
    {
        return Err(invalid());
    }
    Ok(Capture {
        id: current.snapshot_id.clone(),
        files: frozen,
        scope: current,
    })
}

impl Runs {
    /// A checkout or recursive delete can fail after publishing only some
    /// files. Retain a paired observation if the original lease still permits
    /// one. A snapshot cannot make an ambiguous operation successful.
    pub(super) async fn interrupted_tree(
        &self,
        owner: Arc<Lease>,
        operation: String,
        cancel: &Cancellation,
    ) -> ResultKind {
        let actor = owner.clone();
        let id = operation.clone();
        let req = call(&self.store, "inspectInterruptedTree");
        if !cancel.cancelled()
            && self
                .store
                .read(move |db| effects::authority(db, &req, &actor, &id).map(|_| ()))
                .await
                .is_ok()
        {
            // A missing, revoked or unstable capture leaves the operation
            // held for manual reconciliation in exactly the same state.
            let _ = self
                .capture(owner, Stage::After(operation), None, false, cancel)
                .await;
        }
        ResultKind::Unknown
    }

    pub(super) async fn capture(
        &self,
        owner: Arc<Lease>,
        stage: Stage,
        paths: Option<Vec<String>>,
        browser: bool,
        cancel: &Cancellation,
    ) -> Result<Capture> {
        let store = self.store.clone();
        let digest = self.programs().await?.digest.clone();
        if cancel.cancelled() {
            return Err(invalid());
        }
        let stop = StopToken::default();
        let signal = stop.clone();
        let mut task = tokio::task::spawn_blocking(move || {
            freeze(store, owner, stage, paths, browser, digest, signal)
        });
        tokio::select! {
            data=&mut task=>data,
            _=cancel.wait()=>{stop.cancel();task.await}
        }
        .map_err(|_| Error::unavailable())?
    }
}
