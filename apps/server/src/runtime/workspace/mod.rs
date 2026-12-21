//! All native file and command work goes through one dispatch path. The
//! database writer holds no filesystem handles and never waits for a child.
mod files;

use super::{tools::Observation, *};
use effects::{Admission, Dispatch, Owner};
use std::{io, sync::Arc};
use tokio::runtime::Handle;
use zeekagent_processes::{
    self as native, Authority, Executor, FileScope, Journal, StopToken, Worktree,
};
use zeekagent_storage::{artifacts, execution::CaptureStage, verification};
use zeekagent_tools::Request;

struct Job {
    owner: Arc<Lease>,
    invocation: String,
    key: String,
    read_only: bool,
}

struct Target {
    tree: Worktree,
    config: execution::CopyTarget,
}

struct Live {
    handle: Handle,
    store: Arc<Store>,
    owner: Arc<Lease>,
    operation: String,
}

struct Prepared {
    plan: native::Prepared,
    request: Request,
    context: Value,
    target: Value,
    revision: u64,
}

enum ResultKind {
    Body(Value),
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

impl Job {
    async fn target(&self, store: &Store) -> Result<Target> {
        let owner = self.owner.clone();
        let req = call(store, "prepareWorkspaceAction");
        let config = store
            .read(move |db| {
                execution::capture_target(db, &req, Owner::Run(&owner), CaptureStage::Current)
            })
            .await?;
        let tree = Worktree {
            workspace_id: config.workspace_id.clone(),
            root: config.root_path.clone(),
            identity: serde_json::from_value(config.root_identity.clone())?,
            denied: crate::copies::protected(store)?,
            scope: scope(&self.owner)?,
        };
        Ok(Target { tree, config })
    }
}

fn scope(owner: &Lease) -> Result<FileScope> {
    if !owner.run["execution_limit"].is_null() {
        return Err(denied(
            "The delegated mandate requires its own verified file scope.",
        ));
    }
    Ok(FileScope::default())
}

impl Runs {
    pub(super) async fn workspace(
        &self,
        frame: Frame,
        tool: ToolCall,
        request: Request,
        stop: &Cancellation,
    ) -> Result<Option<Frame>> {
        let job = Job {
            owner: frame.owner.clone(),
            invocation: frame.invocation.clone(),
            key: frame.cursor.tool_key(),
            read_only: false,
        };
        match self.dispatch(job, request, stop).await? {
            Progress::Pending => Ok(None),
            Progress::Skip(value) => self.observe(frame, tool, value).await,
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

    async fn dispatch(
        &self,
        job: Job,
        request: Request,
        cancel: &Cancellation,
    ) -> Result<Progress> {
        let target = job.target(&self.store).await?;
        let name = request.name.clone();
        let context = json!({"mode":job.owner.configuration["execution_mode"],
            "working_copy_id":job.owner.working_copy_id});
        let path = request.arguments["path"].as_str().unwrap_or(".").to_owned();
        let executor = Executor::new(None);
        let plan = tokio::task::spawn_blocking(move || {
            let input = files::translate(&request, &path)?;
            let plan = executor.prepare(&target.tree, input)?;
            let location = json!({"path":path,"workspace_id":target.tree.workspace_id});
            Ok::<_, native::Error>(Prepared {
                plan,
                request,
                context,
                target: location,
                revision: target.config.permission_revision,
            })
        })
        .await
        .map_err(|_| Error::unavailable())?;
        let plan = match plan {
            Ok(plan) => plan,
            Err(error) => return Ok(Progress::Skip(Observation::error(&name, &reason(&error)))),
        };
        let req = call(&self.store, "admitWorkspaceAction");
        let args = files::normalized(&plan.request);
        let owner = job.owner.clone();
        let current = owner.clone();
        let admission = self
            .store
            .write(move |db| {
                let result = effects::admit(
                    db,
                    &req,
                    &current,
                    Dispatch {
                        key: &job.key,
                        invocation: &job.invocation,
                        proposal: plan.plan.action(),
                        arguments: args,
                        target: plan.target,
                        context: plan.context,
                        permission_revision: plan.revision,
                        read_only: job.read_only,
                        reusable: false,
                    },
                )?;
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
        };
        let stopper = StopToken::default();
        if cancel.cancelled() {
            stopper.cancel();
        }
        let signal = stopper.clone();
        let mut work =
            tokio::task::spawn_blocking(move || plan.execute(permit.grant, &signal, &live));
        let output = tokio::select! {
            result=&mut work=>result,
            _=cancel.wait()=>{stopper.cancel();work.await}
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
            Ok(Ok(native::Outcome::Changed(file))) if file.operation_id == operation => {
                ResultKind::Changed
            }
            Ok(Ok(_)) => ResultKind::Unknown,
        };
        Ok(Progress::Finished(Receipt {
            result,
            name,
            operation,
            attempt: permit.attempt_id,
        }))
    }
}

impl Receipt {
    fn settle(self, db: &Connection, req: &Call, owner: &Lease) -> Result<Option<Observation>> {
        let run = Owner::Run(owner);
        let op = &self.operation;
        let allowed = effects::authority(db, req, owner, op).is_ok();
        let (state, mut result) = match self.result {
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
        if allowed && self.name == "read_file" && result["text"].is_string() {
            verification::bind_read(db, req, owner, &record)?;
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

    fn launching(&self, _: &native::LaunchRecord) -> io::Result<()> {
        Err(io::ErrorKind::Unsupported.into())
    }
}
