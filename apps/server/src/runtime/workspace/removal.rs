//! Bind a recursive delete to the precise captured members. The durable
//! before-image outlives every interruption; a partial delete is never retried.
use super::*;

impl Runs {
    pub(super) async fn prepare_removal(
        &self,
        job: &Job,
        target: Target,
        request: Request,
        cancel: &Cancellation,
    ) -> Result<std::result::Result<Prepared, Observation>> {
        let actor = target.actor.as_ref().ok_or_else(invalid)?;
        let path = request.arguments["path"].as_str().ok_or_else(invalid)?;
        if actor.candidate.is_some()
            || job.read_only
            || path == "."
            || !target
                .tree
                .scope
                .writable(path, native::FileEffect::Delete, true)
        {
            return Err(denied(
                "The selected directory is outside the permitted recursive write scope.",
            ));
        }
        let revision = target.config.permission_revision;
        let context = json!({"mode":job.owner.configuration["execution_mode"],"working_copy_id":job.owner.working_copy_id,
            "capture_digest":inputs::capture_digest(&target),"policy_digest":inputs::policy_digest(&target,&job.owner)});
        let mut location = json!({"path":path,"workspace_id":target.config.workspace_id});
        let view = self
            .capture(
                job.owner.clone(),
                inputs::Stage::Current,
                None,
                false,
                cancel,
            )
            .await?;
        if let Some(response) = self
            .instruction_gate(job, &target, &request, Some(view.files.manifest()))
            .await?
        {
            return Ok(Err(response));
        }
        let args = request.arguments.clone();
        let plan = tokio::task::spawn_blocking(move || {
            let path = args["path"].as_str().ok_or(native::Error::FileScope)?;
            target.tree.files()?.prepare_removal(
                path,
                args["expected_digest"].as_str(),
                view.files.manifest(),
            )
        })
        .await
        .map_err(|_| Error::unavailable())?;
        let plan = match plan {
            Ok(plan) => plan,
            Err(e) => return Ok(Err(Observation::error(&request.name, &reason(&e)))),
        };
        location["tree_digest"] = json!(plan.digest());
        location["entries"] = json!(plan.entries());
        Ok(Ok(Prepared {
            request,
            context,
            revision,
            target: location,
            plan: Engine::Directory(Box::new(plan)),
        }))
    }

    pub(super) async fn remove_directory(
        &self,
        live: Live,
        plan: native::PreparedRemoval,
        permit: effects::Admitted,
        cancel: &Cancellation,
    ) -> Result<ResultKind> {
        let before = match self
            .capture(
                live.owner.clone(),
                inputs::Stage::Before(live.operation.clone()),
                None,
                false,
                cancel,
            )
            .await
        {
            Ok(view) => view,
            Err(_) => {
                return Ok(ResultKind::Error(
                    "The directory could not be captured before removal.".into(),
                ));
            }
        };
        if cancel.cancelled() {
            return Ok(ResultKind::Error("Directory removal was cancelled.".into()));
        }
        let mut summary = json!({"path":permit.operation["target"]["path"],"tree_digest":plan.digest(),
            "removed_entries":plan.entries(),"status":"deleted","before_snapshot_id":before.id});
        let active = live.clone();
        let stop = StopToken::default();
        let signal = stop.clone();
        let mut worker = tokio::task::spawn_blocking(move || {
            plan.apply(permit.grant, before.files.manifest(), &signal, || {
                active.authority()
            })
        });
        let timeout = live.owner.configuration["limits"]["tool_timeout_seconds"]
            .as_u64()
            .unwrap_or(30);
        let result = tokio::select! {
            result=&mut worker=>result,
            _=cancel.wait()=>{stop.cancel();worker.await},
            _=tokio::time::sleep(std::time::Duration::from_secs(timeout))=>{stop.cancel();worker.await}
        };
        match result {
            Ok(Ok(())) => {
                let after = self
                    .capture(
                        live.owner,
                        inputs::Stage::After(live.operation),
                        None,
                        false,
                        cancel,
                    )
                    .await?;
                summary["after_snapshot_id"] = json!(after.id);
                Ok(ResultKind::Body(summary))
            }
            Ok(Err(native::Error::FileRecoveryRequired)) | Err(_) => Ok(self
                .interrupted_tree(live.owner, live.operation, cancel)
                .await),
            Ok(Err(error)) => Ok(ResultKind::Error(reason(&error))),
        }
    }
}
