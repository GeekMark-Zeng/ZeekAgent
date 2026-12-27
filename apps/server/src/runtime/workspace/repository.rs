//! A model proposes a Git change. It cannot claim direct user instruction,
//! auto-approve a remote, or carry an observed remote HEAD to a new target.
use super::*;
use native::git;
use zeekagent_storage::effects::repository;

pub(super) struct Plan {
    git: git::Prepared,
    manifest: Option<String>,
}

impl Plan {
    pub(super) fn action(&self) -> &native::ProposedAction {
        self.git.action()
    }
}

fn stale() -> Error {
    Error::new(
        422,
        "invalid_request",
        "The Git target or working copy changed. Inspect the repository again.",
    )
}

fn refusal(name: &str) -> Progress {
    Progress::Skip(Observation::error(
        name,
        "The approved remote, authority or branch changed. Review the current Git state.",
    ))
}

impl Runs {
    pub(super) async fn sync_remote(
        &self,
        job: Job,
        request: Request,
        cancel: &Cancellation,
    ) -> Result<Progress> {
        let name = &request.name;
        if job.read_only {
            return Ok(refusal(name));
        }
        let owner = job.owner.clone();
        let lookup = owner.clone();
        let key = job.key.clone();
        let actor = job.invocation.clone();
        let tool = name.clone();
        let args = request.arguments.clone();
        let observed = self
            .store
            .read(move |db| repository::observation(db, &lookup, &actor, &key, &tool, &args))
            .await;
        let remote = match observed {
            Ok(Some(value)) => value["result"]["remote_head"]
                .as_str()
                .ok_or_else(invalid)?
                .to_string(),
            Ok(None) => {
                let inquiry = Job {
                    owner: owner.clone(),
                    invocation: job.invocation.clone(),
                    key: repository::probe_key(&job.key),
                    public_call: None,
                    suite_source: None,
                    read_only: false,
                };
                let probe = Request {
                    name: name.clone(),
                    arguments: request.arguments.clone(),
                };
                let step = Box::pin(self.dispatch_one(inquiry, probe, cancel, None)).await?;
                let Progress::Finished(receipt) = step else {
                    return Ok(step);
                };
                if !matches!(receipt.result, ResultKind::Body(_)) {
                    return Ok(Progress::Finished(receipt));
                }
                let req = call(&self.store, "recordGitObservation");
                let result = self
                    .store
                    .write(move |db| {
                        let attempt = receipt.attempt.clone();
                        let Some(out) = receipt.settle(db, &req, &owner)? else {
                            return Ok(None);
                        };
                        let status = if out.failed { "failed" } else { "succeeded" };
                        execution::finish_attempt(db, &req, &owner, &attempt, status, None, None)?;
                        Ok(Some(out))
                    })
                    .await?;
                let Some(out) = result else {
                    return Ok(Progress::Pending);
                };
                if out.failed {
                    return Ok(Progress::Skip(out));
                }
                out.value["remote_head"]
                    .as_str()
                    .ok_or_else(invalid)?
                    .to_string()
            }
            Err(e) if e.status < 500 => return Ok(refusal(name)),
            Err(e) => return Err(e),
        };
        if cancel.cancelled() {
            return Err(invalid());
        }
        Box::pin(self.dispatch_one(job, request, cancel, Some(remote))).await
    }

    pub(super) async fn prepare_git(
        &self,
        job: &Job,
        target: Target,
        request: Request,
        cancel: &Cancellation,
        remote: Option<String>,
    ) -> Result<std::result::Result<Prepared, Observation>> {
        let name = request.name.clone();
        let actor = target.actor.as_ref().ok_or_else(invalid)?;
        let mutation = zeekagent_tools::GIT_PROPOSALS.contains(&name.as_str());
        if mutation
            && (job.read_only
                || actor.candidate.is_some()
                || target.tree.scope != FileScope::default())
        {
            return Err(denied(
                "A reviewed Git change requires access to the entire registered working copy.",
            ));
        }
        let revision = target.config.permission_revision;
        let mut context = json!({"mode":job.owner.configuration["execution_mode"],"working_copy_id":job.owner.working_copy_id,
            "capture_digest":inputs::capture_digest(&target),"policy_digest":inputs::policy_digest(&target,&job.owner),
            "candidate_task_id":actor.candidate});
        // Capture eligible names only. Never infer a commit from a broad git add
        // or an unrelated personal index outside this working copy.
        let mut paths = Vec::new();
        let mut manifest = None;
        if name == "git_commit" {
            let mut eligible = repository::baseline(&self.store, job.owner.clone()).await?;
            let snapshot = self
                .capture(
                    job.owner.clone(),
                    inputs::Stage::Current,
                    None,
                    false,
                    cancel,
                )
                .await?;
            eligible.extend(
                snapshot
                    .files
                    .manifest()
                    .files
                    .iter()
                    .map(|file| file.path.clone()),
            );
            manifest = Some(snapshot.files.digest().to_string());
            context["manifest_digest"] = json!(manifest);
            paths.extend(eligible);
        }
        let selected = name.clone();
        let reserved = self.store.workspace_reservations();
        let review = tokio::task::spawn_blocking(move || {
            let args = &request.arguments;
            let git = match (selected.as_str(), remote) {
                ("git_commit", None) => git::prepare_commit(&target.tree, &reserved, args, &paths),
                ("git_pull" | "git_push", None) => {
                    git::prepare_remote_head(&target.tree, &reserved, &selected, args)
                }
                ("git_pull" | "git_push", Some(head)) => {
                    git::prepare_sync(&target.tree, &reserved, &selected, args, &head)
                }
                (_, None) => git::prepare(&target.tree, &reserved, &selected, args),
                _ => Err(native::Error::FileScope),
            }?;
            Ok::<_, native::Error>((git, request))
        })
        .await
        .map_err(|_| Error::unavailable())?;
        let (git, request) = match review {
            Ok(value) => value,
            Err(err) => return Ok(Err(Observation::error(&name, &reason(&err)))),
        };
        if let Some(expected) = &manifest
            && self
                .capture(
                    job.owner.clone(),
                    inputs::Stage::Current,
                    None,
                    false,
                    cancel,
                )
                .await?
                .files
                .digest()
                != expected
        {
            return Err(stale());
        }
        let target = git.target();
        Ok(Ok(Prepared {
            request,
            context,
            target,
            revision,
            plan: Engine::Git(Box::new(Plan { git, manifest })),
        }))
    }

    pub(super) async fn git_task(
        &self,
        live: Live,
        item: Plan,
        permit: effects::Admitted,
        cancel: &Cancellation,
    ) -> Result<ResultKind> {
        let operation = live.operation.clone();
        let tool = &item.action().tool;
        let before =
            if tool == "git_pull" && permit.operation["target"]["phase"] != "read_remote_head" {
                match self
                    .capture(
                        live.owner.clone(),
                        inputs::Stage::Before(operation.clone()),
                        None,
                        false,
                        cancel,
                    )
                    .await
                {
                    Ok(initial) => Some(initial.id),
                    Err(_) => {
                        return Ok(ResultKind::Error(
                            "The repository could not be captured before checkout.".into(),
                        ));
                    }
                }
            } else {
                None
            };
        if let Some(expected) = item.manifest {
            let Ok(last) = self
                .capture(
                    live.owner.clone(),
                    inputs::Stage::Current,
                    None,
                    false,
                    cancel,
                )
                .await
            else {
                return Ok(ResultKind::Error(
                    "The reviewed commit could not be rechecked.".into(),
                ));
            };
            if last.files.digest() != expected {
                return Ok(ResultKind::Error(stale().message));
            }
        }
        if cancel.cancelled() {
            return Ok(ResultKind::Error("The Git action was cancelled.".into()));
        }
        let stop = StopToken::default();
        let signal = stop.clone();
        let action = live.clone();
        let mut task =
            tokio::task::spawn_blocking(move || item.git.execute(permit.grant, &signal, &action));
        let timeout = live.owner.configuration["limits"]["tool_timeout_seconds"]
            .as_u64()
            .unwrap_or(30)
            .min(120);
        let outcome = tokio::select! {
            result=&mut task=>result,
            _=cancel.wait()=>{stop.cancel();task.await},
            _=tokio::time::sleep(std::time::Duration::from_secs(timeout))=>{stop.cancel();task.await}
        };
        let mut result = match outcome {
            Err(_) | Ok(Err(native::Error::Unknown(_) | native::Error::FileRecoveryRequired)) => {
                return Ok(if before.is_some() {
                    self.interrupted_tree(live.owner, operation, cancel).await
                } else {
                    ResultKind::Unknown
                });
            }
            Ok(Err(error)) => return Ok(ResultKind::Error(reason(&error))),
            Ok(Ok(value)) => value,
        };
        if let Some(initial) = before {
            let after = self
                .capture(
                    live.owner,
                    inputs::Stage::After(operation),
                    None,
                    false,
                    cancel,
                )
                .await?;
            result["before_snapshot_id"] = json!(initial);
            result["after_snapshot_id"] = json!(after.id);
        }
        Ok(ResultKind::Body(result))
    }
}
