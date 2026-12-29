//! Reuse the main execution broker while confining inspection to its
//! independent, read-only invocation and its own issued model calls.
use super::*;
use crate::review::{ReviewHost, Scope};
use std::collections::BTreeSet;
use zeekagent_model_api::{Message, ModelRequest, ModelResponse};
use zeekagent_storage::context::Activity;
use zeekagent_tools::{Mode, Surface};

impl ReviewHost for Runs {
    fn suite_validation(&self) -> bool {
        self.programs
            .get()
            .and_then(|p| p.sandbox.as_ref())
            .is_some_and(|sandbox| {
                sandbox
                    .programs()
                    .any(|name| matches!(name, "node" | "python"))
            })
    }

    fn tools(&self, lease: &Lease) -> BTreeSet<String> {
        let permitted = &lease.configuration["agent_binding"]["effective_tools"];
        let mut names = BTreeSet::new();
        for name in [
            "list_directory",
            "read_file",
            "search_content",
            "search_files",
            "read_artifact",
            "run_validation",
            "run_browser",
        ] {
            if !self.local_tool(lease, name) {
                continue;
            }
            if permitted
                .as_array()
                .is_some_and(|items| items.contains(&json!(name)))
            {
                names.insert(name.to_string());
            }
        }
        names
    }

    async fn snapshot(&self, lease: Arc<Lease>) -> Result<Scope> {
        Ok(self
            .capture(
                lease,
                inputs::Stage::Current,
                None,
                false,
                &Cancellation::new(),
            )
            .await?
            .scope)
    }

    async fn generate(
        &self,
        owner: Arc<Lease>,
        invocation: &str,
        request: &ModelRequest,
        key: &str,
        cancel: &Cancellation,
    ) -> Result<ModelResponse> {
        self.actor_model(
            owner,
            invocation,
            request,
            key,
            Activity::Verification,
            cancel,
        )
        .await
    }

    async fn inspect(
        &self,
        owner: Arc<Lease>,
        invocation: &str,
        tool: &ToolCall,
        key: &str,
        cancel: &Cancellation,
    ) -> Result<Value> {
        let available = self.tools(&owner);
        let surface = Surface::new(Mode::Standard, available.clone(), available);
        let Ok(request) = surface.resolve(tool) else {
            return Ok(json!({"error":"The current read-only scope forbids that operation."}));
        };
        let actor = invocation.to_string();
        let lease = owner.clone();
        let req = call(&self.store, "confirmReviewActor");
        self.store
            .read(move |db| {
                execution::validate_lease(db, &req, &lease)?;
                let row = execution::get_invocation(db, &actor)?;
                if row["run_id"] != lease.run_id
                    || row["generation"] != lease.generation
                    || row["kind"] != "command_check"
                    || row["status"] != "running"
                {
                    return Err(invalid());
                }
                Ok(())
            })
            .await?;
        self.actor_action(owner, invocation, request, key, true, cancel)
            .await
    }
}

impl Runs {
    pub(in crate::runtime) async fn actor_model(
        &self,
        owner: Arc<Lease>,
        invocation: &str,
        request: &ModelRequest,
        key: &str,
        activity: Activity,
        cancel: &Cancellation,
    ) -> Result<ModelResponse> {
        // A scope resolver sees trusted user constraints only. It must never
        // give a pending workspace write credit for reading a newer rule.
        let instructions = if matches!(activity, Activity::Intent) {
            Default::default()
        } else {
            self.instructions(
                owner.clone(),
                invocation,
                std::iter::once(request.messages.as_slice()),
            )
            .await?
        };
        let mut request = std::borrow::Cow::Borrowed(request);
        if let Some(prompt) = instructions.prompt {
            if let Some(Message::System(system)) = request.to_mut().messages.first_mut() {
                system.push('\n');
                system.push_str(&prompt);
            } else {
                request.to_mut().messages.insert(0, Message::System(prompt));
            }
        }
        let turns = request
            .messages
            .iter()
            .filter_map(|message| match message {
                Message::Assistant { calls, .. } => Some(calls.clone()),
                _ => None,
            })
            .collect::<Vec<_>>();
        let (mut request, mut projection) =
            context::actor_view(&self.store, owner.clone(), invocation, request.into_owned())
                .await?;
        if matches!(activity, Activity::Verification)
            && zeekagent_runtime::AdviceCache::review_candidate(&request)
        {
            (request, projection) = tokio::task::spawn_blocking(move || {
                zeekagent_runtime::AdviceCache::review(&mut request, &mut projection);
                (request, projection)
            })
            .await
            .map_err(|_| Error::unavailable())?;
        }
        let (projected, image_grants) = inference::run::project_tool_images(
            &self.store,
            &owner,
            invocation,
            &request,
            None,
            Some(projection.estimated_input),
        )
        .await?;
        let request = projected.as_ref();
        let _slot = self
            .models
            .acquire()
            .await
            .map_err(|_| Error::unavailable())?;
        if cancel.cancelled() {
            return Err(invalid());
        }
        let actor = invocation.to_string();
        let req = call(&self.store, "admitChildModel");
        let observed = zeekagent_storage::context::Capture::new(request)?
            .with_activity(activity)
            .with_working(projection.stats)
            .with_instructions(instructions.sources);
        let record = key.to_owned();
        let (prepared, continuations) = self
            .store
            .write(move |db| {
                delegations::verify_model(db, &owner, &actor)?;
                let prior = context::actor_continuations(
                    db,
                    &req,
                    &owner,
                    &actor,
                    &turns,
                    &projection.retained,
                )?;
                let prepared =
                    inference::run::prepare_run(db, &req, owner.clone(), &actor, &record)?
                        .with_tool_images(db, image_grants)?;
                observed.record(
                    db,
                    &req,
                    &owner,
                    &actor,
                    prepared.attempt_id(),
                    prepared.model(),
                )?;
                Ok((prepared, prior))
            })
            .await?;
        let selected = continuations.iter().collect::<Vec<_>>();
        let pending = prepared
            .generate(self.store.clone(), request, &selected, None, cancel)
            .await;
        let req = call(&self.store, "confirmChildModel");
        let reply = self.store.write(move |db| pending.settle(db, &req)).await?;
        match reply {
            inference::run::Reply::Completed(answer) => Ok(*answer),
            inference::run::Reply::Failed {
                uncertain: true, ..
            } => Err(Error::outstanding()),
            inference::run::Reply::Failed { diagnostic, .. }
                if diagnostic["code"] == "permission_denied" =>
            {
                Err(denied(
                    "The model's execution authority changed during the request.",
                ))
            }
            inference::run::Reply::Failed { .. } => Err(Error::new(
                422,
                "model_failed",
                "The child model did not complete its response.",
            )),
        }
    }

    pub(in crate::runtime) async fn actor_action(
        &self,
        owner: Arc<Lease>,
        invocation: &str,
        request: Request,
        key: &str,
        read_only: bool,
        cancel: &Cancellation,
    ) -> Result<Value> {
        if cancel.cancelled() {
            return Err(invalid());
        }
        if matches!(request.name.as_str(), "get_process" | "stop_process") {
            return Ok(self
                .process_result(owner, invocation, &request.name, &request.arguments, cancel)
                .await?
                .value);
        }
        if request.name == "read_artifact" {
            return Ok(self
                .artifact(&owner, invocation, &request.arguments)
                .await?
                .value);
        }
        let job = Job {
            owner: owner.clone(),
            invocation: invocation.into(),
            key: key.into(),
            public_call: None,
            suite_source: None,
            read_only,
        };
        match self.dispatch(job, request, cancel).await? {
            Progress::Skip(result) => Ok(result.value),
            Progress::Pending | Progress::Background(_) => Err(invalid()),
            Progress::Finished(receipt) => {
                let req = call(&self.store, "confirmChildAction");
                let settled = self
                    .store
                    .write(move |db| {
                        let attempt = receipt.attempt.clone();
                        let Some(mut outcome) = receipt.settle(db, &req, &owner)? else {
                            return Ok(None);
                        };
                        let (status, error) = if outcome.failed {
                            if outcome.value["error"].is_null() {
                                outcome.value["error"] =
                                    json!("The verification action did not succeed.");
                            }
                            (
                                "failed",
                                Some(
                                    json!({"code":"tool_failed","message":outcome.value["error"]}),
                                ),
                            )
                        } else {
                            ("succeeded", None)
                        };
                        execution::finish_attempt(db, &req, &owner, &attempt, status, None, error)?;
                        Ok(Some(outcome.value))
                    })
                    .await?;
                settled.ok_or_else(Error::outstanding)
            }
        }
    }
}
