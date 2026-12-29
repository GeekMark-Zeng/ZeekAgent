use super::*;
use execution::AttemptSpec;
use zeekagent_tools::Request;

pub(super) struct Observation {
    pub name: String,
    pub value: Value,
    pub failed: bool,
}

impl Observation {
    pub fn success(name: &str, value: Value) -> Self {
        Self {
            name: name.into(),
            value,
            failed: false,
        }
    }
    pub fn error(name: &str, reason: &str) -> Self {
        Self {
            name: name.into(),
            value: json!({"error":reason}),
            failed: true,
        }
    }

    fn superseded(proposal: &ToolCall) -> Self {
        Self {
            name: "superseded".into(),
            value: json!({
                "error":"A newer user input superseded this proposal. No action was taken.",
                "tool_call_id":proposal.call_id
            }),
            failed: true,
        }
    }
}

impl Runs {
    pub(super) async fn access(&self, frame: &Frame) -> Result<(Access, bool)> {
        let owner = frame.owner.clone();
        let req = call(&self.store, "checkToolAccess");
        let pending = (frame.cursor.step() == Step::Tools)
            .then(|| (frame.invocation.clone(), frame.cursor.tool_key()));
        let local = owner.configuration["execution_mode"] == "trusted_local";
        let parent = frame.invocation.clone();
        let issued = frame.issued.as_ref().map(|(key, _)| key.clone());
        let browser =
            local && zeekagent_tools::registered("run_browser") && self.browser.available().is_ok();
        #[cfg(windows)]
        let (command, python, local_programs) = if local && owner.workspace_id.is_some() {
            let programs = self.programs().await?;
            (
                self.executable(),
                programs
                    .sandbox
                    .as_ref()
                    .is_some_and(|s| s.programs().any(|name| name == "python")),
                programs
                    .sandbox
                    .as_ref()
                    .map(|sandbox| zeekagent_tools::LocalPrograms {
                        programs: sandbox.programs().map(str::to_owned).collect(),
                        pwsh: owner.configuration["historical_boundary"].is_null()
                            && owner.configuration["replay_preview_id"].is_null()
                            && owner.configuration["harness"]["mode"] != "sim"
                            && sandbox.has_pwsh(),
                    }),
            )
        } else {
            (false, false, None)
        };
        #[cfg(not(windows))]
        let (command, python, local_programs) = (false, false, None);
        self.store
            .read(move |db| {
                let (permission, mut steered) = execution::proposal_access(db, &req, &owner)?;
                if let Some(key) = issued {
                    key.verify(db, &owner, &parent)?;
                }
                if steered && let Some((actor, key)) = &pending {
                    steered = !execution::continuing_proposal(db, &owner, actor, key)?;
                }
                let workspace = cfg!(windows)
                    && owner.workspace_id.is_some()
                    && owner.working_copy_id.is_some();
                let allowed =
                    zeekagent_storage::configuration::allowed_tools(db, &owner.configuration)?;
                let (git, worktree) = effects::repository::access(db, &owner)?;
                let mut extension_tools =
                    zeekagent_storage::configuration::mcp_extensions(db, &owner)?;
                if cfg!(windows)
                    && allowed.contains("run_workflow")
                    && permission >= zeekagent_security::PermissionLevel::WorkspaceFull
                    && let Some(catalog) = owner.configuration["workflow_tools"].as_array()
                {
                    extension_tools
                        .add_workflows(catalog)
                        .map_err(|_| invalid())?;
                }
                let disabled = owner.configuration["harness"]
                    .get("disabled")
                    .cloned()
                    .map(serde_json::from_value)
                    .transpose()
                    .map_err(|_| invalid())?
                    .unwrap_or_default();
                let delegate = cfg!(windows)
                    && owner.configuration["harness"]["mode"] == "standard"
                    && owner.configuration["agent_binding"]["definition"]["delegation"]["enabled"]
                        == true;
                let child_work = delegate
                    && zeekagent_storage::delegations::workflow_tasks_pending(db, &owner, &parent)?;
                Ok((
                    Access {
                        disabled,
                        git,
                        worktree,
                        web: cfg!(windows),
                        search: cfg!(windows) && effects::web::search_enabled(db, &owner)?,
                        extension_tools,
                        allowed_tools: Some(allowed),
                        browser,
                        coordinator: workspace && owner.run["execution_limit"].is_object(),
                        handoffs: workspace
                            && zeekagent_storage::hyper::handoffs::available(db, &owner)?,
                        skills: owner.configuration["available_skills"]
                            .as_array()
                            .is_some_and(|s| !s.is_empty()),
                        memory: permission >= zeekagent_security::PermissionLevel::WorkspaceFull,
                        review: workspace
                            && !zeekagent_storage::verification::self_directed(
                                &owner.configuration,
                            ),
                        delegate,
                        child_work,
                        validation: local && command,
                        local_programs,
                        tool_timeout_seconds: owner.configuration["limits"]["tool_timeout_seconds"]
                            .as_u64(),
                        command: if local {
                            command
                        } else {
                            cfg!(windows) && workspace && owner.run["execution_limit"].is_null()
                        },
                        container: owner.configuration["execution_mode"] == "isolated",
                        python: local && python,
                        single: owner.configuration["harness"]["mode"] == "sim",
                        workspace,
                        external_reads: effects::external::eligible(&owner)
                            && permission >= zeekagent_security::PermissionLevel::WorkspaceFull,
                        can_write: workspace
                            && permission >= zeekagent_security::PermissionLevel::WorkspaceFull,
                        artifact: true,
                    },
                    steered,
                ))
            })
            .await
    }

    /// Preserve one response per proposed call before projecting the next
    /// user message. No operation, approval or verification is issued here.
    pub(super) async fn apply_steering(
        &self,
        mut frame: Frame,
        proposals: Vec<ToolCall>,
    ) -> Result<Option<Frame>> {
        let req = call(&self.store, "supersedeProposals");
        self.store
            .write(move |db| {
                if proposals.is_empty() {
                    journal::boundary(db, &req, &mut frame)?;
                    journal::save(db, &req, &frame)?;
                }
                for proposal in proposals {
                    let result = Observation::superseded(&proposal);
                    let Some(next) = observe(db, &req, frame, &proposal, result)? else {
                        return Ok(None);
                    };
                    frame = next;
                }
                Ok(Some(frame))
            })
            .await
    }

    pub(super) async fn execute_tool(
        &self,
        mut frame: Frame,
        view: Option<&mut WorkingView>,
        access: &Access,
        proposal: ToolCall,
        stop: &Cancellation,
        #[cfg(windows)] background: &mut workspace::Background,
    ) -> Result<Option<Frame>> {
        if stop.cancelled() {
            return Err(invalid());
        }
        if frame.owner.configuration["historical_boundary"]["approval_key"]
            == frame.cursor.tool_key()
        {
            let owner = frame.owner.clone();
            let key = frame.cursor.tool_key();
            let call_data = proposal.clone();
            let req = call(&self.store, "reviewMigratedApproval");
            if self
                .store
                .read(move |db| execution::denied_by_history(db, &req, &owner, &key, &call_data))
                .await?
            {
                let rejection =
                    Observation::error(&proposal.name, "The user rejected this action.");
                return self.observe(frame, proposal, rejection).await;
            }
        }
        let surface = access.tools(&frame.cursor);
        let request = frame.cursor.resolve_tool(&surface, &proposal);
        #[cfg(windows)]
        if background.check()?
            && let Ok(action) = &request
        {
            match action.name.as_str() {
                "get_process" | "stop_process" | "search_tools" => {}
                "write_file" | "edit_file" | "delete_file" | "delete_directory" | "run_shell"
                | "git_commit" | "git_push" | "git_pull" | "start_agent_task" => {
                    let error = Observation::error(
                        &action.name,
                        "An active process is still using this workspace. Wait with get_process before changing files.",
                    );
                    return self.observe(frame, proposal, error).await;
                }
                _ => background.drain().await?,
            }
        }
        #[cfg(windows)]
        if proposal.name.starts_with("mcp_tool_") {
            frame = self.mcp_input_boundary(frame).await?;
        }
        let single = frame.cursor.calls_remaining() == 1 && frame.cursor.tool_key().ends_with("/0");
        let answer = frame.cursor.step() == Step::AwaitAnswer;
        #[cfg(windows)]
        if let Ok(request) = &request
            && crate::tasks::needs_scope(&request.name)
            && let Some(question) = crate::tasks::resolve_scope(
                self,
                &self.store,
                frame.owner.clone(),
                &frame.invocation,
                stop,
            )
            .await?
        {
            let result = Observation::error(&request.name, &question);
            return self.observe(frame, proposal, result).await;
        }
        let result = match request {
            Err(zeekagent_tools::Invalid::Arguments) if proposal.name.starts_with("mcp_tool_") => {
                Observation::error(
                    &proposal.name,
                    "The MCP arguments do not satisfy the frozen schema.",
                )
            }
            Err(e) => {
                let detail = match (&e, proposal.name.as_str()) {
                    (zeekagent_tools::Invalid::Arguments | zeekagent_tools::Invalid::Selector, "read") =>
                        "Use exactly one offered selector. Directory takes limit, file takes line or byte ranges, artifact takes a byte range.".to_owned(),
                    (zeekagent_tools::Invalid::Arguments | zeekagent_tools::Invalid::Selector, "run") =>
                        "Use program and argv. Validation accepts input_paths, not workspace-only fields. Use only an offered target.".to_owned(),
                    _=>e.to_string(),
                };
                let mut result = Observation::error("unavailable", &detail);
                if e != zeekagent_tools::Invalid::Unavailable {
                    result.value["failure_kind"] = json!("invalid_arguments");
                }
                result
            }
            Ok(Request { name, arguments }) => match name.as_str() {
                #[cfg(windows)]
                "run_workflow" => match crate::tasks::workflow_tool(
                    self,
                    &self.store,
                    frame.owner.clone(),
                    &frame.invocation,
                    &frame.cursor.tool_key(),
                    arguments,
                    stop,
                )
                .await?
                {
                    None => return Ok(None),
                    Some(result) if result["error"].is_string() => {
                        Observation::error(&name, result["error"].as_str().ok_or_else(invalid)?)
                    }
                    Some(result) => Observation {
                        name,
                        failed: result["status"] != "succeeded",
                        value: result,
                    },
                },
                #[cfg(windows)]
                operation if zeekagent_tools::MODULE_TOOLS.contains(&operation) => {
                    match crate::tasks::module_tool(
                        self,
                        &self.store,
                        frame.owner.clone(),
                        zeekagent_storage::delegations::Command {
                            parent: &frame.invocation,
                            name: &name,
                            arguments: &arguments,
                            key: &frame.cursor.tool_key(),
                        },
                        stop,
                    )
                    .await
                    {
                        Ok(value) => Observation::success(&name, value),
                        Err(e) if e.status < 500 => Observation::error(&name, &e.message),
                        Err(e) => return Err(e),
                    }
                }
                #[cfg(windows)]
                operation if zeekagent_tools::COORDINATION.contains(&operation) => {
                    match crate::tasks::coordinate(
                        self,
                        &self.store,
                        frame.owner.clone(),
                        zeekagent_storage::delegations::Command {
                            parent: &frame.invocation,
                            name: &name,
                            arguments: &arguments,
                            key: &frame.cursor.tool_key(),
                        },
                        stop,
                    )
                    .await
                    {
                        Ok(response) if response["error"].is_string() => {
                            Observation::error(&name, response["error"].as_str().unwrap())
                        }
                        Ok(response) => Observation::success(&name, response),
                        Err(error) if error.status < 500 => {
                            Observation::error(&name, &error.message)
                        }
                        Err(error) => return Err(error),
                    }
                }
                "search_tools" => match surface.search(&arguments) {
                    Ok((result, load)) => {
                        if let Some(key) = load {
                            frame.cursor.load_next(key);
                        }
                        Observation::success(&name, result)
                    }
                    Err(e) => Observation::error(&name, &e.to_string()),
                },
                "list_handoffs" | "read_handoff" => match zeekagent_storage::hyper::handoffs::tool(
                    &self.store,
                    frame.owner.clone(),
                    &frame.invocation,
                    &name,
                    arguments,
                )
                .await
                {
                    Ok(data) => Observation::success(&name, data),
                    Err(e) if e.status < 500 => Observation::error(&name, &e.message),
                    Err(e) => return Err(e),
                },
                "report_to_coordinator" | "remember_memory" | "use_skill" => {
                    let owner = frame.owner.clone();
                    let actor = frame.invocation.clone();
                    let key = frame.cursor.tool_key();
                    let tag = name.clone();
                    let req = call(&self.store, "resolveSessionTool");
                    let result = self
                        .store
                        .write(move |db| {
                            if execution::proposal_access(db, &req, &owner)?.1 {
                                return Err(Error::new(
                                    409,
                                    "dependency_conflict",
                                    "A newer user input superseded this proposal.",
                                ));
                            }
                            match tag.as_str() {
                                "report_to_coordinator" => zeekagent_storage::hyper::submit_report(
                                    db, &req, &owner, &actor, &key, &arguments,
                                ),
                                "remember_memory" => zeekagent_storage::memory::remember(
                                    db, &req, &owner, &actor, &key, &arguments,
                                ),
                                "use_skill" => zeekagent_storage::configuration::use_skill(
                                    db,
                                    &owner,
                                    arguments["name"].as_str().ok_or_else(invalid)?,
                                ),
                                _ => Err(invalid()),
                            }
                        })
                        .await;
                    match result {
                        Ok(data) => Observation::success(&name, data),
                        Err(error) if (400..500).contains(&error.status) => {
                            Observation::error(&name, &error.message)
                        }
                        Err(error) => return Err(error),
                    }
                }
                "manage_context" => {
                    let view = view.ok_or_else(invalid)?;
                    match view.view.manage(arguments, single) {
                        Ok(result) => {
                            frame.cursor.context = view.view.state().clone();
                            Observation::success(&name, result)
                        }
                        Err(e) => Observation::error(&name, &e.to_string()),
                    }
                }
                "ask_user" if answer => Observation::success(&name, json!({"answered":true})),
                "ask_user" if single => {
                    let req = call(&self.store, "askUser");
                    let prompt = arguments["prompt"].as_str().ok_or_else(invalid)?.to_owned();
                    // Suggestions are examples, so a typed answer remains valid. A
                    // question cannot introduce new attachments or tool bindings.
                    let options = arguments["options"]
                        .as_array()
                        .map(Vec::as_slice)
                        .unwrap_or_default();
                    let schema = json!({
                        "type":"object","required":["content_blocks"],
                        "properties":{
                            "attachments":{"type":"array","maxItems":0},
                            "mentioned_agents":{"type":"array","maxItems":0},
                            "selected_skill_ids":{"type":"array","maxItems":0},
                            "content_blocks":{
                                "type":"array","minItems":1,"maxItems":1,
                                "items":{
                                    "type":"object","required":["type","text"],
                                    "properties":{
                                        "type":{"const":"text"},
                                        "text":{"type":"string","minLength":1,"maxLength":16384,"examples":options},
                                    },
                                },
                            },
                        },
                    });
                    return self
                        .store
                        .write(move |db| {
                            if execution::proposal_access(db, &req, &frame.owner)?.1 {
                                let result = Observation::superseded(&proposal);
                                return observe(db, &req, frame, &proposal, result);
                            }
                            frame
                                .cursor
                                .wait_for_user(&proposal)
                                .map_err(|_| invalid())?;
                            journal::save(db, &req, &frame)?;
                            execution::apply(
                                db,
                                &req,
                                &frame.owner,
                                Action::Ask {
                                    prompt,
                                    input_schema: schema,
                                    reason: "The assistant needs your input.".into(),
                                },
                            )?;
                            Ok(None)
                        })
                        .await;
                }
                "ask_user" => Observation::error(&name, "Ask a question in its own model turn."),
                #[cfg(windows)]
                "submit_verification" if single => {
                    match crate::review::review(
                        self,
                        &self.store,
                        frame.owner.clone(),
                        &frame.cursor,
                        stop,
                        Some(arguments),
                    )
                    .await
                    {
                        Ok(crate::review::Review::NotSelected) => {
                            Observation::success(&name, json!({"action":"not_required"}))
                        }
                        Ok(crate::review::Review::EntryIncomplete(gap, entry)) => {
                            let note = frame
                                .cursor
                                .return_for_checks(gap, Some(&proposal), entry)
                                .map_err(|_| invalid())?;
                            Observation::success(
                                &name,
                                json!({"action":"entry_incomplete","guidance":note}),
                            )
                        }
                        Ok(crate::review::Review::Decided(decision)) => {
                            let owner = frame.owner.clone();
                            let report = self
                                .store
                                .read(move |db| {
                                    zeekagent_storage::verification::checkpoint(db, &owner.run_id)
                                })
                                .await?;
                            Observation::success(
                                &name,
                                json!({"action":decision.next,"result":report["reports"]["acceptance"]["report"]}),
                            )
                        }
                        Err(error) if error.status == 422 => {
                            Observation::error(&name, &error.message)
                        }
                        Err(error) if error.code == "dependency_conflict" => {
                            let run = frame.owner.run_id.clone();
                            if !self
                                .store
                                .read(move |db| {
                                    Ok(db.prepare_cached(
                                "SELECT 1 FROM zeek_run_inputs WHERE run_id=? AND status='pending'"
                            )?.exists([run])?)
                                })
                                .await?
                            {
                                return Err(error);
                            }
                            Observation::error(&name, "A later user input superseded this review.")
                        }
                        Err(error) => return Err(error),
                    }
                }
                "submit_verification" => {
                    Observation::error(&name, "Submit a verification report in a separate turn.")
                }
                "get_process" | "stop_process" => {
                    self.process_result(
                        frame.owner.clone(),
                        &frame.invocation,
                        &name,
                        &arguments,
                        stop,
                    )
                    .await?
                }
                "read_artifact" => {
                    self.artifact(&frame.owner, &frame.invocation, &arguments)
                        .await?
                }
                #[cfg(windows)]
                dynamic if dynamic.starts_with("mcp_tool_") => {
                    return self
                        .mcp_tool(frame, proposal, Request { name, arguments }, stop)
                        .await;
                }
                #[cfg(windows)]
                "list_directory" | "read_file" | "search_files" | "search_content"
                | "git_status" | "git_log" | "git_diff" | "git_commit" | "git_pull"
                | "git_push" | "write_file" | "edit_file" | "delete_file" | "delete_directory"
                | "run_validation" | "run_shell" | "run_browser" | "web_fetch" | "web_search" => {
                    return self
                        .workspace(
                            frame,
                            proposal,
                            Request { name, arguments },
                            stop,
                            background,
                        )
                        .await;
                }
                _ => return Err(invalid()),
            },
        };
        self.observe(frame, proposal, result).await
    }

    pub(super) async fn process_result(
        &self,
        owner: Arc<Lease>,
        invocation: &str,
        name: &str,
        args: &Value,
        stop: &Cancellation,
    ) -> Result<Observation> {
        match effects::process_tool(&self.store, owner, invocation, name, args, stop).await {
            Ok(value) => {
                // An in-process decision does not pass through HTTP control notifications.
                if name == "stop_process" {
                    self.process_controls.send_replace(());
                }
                Ok(Observation::success(name, value))
            }
            Err(e) if matches!(e.status, 403 | 404 | 409 | 412 | 422) => Ok(Observation::error(
                name,
                "The process is unavailable to this invocation.",
            )),
            Err(e) => Err(e),
        }
    }

    pub(super) async fn artifact(
        &self,
        owner: &Arc<Lease>,
        invocation: &str,
        args: &Value,
    ) -> Result<Observation> {
        use base64::{Engine, engine::general_purpose::STANDARD};
        let artifact = args["artifact_id"].as_str().ok_or_else(invalid)?;
        let (meta, bytes) = match zeekagent_storage::delegations::read_artifact(
            &self.store,
            owner,
            invocation,
            artifact,
        )
        .await
        {
            Ok(result) => result,
            Err(e) if matches!(e.status, 403 | 404) => {
                return Ok(Observation::error(
                    "read_artifact",
                    "The artifact is unavailable in this assignment.",
                ));
            }
            Err(e) => return Err(e),
        };
        let offset = args["offset"].as_u64().unwrap_or(0) as usize;
        if offset > bytes.len() {
            return Ok(Observation::error(
                "read_artifact",
                "The offset exceeds the artifact length.",
            ));
        }
        if meta["media_type"]
            .as_str()
            .is_some_and(|media| media.starts_with("image/"))
        {
            let paged = offset != 0 || args.get("max_bytes").is_some();
            let end = if paged {
                bytes.len().min(
                    offset.saturating_add(args["max_bytes"].as_u64().unwrap_or(32768) as usize),
                )
            } else {
                bytes.len()
            };
            return Ok(Observation::success(
                "read_artifact",
                json!({
                    "artifact_id":artifact,"digest":meta["digest"],"media_type":meta["media_type"],
                    "offset":offset,"byte_length":bytes.len(),"next_offset":(end<bytes.len()).then_some(end),"encoding":"image_reference",
                    "notice":"Use the attached picture when present. A reference alone cannot establish visual content."
                }),
            ));
        }
        let mut end = bytes
            .len()
            .min(offset.saturating_add(args["max_bytes"].as_u64().unwrap_or(32768) as usize));
        let (content, encoding) = match std::str::from_utf8(&bytes) {
            Ok(text) if text.is_char_boundary(offset) => {
                while !text.is_char_boundary(end) {
                    end -= 1;
                }
                if offset == end && offset != bytes.len() {
                    return Ok(Observation::error(
                        "read_artifact",
                        "Use a larger byte range.",
                    ));
                }
                (text[offset..end].to_owned(), "utf-8")
            }
            _ => (STANDARD.encode(&bytes[offset..end]), "base64"),
        };
        Ok(Observation::success(
            "read_artifact",
            json!({"artifact_id":artifact,"digest":meta["digest"],
            "offset":offset,"byte_length":bytes.len(),"next_offset":(end<bytes.len()).then_some(end),
            "content":content,"encoding":encoding}),
        ))
    }

    pub(super) async fn observe(
        &self,
        frame: Frame,
        proposal: ToolCall,
        result: Observation,
    ) -> Result<Option<Frame>> {
        let req = call(&self.store, "publishToolResult");
        self.store
            .write(move |db| observe(db, &req, frame, &proposal, result))
            .await
    }
}

pub(super) fn observe(
    db: &Connection,
    req: &Call,
    frame: Frame,
    proposal: &ToolCall,
    result: Observation,
) -> Result<Option<Frame>> {
    let mut spec = AttemptSpec::tool(&frame.invocation, &frame.cursor.tool_key());
    // A redirected request can already have a closed dispatch
    // attempt. Its local message must not emit a second verdict.
    if !result.value["operation_id"].is_string() {
        spec = spec.for_call(&proposal.call_id, &proposal.name);
    }
    let registration = execution::begin_attempt(db, req, &frame.owner, &spec)?;
    if !registration.created {
        return Err(Error::outstanding());
    }
    publish(
        db,
        req,
        frame,
        proposal,
        id(&registration.snapshot)?,
        result,
    )
}

pub(super) fn finish(
    db: &Connection,
    req: &Call,
    owner: &Lease,
    attempt: &str,
    result: &Observation,
) -> Result<()> {
    let diagnostic = result.failed.then(|| {
        json!({"code":"tool_failed","severity":"error","details":{},
        "message":result.value["error"].as_str().unwrap_or("The tool did not complete.")})
    });
    execution::finish_attempt(
        db,
        req,
        owner,
        attempt,
        if result.failed { "failed" } else { "succeeded" },
        None,
        diagnostic,
    )?;
    Ok(())
}

pub(super) fn publish(
    db: &Connection,
    req: &Call,
    frame: Frame,
    proposal: &ToolCall,
    attempt: &str,
    result: Observation,
) -> Result<Option<Frame>> {
    record_result(db, req, frame, proposal, attempt, result, false)
}

#[cfg(windows)]
pub(super) fn publish_start(
    db: &Connection,
    req: &Call,
    frame: Frame,
    proposal: &ToolCall,
    attempt: &str,
    value: Value,
) -> Result<Option<Frame>> {
    record_result(
        db,
        req,
        frame,
        proposal,
        attempt,
        Observation::success("run_shell", value),
        true,
    )
}

// The ledger keeps the original receipt. Only the no-progress detector ignores
// per-attempt identities. Never merge changed inputs, outputs or permissions.
fn failure_digest(db: &Connection, owner: &Lease, result: &Observation) -> Result<String> {
    let revision = execution::permission_revision(db, &owner.session_id)?;
    let mut signature = result.value.clone();
    if signature["operation_id"].is_string()
        && let Some(object) = signature.as_object_mut()
    {
        object.remove("operation_id");
        if result.name == "run_validation"
            && object.get("manifest_digest").is_some_and(Value::is_string)
        {
            for key in [
                "process_id",
                "elapsed_ms",
                "before_snapshot_id",
                "after_snapshot_id",
                "stdout_artifact_id",
                "stderr_artifact_id",
                "launch_refs",
            ] {
                object.remove(key);
            }
        }
    }
    effects::digest(&json!([
        owner.generation,
        owner.working_copy_id,
        revision,
        signature
    ]))
}

fn record_result(
    db: &Connection,
    req: &Call,
    mut frame: Frame,
    proposal: &ToolCall,
    attempt: &str,
    result: Observation,
    starting: bool,
) -> Result<Option<Frame>> {
    let hash = if result.failed {
        failure_digest(db, &frame.owner, &result)?
    } else {
        // Successful settlements clear the streak without comparing payloads.
        "success".to_owned()
    };
    let is_answer = frame.cursor.step() == Step::AwaitAnswer;
    if !zeekagent_storage::verification::self_directed(&frame.owner.configuration)
        && matches!(
            result.name.as_str(),
            "read_file" | "search_content" | "search_files"
        )
        && !result.failed
        && !effects::external::conversation_read(
            db,
            &frame.owner,
            &frame.invocation,
            &result.name,
            &result.value,
        )?
    {
        frame.cursor.observed = true;
    }
    let transition = frame
        .cursor
        .settled(proposal, &result.name, result.failed, &hash)
        .map_err(|_| invalid())?;
    if !starting {
        finish(db, req, &frame.owner, attempt, &result)?;
    }
    if !starting && journal::cancelling(db, &frame.owner)? {
        execution::finish_invocation(
            db,
            req,
            &frame.owner,
            &frame.invocation,
            "cancelled",
            None,
            None,
        )?;
        execution::apply(
            db,
            req,
            &frame.owner,
            Action::Finish {
                outcome: Outcome::Cancelled,
                reason: None,
            },
        )?;
        return Ok(None);
    }
    let browser = result.name == "run_browser"
        && result.value["process_id"].is_string()
        && result.value["report_artifact_id"].is_string()
        && result.value["report"].is_object();
    let mut data = json!({
        "failed":result.failed, "tool":result.name, "operation_id":result.value["operation_id"],
        "status":if starting {"starting"}else if result.failed {"error"}else{"success"},
        "native_tool_result":browser
    });
    if result.failed
        && result.name == "unavailable"
        && result.value["failure_kind"] == "invalid_arguments"
    {
        data["native_invalid_tool_call"] = json!(true);
    }
    execution::publish_message(
        db,
        req,
        &frame.owner,
        attempt,
        "tool",
        vec![json!({
            "type":"tool_result","tool_call_id":proposal.call_id,"tool_name":proposal.name,"text":result.value.to_string(),
            "data":data
        })],
    )?;
    if frame.cursor.calls_remaining() == 0 {
        let applied = journal::boundary(db, req, &mut frame)?;
        if is_answer && !applied {
            return Err(invalid());
        }
    }
    journal::save(db, req, &frame)?;
    if transition == Transition::RepeatedFailure {
        execution::apply(
            db,
            req,
            &frame.owner,
            Action::Pause {
                reason: "The same operation failed repeatedly. Review the most recent result."
                    .into(),
            },
        )?;
        return Ok(None);
    }
    Ok(Some(frame))
}
