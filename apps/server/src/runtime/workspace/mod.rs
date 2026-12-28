//! All native file and command work goes through one dispatch path. The
//! database writer holds no filesystem handles and never waits for a child.
mod background;
pub(super) use background::Background;
mod browser;
mod external;
mod files;
mod inputs;
mod instructions;
mod isolated;
mod mcp;
mod process;
mod publish;
mod removal;
mod repository;
mod review_host;
mod task_host;
#[cfg(test)]
mod tests;
mod web;
pub(super) use inputs::Programs;

use super::{tools::Observation, *};
use effects::{Admission, Dispatch, Owner};
use std::{io, sync::Arc};
use tokio::runtime::Handle;
use zeekagent_processes::{
    self as native, Authority, Executor, FileScope, Journal, StopToken, Worktree,
};
use zeekagent_security::Effect;
use zeekagent_storage::{artifacts, delegations, execution::CaptureStage, verification};
use zeekagent_tools::Request;

struct Job {
    owner: Arc<Lease>,
    invocation: String,
    key: String,
    public_call: Option<(String, String)>,
    suite_source: Option<(String, String)>,
    read_only: bool,
}

struct Target {
    tree: Worktree,
    config: execution::CopyTarget,
    policy: FileScope,
    actor: Option<Arc<Actor>>,
}

#[derive(Clone)]
struct Live {
    handle: Handle,
    store: Arc<Store>,
    owner: Arc<Lease>,
    operation: String,
    process: String,
    notice: Option<Arc<tokio::sync::Notify>>,
}

struct Prepared {
    plan: Engine,
    request: Request,
    context: Value,
    target: Value,
    revision: u64,
}

enum Engine {
    Native(native::Prepared),
    Container(Box<isolated::Command>),
    Git(Box<repository::Plan>),
    Directory(Box<native::PreparedRemoval>),
    Browser(Box<zeekagent_browser::Prepared>),
    Mcp(Box<zeekagent_storage::configuration::McpInvocation>),
}

impl Engine {
    fn action(&self) -> &native::ProposedAction {
        match self {
            Self::Native(plan) => plan.action(),
            Self::Container(plan) => &plan.bound.proposal,
            Self::Git(plan) => plan.action(),
            Self::Directory(plan) => plan.action(),
            Self::Browser(item) => item.action(),
            Self::Mcp(item) => &item.proposal,
        }
    }
}

enum ResultKind {
    Web(Box<effects::web::Receipt>),
    Body(Value),
    Process(Box<process::Finished>),
    Recorded(effects::Outcome, Value, Vec<artifacts::PreparedStream>),
    Changed,
    Error(String),
    Unknown,
}

struct Receipt {
    result: ResultKind,
    operation: String,
    attempt: String,
    name: String,
}

enum Progress {
    Skip(Observation),
    Pending,
    Background(Box<background::Launch>),
    Finished(Receipt),
}

fn denied(reason: &str) -> Error {
    Error::new(403, "permission_denied", reason)
}

fn reason(error: &native::Error) -> String {
    match error {
        native::Error::Unknown(_) => "The process must be reconciled before continuing.".into(),
        native::Error::Preparation(e) if e.kind() == io::ErrorKind::NotFound => {
            "The requested resource does not exist.".into()
        }
        native::Error::Preparation(err) if err.raw_os_error() == Some(32) => {
            "A file or directory is in use.".into()
        }
        native::Error::Preparation(_) => {
            "Cannot open the resource with the current permission.".into()
        }
        _ => error.to_string(),
    }
}

#[derive(Clone)]
struct Actor {
    invocation: String,
    key: String,
    tool: String,
    candidate: Option<String>,
    private: Option<Arc<delegations::PrivateTree>>,
}

impl Actor {
    fn scope(&self, db: &Connection, owner: &Lease) -> Result<FileScope> {
        if self.candidate != delegations::candidate_task_id(db, &self.invocation)? {
            return Err(invalid());
        }
        delegations::guard_keyed(db, owner, &self.invocation, &self.tool, &self.key)
    }
}

fn mandate(db: &Connection, owner: &Lease) -> Result<FileScope> {
    zeekagent_storage::hyper::validate_mandate(db, &owner.run, &owner.configuration)?;
    delegations::constraints(db, owner)?
        .restrict(FileScope::default())
        .map_err(|_| denied("The current assignment no longer authorizes that file scope."))
}

impl Target {
    fn open(
        store: &Store,
        config: execution::CopyTarget,
        scope: FileScope,
        policy: FileScope,
        actor: Option<Arc<Actor>>,
    ) -> Result<Self> {
        store.require_project_root(&config.root_path)?;
        let mut root = config.root_path.clone();
        let mut identity = &config.root_identity;
        if let Some(guard) = actor.as_deref() {
            if guard.private.is_some() != guard.candidate.is_some() {
                return Err(invalid());
            }
            if let Some(view) = guard.private.as_deref() {
                root.clone_from(&view.path);
                identity = &view.identity;
            }
        }
        let tree = Worktree {
            workspace_id: config.workspace_id.clone(),
            root,
            identity: serde_json::from_value(identity.clone())?,
            denied: crate::copies::protected(store)?,
            scope,
        };
        Ok(Self {
            tree,
            config,
            policy,
            actor,
        })
    }
}

impl Job {
    async fn target(&self, store: &Store, name: &str) -> Result<Target> {
        let owner = self.owner.clone();
        let req = call(store, "prepareWorkspaceAction");
        let mut actor = Actor {
            invocation: self.invocation.clone(),
            key: self.key.clone(),
            tool: name.to_owned(),
            candidate: None,
            private: None,
        };
        let (config, scope, policy, mut actor) = store
            .read(move |db| {
                let config =
                    execution::capture_target(db, &req, Owner::Run(&owner), CaptureStage::Current)?;
                actor.candidate = delegations::candidate_task_id(db, &actor.invocation)?;
                let scope = actor.scope(db, &owner)?;
                let policy = mandate(db, &owner)?;
                Ok((config, scope, policy, actor))
            })
            .await?;
        if actor.candidate.is_some() {
            actor.private = delegations::private_tree(store, self.owner.clone(), &actor.invocation)
                .await?
                .map(Arc::new);
        }
        Target::open(store, config, scope, policy, Some(Arc::new(actor)))
    }
}

impl Runs {
    fn local_tool(&self, lease: &Lease, name: &str) -> bool {
        match name {
            "run_validation" => {
                lease.configuration["execution_mode"] == "trusted_local" && self.executable()
            }
            "run_browser" => {
                lease.configuration["execution_mode"] == "trusted_local"
                    && self.browser.available().is_ok()
            }
            _ => true,
        }
    }

    pub(super) async fn workspace(
        &self,
        frame: Frame,
        tool: ToolCall,
        request: Request,
        stop: &Cancellation,
        background: &mut Background,
    ) -> Result<Option<Frame>> {
        let job = Job {
            owner: frame.owner.clone(),
            invocation: frame.invocation.clone(),
            key: frame.cursor.tool_key(),
            public_call: Some((tool.call_id.clone(), tool.name.clone())),
            suite_source: frame.cursor.suite_source(&tool),
            read_only: false,
        };
        let (request, receipt) = external::recovery(&self.store, &job, request).await?;
        if let Some(receipt) = receipt {
            return external::deliver(&self.store, frame, tool, request.name, receipt).await;
        }
        match self.dispatch(job, request, stop).await? {
            Progress::Pending => Ok(None),
            Progress::Skip(value) => self.observe(frame, tool, value).await,
            Progress::Background(work) => background.launch(&self.store, frame, tool, *work).await,
            Progress::Finished(receipt) => {
                let req = call(&self.store, "settleWorkspaceAction");
                self.store
                    .write(move |db| {
                        let attempt = receipt.attempt.clone();
                        let Some(result) = receipt.settle(db, &req, &frame.owner)? else {
                            return Ok(None);
                        };
                        tools::publish(db, &req, frame, &tool, &attempt, result)
                    })
                    .await
            }
        }
    }

    // Keep the largest transport state out of callers' futures. In particular,
    // verification and workflow callers may already be several actions deep.
    fn dispatch<'a>(
        &'a self,
        job: Job,
        request: Request,
        cancel: &'a Cancellation,
    ) -> std::pin::Pin<Box<dyn std::future::Future<Output = Result<Progress>> + Send + 'a>> {
        if matches!(request.name.as_str(), "web_fetch" | "web_search") {
            return Box::pin(self.web_task(job, request, cancel));
        }
        if matches!(request.name.as_str(), "git_push" | "git_pull") {
            return Box::pin(self.sync_remote(job, request, cancel));
        }
        Box::pin(self.dispatch_one(job, request, cancel, None))
    }

    async fn dispatch_one(
        &self,
        job: Job,
        request: Request,
        cancel: &Cancellation,
        remote: Option<String>,
    ) -> Result<Progress> {
        let name = request.name.clone();
        if name == "run_shell"
            && request.arguments["shell"] == "pwsh"
            && (job.read_only
                || job.suite_source.is_some()
                || job
                    .public_call
                    .as_ref()
                    .is_none_or(|(_, name)| name != "run_shell")
                || job.owner.configuration["execution_mode"] != "trusted_local"
                || job.owner.configuration["harness"]["mode"] == "sim"
                || !job.owner.configuration["historical_boundary"].is_null()
                || !job.owner.configuration["replay_preview_id"].is_null()
                || effects::host::requested(&request.arguments))
        {
            return Ok(Progress::Skip(Observation::error(
                &name,
                "PowerShell 7 requires an explicit local script in workspace isolation.",
            )));
        }
        if matches!(name.as_str(), "run_validation" | "run_browser")
            && job.owner.configuration["execution_mode"] != "trusted_local"
        {
            return Ok(Progress::Skip(Observation::error(
                &name,
                "Local verification cannot run in a container-only session.",
            )));
        }
        if name == "run_shell" && job.owner.configuration["execution_mode"] != "trusted_local" {
            return match self.prepare_isolated(&job, request, cancel).await {
                Ok(plan) => self.execute_plan(job, plan, cancel, None).await,
                Err(e) if matches!(e.status, 400 | 403 | 404 | 409 | 412 | 422) => {
                    Ok(Progress::Skip(Observation::error(&name, &e.message)))
                }
                Err(e) => Err(e),
            };
        }
        if name == "run_shell" && request.arguments.get("write_paths").is_some() {
            return self.publish_command(job, request, cancel).await;
        }
        if external::selected(&job, &request) {
            return match external::prepare(&self.store, &job, request).await {
                Ok((plan, review)) => self.execute_plan(job, plan, cancel, Some(review)).await,
                Err(e) if matches!(e.status, 400 | 403 | 404 | 409 | 412 | 422) => {
                    Ok(Progress::Skip(Observation::error(&name, &e.message)))
                }
                Err(e) => Err(e),
            };
        }
        let (review, request) = if name == "run_shell"
            && effects::host::requested(&request.arguments)
        {
            if job.read_only || job.suite_source.is_some() {
                return Ok(Progress::Skip(Observation::error(
                    &name,
                    "A reviewer cannot request host access.",
                )));
            }
            let owner = job.owner.clone();
            let actor = job.invocation.clone();
            let key = job.key.clone();
            let req = call(&self.store, "prepareHostCommand");
            let call = self
                .store
                .read(move |db| effects::host::preflight(db, &req, &owner, &actor, &key, &request))
                .await;
            match call {
                Ok(bound) => bound,
                Err(e) if matches!(e.status, 400 | 403 | 404 | 409 | 412 | 422) => {
                    return Ok(Progress::Skip(Observation::error(&name, &e.message)));
                }
                Err(e) => return Err(e),
            }
        } else {
            (None, request)
        };
        let target = match job.target(&self.store, &name).await {
            Ok(target) => target,
            Err(error) if matches!(error.status, 400 | 403 | 404 | 422) => {
                return Ok(Progress::Skip(Observation::error(&name, &error.message)));
            }
            Err(error) => return Err(error),
        };
        // Hold the private directory through final OS completion.
        let _private = target.actor.clone();
        let result = if name.starts_with("git_") {
            self.prepare_git(&job, target, request, cancel, remote)
                .await
        } else if name == "delete_directory" {
            self.prepare_removal(&job, target, request, cancel).await
        } else {
            self.prepare_local(&job, target, request, cancel).await
        };
        let plan = match result {
            Ok(Ok(item)) => item,
            Ok(Err(reply)) => return Ok(Progress::Skip(reply)),
            Err(e) if matches!(e.status, 400 | 403 | 404 | 422) => {
                return Ok(Progress::Skip(Observation::error(&name, &e.message)));
            }
            Err(e) => return Err(e),
        };
        self.execute_plan(job, plan, cancel, review).await
    }

    async fn execute_plan(
        &self,
        job: Job,
        plan: Prepared,
        cancel: &Cancellation,
        review: Option<effects::ReviewedCall>,
    ) -> Result<Progress> {
        let name = plan.request.name.clone();
        let background = name == "run_shell" && plan.request.arguments["background"] == true;
        if background
            && (job.public_call.is_none()
                || job.read_only
                || job.suite_source.is_some()
                || plan.request.arguments.get("write_paths").is_some())
        {
            return Ok(Progress::Skip(Observation::error(
                &name,
                "This execution requires a foreground command.",
            )));
        }
        let req = call(&self.store, "admitWorkspaceAction");
        let args = match &plan.plan {
            Engine::Mcp(item) => item.arguments.clone(),
            _ => files::normalized(&plan.request),
        };
        let owner = job.owner.clone();
        let current = owner.clone();
        let admission = self
            .store
            .write(move |db| {
                let dispatch = Dispatch {
                    key: review.as_ref().map_or(&job.key, effects::ReviewedCall::key),
                    public_call: job
                        .public_call
                        .as_ref()
                        .map(|(id, name)| (id.as_str(), name.as_str())),
                    invocation: &job.invocation,
                    proposal: plan.plan.action(),
                    arguments: args,
                    target: plan.target,
                    context: plan.context,
                    permission_revision: plan.revision,
                    read_only: job.read_only,
                    reusable: review.is_some()
                        && matches!(
                            plan.plan.action().effect,
                            Effect::FileRead | Effect::FileWrite | Effect::FileDelete
                        )
                        && !plan.plan.action().high_risk,
                };
                let result = match &review {
                    Some(review) => effects::admit_reviewed(db, &req, &current, dispatch, review)?,
                    None => effects::admit(db, &req, &current, dispatch)?,
                };
                if let Admission::Waiting(ref approval) = result {
                    if job.read_only {
                        return Err(denied(
                            "An independent review cannot request additional authority.",
                        ));
                    }
                    execution::apply(
                        db,
                        &req,
                        &current,
                        Action::WaitApproval {
                            approval_ids: vec![approval.clone()],
                        },
                    )?;
                }
                Ok((result, plan.plan))
            })
            .await;
        let (admission, plan) = match admission {
            Ok(value) => value,
            Err(e) if e.status == 409 || e.status == 403 => {
                return Ok(Progress::Skip(Observation::error(
                    &name,
                    "The original action or authority changed. Review the current input.",
                )));
            }
            Err(e) => return Err(e),
        };
        let permit = match admission {
            Admission::Waiting(_) => return Ok(Progress::Pending),
            Admission::Denied(reason) => {
                return Ok(Progress::Skip(Observation::error(&name, &reason)));
            }
            Admission::Granted(item) => *item,
        };
        let operation = id(&permit.operation)?.to_owned();
        let live = Live {
            handle: Handle::current(),
            store: self.store.clone(),
            owner,
            operation: operation.clone(),
            process: zeekagent_storage::new_id("process"),
            notice: None,
        };
        let attempt = permit.attempt_id.clone();
        let result = match plan {
            Engine::Mcp(invocation) => {
                let req = call(&self.store, "callMcpTool");
                use zeekagent_storage::configuration::invoke_mcp;
                match invoke_mcp(
                    &self.store,
                    &req,
                    &live.owner,
                    *invocation,
                    permit.grant,
                    cancel,
                )
                .await
                {
                    Ok(value) => Ok(ResultKind::Body(json!({"result":value}))),
                    Err(e) if e.code == "operation_result_unknown" => Ok(ResultKind::Unknown),
                    Err(e) => Ok(ResultKind::Error(e.message)),
                }
            }
            Engine::Browser(active) => self.browser_task(live, *active, permit, cancel).await,
            Engine::Git(active) => self.git_task(live, *active, permit, cancel).await,
            Engine::Directory(active) => self.remove_directory(live, *active, permit, cancel).await,
            item @ (Engine::Native(_) | Engine::Container(_)) if background => {
                return Ok(Progress::Background(Box::new(background::Launch {
                    live,
                    item,
                    permit,
                })));
            }
            // The guarded engine owns a protocol stream and a writeback plan.
            // Its future must not inflate every ordinary tool and workflow frame.
            Engine::Container(command) => {
                Box::pin(self.container_task(live, *command, permit, cancel)).await
            }
            Engine::Native(item) => self.native_task(live, item, permit, cancel, &name).await,
        };
        Ok(Progress::Finished(Receipt {
            result: result.unwrap_or(ResultKind::Unknown),
            name,
            operation,
            attempt,
        }))
    }

    async fn native_task(
        &self,
        live: Live,
        plan: native::Prepared,
        permit: effects::Admitted,
        cancel: &Cancellation,
        name: &str,
    ) -> Result<ResultKind> {
        let shell = name == "run_shell";
        let before = if shell {
            let captured = self
                .capture(
                    live.owner.clone(),
                    inputs::Stage::Before(live.operation.clone()),
                    None,
                    false,
                    cancel,
                )
                .await;
            match captured {
                Ok(saved) => Some(saved.id),
                Err(_) => {
                    return Ok(ResultKind::Error(
                        "The working copy could not be captured before launch.".into(),
                    ));
                }
            }
        } else {
            None
        };
        let stopper = StopToken::default();
        if cancel.cancelled() {
            stopper.cancel();
        }
        let signal = stopper.clone();
        let active = live.clone();
        let started = std::time::Instant::now();
        let mut work =
            tokio::task::spawn_blocking(move || plan.execute(permit.grant, &signal, &active));
        let output = tokio::select! {
            result=&mut work=>result,
            _=cancel.wait()=>{stopper.cancel();work.await},
            _=self.watch_process(live.owner.clone(),live.operation.clone()),if shell||name=="run_validation"=>{
                stopper.cancel();work.await
            }
        };
        let result = match output {
            Err(_) | Ok(Err(native::Error::Unknown(_) | native::Error::FileRecoveryRequired)) => {
                ResultKind::Unknown
            }
            Ok(Err(error)) => ResultKind::Error(reason(&error)),
            Ok(Ok(native::Outcome::Read(data))) => {
                let mut result = serde_json::to_value(data)?;
                let expected =
                    &permit.operation["normalized_action"]["arguments"]["expected_digest"];
                if !expected.is_null() && expected != &result["digest"] {
                    ResultKind::Error("The file differs from the requested digest.".into())
                } else {
                    if result["text"].is_string() {
                        let end = result["next_line"]
                            .as_u64()
                            .map(|v| v.saturating_sub(1))
                            .or(result["total_lines"].as_u64())
                            .ok_or_else(invalid)?;
                        result["end_line"] = json!(end);
                        result["truncated"] =
                            json!(result["next_line"].is_number() || result["start_line"] != 1);
                    }
                    ResultKind::Body(result)
                }
            }
            Ok(Ok(native::Outcome::Search(data))) => ResultKind::Body(serde_json::to_value(data)?),
            Ok(Ok(native::Outcome::Changed(file))) if file.operation_id == live.operation => {
                ResultKind::Changed
            }
            Ok(Ok(native::Outcome::Process(data))) => {
                let current = live.clone();
                let finished = tokio::task::spawn_blocking(move || {
                    current.output(&permit.operation, data, started)
                })
                .await
                .map_err(|_| invalid())??;
                if let Some(initial) = before {
                    let req = call(&self.store, "commitWorkspaceExit");
                    let owner = live.owner.clone();
                    let op = live.operation.clone();
                    let (state, mut result, streams) = self
                        .store
                        .write(move |db| {
                            let admitted = effects::authority(db, &req, &owner, &op).is_ok();
                            finished.persist(db, &req, &owner, &op, admitted)
                        })
                        .await?;
                    let after = self
                        .capture(
                            live.owner,
                            inputs::Stage::After(live.operation),
                            None,
                            false,
                            // The command has exited. Its bounded, read-only settlement
                            // must finish even when that exit was requested by cancellation.
                            &Cancellation::new(),
                        )
                        .await?;
                    result["before_snapshot_id"] = json!(initial);
                    result["after_snapshot_id"] = json!(after.id);
                    ResultKind::Recorded(state, result, streams)
                } else {
                    ResultKind::Process(Box::new(finished))
                }
            }
            Ok(Ok(_)) => ResultKind::Unknown,
        };
        Ok(result)
    }
}

impl Receipt {
    fn settle(self, db: &Connection, req: &Call, owner: &Lease) -> Result<Option<Observation>> {
        let run = Owner::Run(owner);
        let op = &self.operation;
        let allowed = effects::authority(db, req, owner, op).is_ok();
        if matches!(&self.result, ResultKind::Unknown | ResultKind::Error(_))
            && matches!(
                self.name.as_str(),
                "run_validation" | "run_browser" | "run_shell"
            )
        {
            effects::processes::interrupted(
                db,
                req,
                owner,
                op,
                matches!(self.result, ResultKind::Unknown),
            )?;
        }
        let mut streams = Vec::new();
        let (state, mut result) = match self.result {
            ResultKind::Web(data) => data.publish(db, req, owner)?,
            ResultKind::Process(data) => {
                let (state, value, observed) = data.persist(db, req, owner, op, allowed)?;
                streams = observed;
                (state, value)
            }
            ResultKind::Recorded(state, value, observed) if allowed => {
                streams = observed;
                (state, value)
            }
            ResultKind::Recorded(effects::Outcome::Unknown, _, _) => {
                (effects::Outcome::Unknown, json!({"reconcile":true}))
            }
            ResultKind::Recorded(_, mut value, _) => {
                process::withhold(&mut value)?;
                (effects::Outcome::Failed, value)
            }
            ResultKind::Unknown => (effects::Outcome::Unknown, json!({"reconcile":true})),
            ResultKind::Error(message) => (effects::Outcome::Failed, json!({"error":message})),
            ResultKind::Body(value) if allowed => (effects::Outcome::Succeeded, value),
            ResultKind::Body(_) => (
                effects::Outcome::Failed,
                json!({"error":"Permission changed. The result was withheld."}),
            ),
            ResultKind::Changed => (effects::Outcome::Succeeded, effects::file_result(db, op)?),
        };
        result["operation_id"] = json!(op);
        let record = effects::settle(db, req, run, op, state, result.clone())?;
        for output in streams {
            output.publish(db, req, &record)?;
        }
        if matches!(state, effects::Outcome::Unknown) {
            execution::finish_attempt(
                db,
                req,
                owner,
                &self.attempt,
                "failed",
                None,
                Some(
                    json!({"message":"The operation requires reconciliation.","code":"operation_result_unknown"}),
                ),
            )?;
            execution::apply(
                db,
                req,
                owner,
                Action::Finish {
                    outcome: Outcome::RecoveryRequired,
                    reason: Some("The workspace action has an unknown outcome.".into()),
                },
            )?;
            return Ok(None);
        }
        if allowed {
            if record["normalized_action"]["kind"] == "file_read_permission"
                && matches!(state, effects::Outcome::Succeeded)
            {
                result["root_path"] = record["target"]["root"].clone();
                result["authorization_operation_id"] = json!(op);
            }
            effects::explain_edit(db, &record, &mut result)?;
        }
        if allowed
            && matches!(self.name.as_str(), "run_browser" | "run_validation")
            && result["process_id"].is_string()
        {
            verification::bind_process(db, req, owner, &record)?;
        }
        if allowed
            && self.name == "read_file"
            && result["text"].is_string()
            && record["normalized_action"]["kind"] != "file_read_permission"
        {
            verification::bind_read(db, req, owner, &record)?;
        }
        // Recovery images are private to the change ledger. The caller can
        // address the file by path and revision, never by these handles.
        if matches!(
            self.name.as_str(),
            "write_file" | "edit_file" | "delete_file"
        ) && let Some(receipt) = result.as_object_mut()
        {
            receipt.remove("before_artifact_id");
            receipt.remove("after_artifact_id");
        }
        Ok(Some(Observation {
            name: self.name,
            value: result,
            failed: matches!(state, effects::Outcome::Failed),
        }))
    }
}

impl Journal for Live {
    fn authority(&self) -> io::Result<Authority> {
        let owner = self.owner.clone();
        let op = self.operation.clone();
        let req = call(&self.store, "checkEffectBoundary");
        self.handle
            .block_on(
                self.store
                    .read(move |db| effects::authority(db, &req, &owner, &op)),
            )
            .map_err(io::Error::other)
    }

    fn changing(
        &self,
        change: &native::Change,
        before: Option<&[u8]>,
        after: Option<&[u8]>,
    ) -> io::Result<()> {
        self.save_intent(change, before, after)
            .map_err(io::Error::other)
    }

    fn launching(&self, record: &native::LaunchRecord) -> io::Result<()> {
        self.record_launch(record)
    }
}
