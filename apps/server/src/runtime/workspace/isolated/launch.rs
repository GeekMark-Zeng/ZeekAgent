use super::*;
use containers::{CommandExit, ExitReason, Inputs, Plan, WorkspaceOutput};
use publish::container::{self, Seal};

pub(super) struct Launch {
    pub(super) plan: Plan,
    pub(super) inputs: Inputs,
    pub(super) seal: Seal,
    pub(super) access: Arc<transport::Bridge>,
    pub(super) native: Value,
    pub(super) snapshot: String,
}

pub(super) struct Receipt {
    pub(super) seal: Seal,
    pub(super) started: Instant,
    pub(super) launch: Value,
    pub(super) snapshot: String,
}

impl Runs {
    pub(super) async fn bind_launch(
        &self,
        live: &Live,
        command: &Command,
        permit: effects::Admitted,
        cancel: &Cancellation,
    ) -> Result<Launch> {
        let bound = &command.bound;
        permit
            .grant
            .check_proposal(&bound.proposal)
            .map_err(|_| invalid())?;
        let binding = permit.grant.binding().clone();
        let plan = bound.plan(&live.owner, &live.operation)?;
        let before = self
            .capture(
                live.owner.clone(),
                inputs::Stage::Before(live.operation.clone()),
                None,
                false,
                cancel,
            )
            .await?;
        if bound.context["manifest_digest"] != before.files.digest() {
            return Err(denied("The workspace changed before command launch."));
        }
        let inputs: Inputs =
            serde_json::from_value(serde_json::to_value(before.files.manifest())?)?;
        bound
            .limits
            .validate(&plan, &inputs)
            .map_err(|_| unavailable())?;
        let seal = container::seal(live, &before).await?;
        let identity = &plan.identity;
        let launch = json!({
            "workspace_id":binding.workspace_id, "session_id":binding.session_id,
            "run_id":binding.run_id, "operation_id":binding.operation_id,
            "database_generation":binding.database_generation,"run_generation":binding.run_generation,
            "permission_revision":binding.permission_revision, "action_fingerprint":bound.proposal.fingerprint,
            "input_digest":before.files.digest(),
            "container":{"image":identity.image, "owner":identity.owner, "operation":identity.operation,
            "environment":identity.environment}
        });
        let access = Arc::new(transport::Bridge {
            live: live.clone(),
            files: before.files,
            binding,
            targets: plan.targets.clone(),
        });
        let current = live.clone();
        let req = call(&self.store, "launchContainerCommand");
        let proposal = bound.proposal.clone();
        let native = self
            .store
            .write(move |db| {
                let auth = transport::authorized(db, &req, &current)?;
                permit
                    .grant
                    .consume(&auth, &proposal)
                    .map_err(|_| denied("Command permission changed."))?;
                processes::launch(
                    db,
                    &req,
                    &current.owner,
                    &current.operation,
                    &current.process,
                    &launch,
                )?;
                Ok(launch)
            })
            .await?;
        Ok(Launch {
            native,
            access,
            plan,
            inputs,
            seal,
            snapshot: before.id,
        })
    }

    pub(super) async fn record_container(
        &self,
        live: Live,
        pending: Receipt,
        exit: CommandExit,
        cancel: &Cancellation,
    ) -> Result<ResultKind> {
        let Receipt {
            seal,
            launch,
            started,
            snapshot,
        } = pending;
        let current = live.clone();
        let (finished, workspace) = tokio::task::spawn_blocking(move || {
            current.container_streams(exit, launch, started, snapshot)
        })
        .await
        .map_err(|_| invalid())??;
        let req = call(&self.store, "recordContainerExit");
        let current = live.clone();
        let ((mut state, mut result, streams), allowed) = self
            .store
            .write(move |db| {
                let allowed = transport::authorized(db, &req, &current).is_ok();
                Ok((
                    finished.persist(db, &req, &current.owner, &current.operation, allowed)?,
                    allowed,
                ))
            })
            .await?;
        if let Some(output) = workspace.filter(|_| allowed) {
            let stop = StopToken::default();
            let work = container::publish(&live, seal, output.files, output.directories, &stop);
            tokio::pin!(work);
            let (status, changes) = tokio::select! {
                biased;
                _=cancel.wait()=>{stop.cancel();work.await},
                value=&mut work=>value,
            }?;
            if matches!(status, Outcome::Succeeded) {
                let after = self
                    .capture(
                        live.owner.clone(),
                        inputs::Stage::After(live.operation.clone()),
                        None,
                        false,
                        &Cancellation::new(),
                    )
                    .await?;
                result["after_snapshot_id"] = json!(after.id);
            } else {
                state = status;
            }
            result
                .as_object_mut()
                .ok_or_else(invalid)?
                .extend(changes.as_object().ok_or_else(invalid)?.clone());
        }
        Ok(ResultKind::Recorded(state, result, streams))
    }
}

impl Live {
    fn container_streams(
        &self,
        exit: CommandExit,
        launch: Value,
        started: Instant,
        snapshot: String,
    ) -> Result<(process::Finished, Option<WorkspaceOutput>)> {
        let complete = exit.reason == ExitReason::Completed;
        let mut result = json!({"process_id":self.process,"termination":exit.reason,"exit_code":exit.code,
            "elapsed_ms":started.elapsed().as_millis().max(1) as u64, "new_process_started":true,
            "manifest_digest":launch["input_digest"],"before_snapshot_id":snapshot});
        let mut receipt = json!({"launch":launch,"exit_code":exit.code,"termination":exit.reason,
            "elapsed_ms":result["elapsed_ms"]});
        if complete {
            let output = exit.workspace.as_ref().ok_or_else(invalid)?;
            receipt["output_manifest_digest"] =
                json!(container::digest(&output.files, &output.directories)?);
        } else {
            result["error"] =
                json!("The isolated command did not complete. No files were published.");
        }
        let outputs = self.streams(
            &mut result,
            complete,
            [("stdout", &exit.stdout), ("stderr", &exit.stderr)],
        )?;
        Ok((
            process::Finished {
                result,
                receipt,
                outputs,
            },
            if complete { exit.workspace } else { None },
        ))
    }
}
