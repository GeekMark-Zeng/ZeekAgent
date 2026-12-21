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
}

impl Runs {
    pub(super) async fn access(&self, frame: &Frame) -> Result<Access> {
        let owner = frame.owner.clone();
        let req = call(&self.store, "checkToolAccess");
        let browser =
            zeekagent_tools::registered("run_browser") && self.browser.available().is_ok();
        #[cfg(windows)]
        let command = if owner.workspace_id.is_some() {
            self.programs().await?;
            self.executable()
        } else {
            false
        };
        #[cfg(not(windows))]
        let command = false;
        self.store
            .read(move |db| {
                let permission = execution::effective_permission(db, &req, &owner)?;
                let workspace = cfg!(windows)
                    && owner.workspace_id.is_some()
                    && owner.working_copy_id.is_some();
                Ok(Access {
                    extension_tools: zeekagent_storage::configuration::mcp_extensions(db,&owner)?,
                    allowed_tools: Some(zeekagent_storage::configuration::allowed_tools(
                        db,
                        &owner.configuration,
                    )?),
                    browser,
                    review: workspace,
                    delegate: cfg!(windows) && owner.configuration["agent_binding"]["definition"]["delegation"]["enabled"]==true,
                    validation: command,
                    command,
                    single: owner.configuration["harness"]["mode"] == "sim",
                    workspace,
                    can_write: workspace
                        && permission >= zeekagent_security::PermissionLevel::WorkspaceFull,
                    artifact: true,
                    ..Access::default()
                })
            })
            .await
    }

    pub(super) async fn execute_tool(
        &self,
        mut frame: Frame,
        view: &mut WorkingView,
        access: &Access,
        proposal: ToolCall,
        stop: &Cancellation,
    ) -> Result<Option<Frame>> {
        if stop.cancelled() {
            return Err(invalid());
        }
        let surface = access.tools(&frame.cursor);
        let request = surface.resolve(&proposal);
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
            Err(e) => Observation::error("unavailable", &e.to_string()),
            Ok(Request { name, arguments }) => match name.as_str() {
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
                            frame.cursor.loaded.insert(key);
                        }
                        Observation::success(&name, result)
                    }
                    Err(e) => Observation::error(&name, &e.to_string()),
                },
                "manage_context" => match view.view.manage(arguments, single) {
                    Ok(result) => {
                        frame.cursor.context = view.view.state().clone();
                        Observation::success(&name, result)
                    }
                    Err(e) => Observation::error(&name, &e.to_string()),
                },
                "ask_user" if answer => Observation::success(&name, json!({"answered":true})),
                "ask_user" if single => {
                    frame
                        .cursor
                        .wait_for_user(&proposal)
                        .map_err(|_| invalid())?;
                    let req = call(&self.store, "askUser");
                    let prompt = arguments["prompt"].as_str().ok_or_else(invalid)?.to_owned();
                    let schema = json!({"type":"object","required":["content_blocks"],
                        "properties":{"content_blocks":{"type":"array","minItems":1}}});
                    self.store
                        .write(move |db| {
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
                            Ok(())
                        })
                        .await?;
                    return Ok(None);
                }
                "ask_user" => Observation::error(&name, "Ask a question in its own model turn."),
                #[cfg(windows)]
                "submit_verification" if single => {
                    match crate::review::review(
                        self,
                        &self.store,
                        frame.owner.clone(),
                        &frame.invocation,
                        stop,
                        Some(arguments),
                    )
                    .await
                    {
                        Ok(decision) => {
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
                "read_artifact" => self.artifact(&frame.owner, &arguments).await?,
                #[cfg(windows)]
                dynamic if dynamic.starts_with("mcp_tool_") => {
                    return self
                        .workspace(frame, proposal, Request { name, arguments }, stop)
                        .await;
                }
                #[cfg(windows)]
                "list_directory" | "read_file" | "search_files" | "search_content"
                | "write_file" | "edit_file" | "delete_file" | "run_validation" | "run_shell"
                | "run_browser" => {
                    return self
                        .workspace(frame, proposal, Request { name, arguments }, stop)
                        .await;
                }
                _ => return Err(invalid()),
            },
        };
        self.observe(frame, proposal, result).await
    }

    pub(super) async fn artifact(&self, owner: &Arc<Lease>, args: &Value) -> Result<Observation> {
        use base64::{Engine, engine::general_purpose::STANDARD};
        use zeekagent_storage::artifacts;
        let artifact = args["artifact_id"].as_str().ok_or_else(invalid)?.to_owned();
        let requested = artifact.clone();
        let lease = owner.clone();
        let check = call(&self.store, "readArtifact");
        let visible=self.store.read(move|db|{
            execution::validate_lease(db,&check,&lease)?;
            let item=artifacts::get(db,&requested)?;
            if item["status"]!="ready" {return Err(Error::missing());}
            let origin=&item["origin"];
            let input=db.prepare_cached("SELECT 1 FROM zeek_turns t WHERE t.id=?1 AND t.session_id=?2 AND
              (EXISTS(SELECT 1 FROM json_each(t.input_json,'$.attachments') WHERE value=?3) OR
               EXISTS(SELECT 1 FROM json_each(t.input_json,'$.content_blocks') WHERE json_extract(value,'$.artifact_id')=?3))")?
              .exists(rusqlite::params![lease.turn_id,lease.session_id,requested])?;
            let current=origin["session_id"]==lease.session_id && origin["run_id"]==lease.run_id
                && origin["generation"]==lease.generation && origin.get("file_state").is_none()
                && origin.get("snapshot_id").is_none() && origin["purpose"]=="evidence"
                && origin["operation_id"].is_string();
            let released=current && db.prepare_cached(
                "SELECT 1 FROM zeek_operations o, json_tree(o.snapshot_json,'$.result') j
                 WHERE o.id=? AND o.run_id=? AND o.generation=? AND o.status IN ('failed','succeeded')
                 AND j.type='text' AND j.value=?"
            )?.exists(rusqlite::params![origin["operation_id"].as_str(),lease.run_id,lease.generation,requested])?;
            if !input&&!released{return Err(Error::missing());}
            Ok(item)
        }).await;
        let Ok(original) = visible else {
            return Ok(Observation::error(
                "read_artifact",
                "The artifact is unavailable in this turn.",
            ));
        };
        let (meta, bytes) = artifacts::download(&self.store, artifact.clone()).await?;
        if meta != original {
            return Err(invalid());
        }
        let offset = args["offset"].as_u64().unwrap_or(0) as usize;
        if offset > bytes.len() {
            return Ok(Observation::error(
                "read_artifact",
                "The offset exceeds the artifact length.",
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
            .write(move |db| {
                let registration = execution::begin_attempt(
                    db,
                    &req,
                    &frame.owner,
                    &AttemptSpec::tool(&frame.invocation, &frame.cursor.tool_key()),
                )?;
                if !registration.created {
                    return Err(Error::outstanding());
                }
                publish(
                    db,
                    &req,
                    frame,
                    &proposal,
                    id(&registration.snapshot)?,
                    result,
                )
            })
            .await
    }
}

pub(super) fn publish(
    db: &Connection,
    req: &Call,
    mut frame: Frame,
    proposal: &ToolCall,
    attempt: &str,
    result: Observation,
) -> Result<Option<Frame>> {
    let hash = effects::digest(&result.value)?;
    let is_answer = frame.cursor.step() == Step::AwaitAnswer;
    if matches!(
        result.name.as_str(),
        "read_file" | "search_content" | "search_files"
    ) && !result.failed
    {
        frame.cursor.observed = true;
    }
    let transition = frame
        .cursor
        .settled(proposal, &result.name, result.failed, &hash)
        .map_err(|_| invalid())?;
    let diagnostic = result.failed.then(|| {
        json!({"code":"tool_failed","severity":"error","details":{},
        "message":result.value["error"].as_str().unwrap_or("The tool did not complete.")})
    });
    execution::finish_attempt(
        db,
        req,
        &frame.owner,
        attempt,
        if result.failed { "failed" } else { "succeeded" },
        None,
        diagnostic,
    )?;
    if journal::cancelling(db, &frame.owner)? {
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
    execution::publish_message(
        db,
        req,
        &frame.owner,
        attempt,
        "tool",
        vec![json!({
            "type":"tool_result","tool_call_id":proposal.call_id,"tool_name":proposal.name,"text":result.value.to_string(),
            "data":{"failed":result.failed,"tool":result.name,"operation_id":result.value["operation_id"]}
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
