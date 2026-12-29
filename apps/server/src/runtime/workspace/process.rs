//! The private process handle belongs to the sandbox. Keep the public
//! resource, actual OS receipt and bounded output under one operation.
use super::*;
use native::{Access as CommandAccess, CommandRequest, Execution, Termination};
use std::time::{Duration, Instant};
use zeekagent_storage::{artifacts::PreparedStream, effects::processes};
use zeekagent_verification::{LaunchBinding, digest};

const STREAM: usize = 16 * 1024 * 1024;

pub(super) struct Finished {
    pub(super) result: Value,
    pub(super) receipt: Value,
    pub(super) outputs: Vec<PreparedStream>,
}

// Keep only the lifecycle facts needed for reconciliation. Future fields
// are private unless explicitly added to this projection.
pub(super) fn withhold(value: &mut Value) -> Result<()> {
    let result = value.as_object_mut().ok_or_else(invalid)?;
    result.retain(|key, _| {
        matches!(
            key.as_str(),
            "exit_code"
                | "termination"
                | "process_id"
                | "elapsed_ms"
                | "owned_processes"
                | "new_process_started"
                | "before_snapshot_id"
                | "after_snapshot_id"
        )
    });
    value["error"] = json!("The command ended after its execution authority changed.");
    Ok(())
}

impl Finished {
    pub(super) fn persist(
        mut self,
        db: &Connection,
        req: &Call,
        owner: &Lease,
        id: &str,
        allowed: bool,
    ) -> Result<(effects::Outcome, Value, Vec<PreparedStream>)> {
        let item = &mut self.result;
        if allowed {
            for output in &self.outputs {
                output.attach(
                    db,
                    req,
                    owner,
                    item["process_id"].as_str().ok_or_else(invalid)?,
                    item["termination"] == "completed",
                )?;
            }
        } else {
            self.outputs.clear();
            withhold(item)?;
        }
        processes::exit(db, req, owner, id, item, self.receipt)?;
        let state = if allowed && item["exit_code"] == 0 && item["termination"] == "completed" {
            effects::Outcome::Succeeded
        } else {
            effects::Outcome::Failed
        };
        Ok((state, self.result, self.outputs))
    }
}

pub(super) fn command(req: &Request, access: CommandAccess) -> native::Result<CommandRequest> {
    let bad = || native::Error::Invalid("Invalid program or arguments.");
    let args = &req.arguments;
    let (program, arguments) = if let Some(body) = args["command"].as_str() {
        if req.name != "run_shell" || args["program"].is_string() {
            return Err(bad());
        }
        let shell = match args["shell"].as_str().unwrap_or("default") {
            "default" | "powershell" => "powershell",
            "cmd" => "cmd",
            "pwsh"
                if access == CommandAccess::WorkspaceWrite
                    && args["sandbox_permissions"] != "require_escalated" =>
            {
                "pwsh"
            }
            _ => return Err(bad()),
        };
        (shell.to_owned(), vec![body.to_owned()])
    } else {
        let args_list = args.get("argv").cloned().unwrap_or_else(|| json!([]));
        (
            args["program"].as_str().ok_or_else(bad)?.to_owned(),
            serde_json::from_value(args_list).map_err(|_| bad())?,
        )
    };
    Ok(CommandRequest {
        program,
        arguments,
        cwd: args["cwd"].as_str().unwrap_or(".").into(),
        access,
        timeout: Duration::from_secs(args["timeout_seconds"].as_u64().ok_or_else(bad)?),
        output_limit: STREAM,
    })
}

fn message(item: native::Error) -> Error {
    Error::new(422, "invalid_request", &reason(&item))
}

// The journal reserves a single step for an admitted read-only reviewer.
// Configured checks, harness repairs and missing-evidence runs need their
// own execution. A read-only flag by itself grants no access to prior output.
fn may_reference_measurement(
    db: &Connection,
    owner: &Lease,
    actor: &str,
    key: &str,
    ordinary_review: bool,
) -> Result<bool> {
    let Some(ordinal) = key
        .strip_prefix(&format!("verify/{actor}/"))
        .and_then(|number| number.parse::<i64>().ok())
    else {
        return Ok(false);
    };
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_verification_admissions a
         JOIN zeek_verification_steps s ON s.invocation_id=a.invocation_id
         JOIN zeek_verification_reviews v ON v.id=a.source_id AND v.run_id=a.run_id
              AND v.generation=a.generation AND v.input_revision=a.input_revision
         WHERE a.run_id=?1 AND a.generation=?2 AND a.invocation_id=?3
           AND (a.action='collect_references' OR (?8 AND a.action='independent_review'))
           AND s.ordinal=?4 AND s.claim_token=?5
           AND s.reply_json IS NULL AND v.permission_revision=?6 AND v.working_copy_id=?7
           AND a.input_revision=(SELECT count(*) FROM zeek_run_inputs WHERE run_id=?1 AND status='applied')
           AND NOT EXISTS (SELECT 1 FROM zeek_run_inputs WHERE run_id=?1 AND status='pending')"
    )?.exists(rusqlite::params![owner.run_id,owner.generation,actor,ordinal,owner.token,
        execution::permission_revision(db,&owner.session_id)?,owner.working_copy_id,ordinary_review])?)
}

impl Runs {
    pub(super) async fn prepare_local(
        &self,
        job: &Job,
        target: Target,
        mut request: Request,
        stop: &Cancellation,
    ) -> Result<std::result::Result<Prepared, Observation>> {
        let source_limit = if request.name == "write_file"
            && let Some(source) = request.arguments["source_path"].as_str()
        {
            if job.read_only
                || request.arguments.get("content").is_some()
                || !target.tree.scope.readable(source)
            {
                return Err(denied(
                    "Copying a workspace file requires a readable source and writable destination.",
                ));
            }
            let source = source.to_owned();
            let key = job.key.clone();
            let actor = job.invocation.clone();
            let owner = job.owner.clone();
            let req = call(&self.store, "checkWorkspaceCopy");
            Some(
                self.store
                    .read(move |db| {
                        execution::validate_lease(db, &req, &owner)?;
                        delegations::source_copy_limit(db, &owner, &actor, &key, &source)
                    })
                    .await?,
            )
        } else {
            None
        };
        if matches!(
            request.name.as_str(),
            "write_file" | "edit_file" | "delete_file"
        ) && let Some(response) = self.instruction_gate(job, &target, &request, None).await?
        {
            return Ok(Err(response));
        }
        let mut context = json!({"mode":job.owner.configuration["execution_mode"],"working_copy_id":job.owner.working_copy_id,
            "capture_digest":inputs::capture_digest(&target),"policy_digest":inputs::policy_digest(&target,&job.owner),
            "environment_digest":self.programs().await?.digest});
        let actor = target.actor.clone().ok_or_else(invalid)?;
        if request.name.starts_with("mcp_tool_") {
            if actor.candidate.is_some() || job.read_only {
                return Err(denied("This actor cannot use MCP tools."));
            }
            let owner = job.owner.clone();
            let tool = request.name.clone();
            let arguments = request.arguments.clone();
            let invocation = self
                .store
                .read(move |db| {
                    zeekagent_storage::configuration::prepare_mcp(db, &owner, &tool, &arguments)
                })
                .await?;
            return Ok(Ok(Prepared {
                request,
                context: invocation.context.clone(),
                target: invocation.target.clone(),
                revision: invocation.permission_revision,
                plan: Engine::Mcp(Box::new(invocation)),
            }));
        }
        if let Some(candidate) = &actor.candidate {
            context["candidate_task_id"] = json!(candidate);
        }
        let mut location = json!({"workspace_id":target.config.workspace_id});
        let revision = target.config.permission_revision;
        let name = request.name.clone();
        let process = matches!(
            name.as_str(),
            "run_shell" | "run_validation" | "run_browser"
        );
        let mut closed = None;
        if process {
            let timeout = job.owner.configuration["limits"]["tool_timeout_seconds"]
                .as_u64()
                .filter(|v| *v > 0)
                .ok_or_else(invalid)?;
            let max = if name == "run_browser" {
                timeout.min(600)
            } else {
                timeout
            };
            let selected = request.arguments["timeout_seconds"].as_u64().unwrap_or(max);
            if selected > max {
                return Ok(Err(Observation::error(
                    &name,
                    "The deadline exceeds the configured tool timeout.",
                )));
            }
            request.arguments["timeout_seconds"] = json!(selected);
            if name == "run_shell" {
                if job.read_only
                    || actor.candidate.is_some()
                    || request.arguments.get("write_paths").is_some()
                    || request.arguments.get("input_paths").is_some()
                {
                    return Ok(Err(Observation::error(
                        &name,
                        "Use an isolated validation for declared files. A workspace command requires an unscoped write grant.",
                    )));
                }
            } else {
                let paths: Vec<String> =
                    serde_json::from_value(request.arguments["input_paths"].clone())?;
                let capture = self
                    .capture(
                        job.owner.clone(),
                        inputs::Stage::Inputs(actor.clone()),
                        Some(paths.clone()),
                        name == "run_browser",
                        stop,
                    )
                    .await?;
                if capture.scope.capture_digest != context["capture_digest"]
                    || capture.scope.policy_digest != context["policy_digest"]
                {
                    return Err(invalid());
                }
                if let Some((path, hash)) = &job.suite_source
                    && (name != "run_validation"
                        || zeekagent_verification::module_shadows(
                            capture
                                .files
                                .manifest()
                                .files
                                .iter()
                                .map(|f| f.path.as_str()),
                        )
                        .contains(&path.to_ascii_lowercase())
                        || !capture
                            .files
                            .manifest()
                            .files
                            .iter()
                            .any(|f| f.path == *path && f.digest == *hash))
                {
                    return Ok(Err(Observation::error(
                        &name,
                        "The selected test file is missing or changed. Read its current version before running it.",
                    )));
                }
                let capture_key = digest(&json!([
                    "closed-capture/1",
                    capture.scope.capture_digest,
                    paths
                ]));
                context["snapshot_id"] = json!(capture.id);
                context["manifest_digest"] = json!(capture.files.digest());
                context["capture_digest"] = json!(capture_key);
                if name == "run_browser" && !request.arguments["service"].is_null() {
                    let service = request.arguments["service"].clone();
                    let entry = service["entry_path"].as_str().ok_or_else(invalid)?;
                    let Some(file) = capture
                        .files
                        .manifest()
                        .files
                        .iter()
                        .find(|f| f.path == entry)
                    else {
                        return Ok(Err(Observation::error(
                            &name,
                            "Include the adopted service file in the frozen browser input paths.",
                        )));
                    };
                    let owner = job.owner.clone();
                    let hash = file.digest.clone();
                    let source = self
                        .store
                        .read(move |db| {
                            zeekagent_storage::hyper::handoffs::service_source(
                                db, &owner, &service, &hash,
                            )
                        })
                        .await?;
                    location["service_source"] = source;
                }
                if name == "run_validation" {
                    let remeasure = request
                        .arguments
                        .as_object_mut()
                        .ok_or_else(invalid)?
                        .remove("remeasure_process_id");
                    if actor.candidate.is_none()
                        && (!job.read_only || remeasure.is_none())
                        && let Some(reused) = self
                            .reuse(
                                job,
                                &request,
                                &paths,
                                &capture,
                                remeasure.as_ref().and_then(Value::as_str),
                                stop,
                            )
                            .await?
                    {
                        return Ok(Err(Observation::success(&name, reused)));
                    }
                }
                closed = Some(capture.files);
            }
            location["program"] = request.arguments["program"].clone();
        }
        let sandbox = self.programs().await?.sandbox.clone();
        let executor = Executor::new(sandbox.clone());
        let browser = self.browser.clone();
        let task = tokio::task::spawn_blocking(move || {
            let raw = match name.as_str() {
                "run_validation" => native::Request::Validate {
                    inputs: closed.ok_or_else(invalid)?,
                    command: command(&request, CommandAccess::ReadOnly).map_err(message)?,
                },
                "run_shell" => native::Request::Workspace(
                    command(&request, CommandAccess::WorkspaceWrite).map_err(message)?,
                ),
                "run_browser" => {
                    let scenario = zeekagent_browser::Scenario::parse(request.arguments.clone())
                        .map_err(|e| Error::new(422, "invalid_request", &e.to_string()))?;
                    location["entry_path"] = json!(scenario.entry_path());
                    let frozen = closed.ok_or_else(invalid)?;
                    let active = if scenario.is_webkit() {
                        browser.prepare_webkit(frozen, scenario, STREAM, sandbox.as_ref().ok_or_else(invalid)?)
                    } else if let Some(service) = scenario.service() {
                        // Persist the effective HTTP mount, including the default,
                        // so the signed observation can be compared byte for byte.
                        request.arguments["service"] = serde_json::to_value(service)?;
                        browser.prepare_service(
                            frozen,
                            scenario,
                            STREAM,
                            sandbox.as_ref().ok_or_else(invalid)?,
                            location["service_source"].clone(),
                        )
                    } else {
                        browser.prepare(frozen, scenario, STREAM)
                    }
                    .map_err(|e| Error::new(422, "invalid_request", &e.to_string()))?;
                    return Ok(Prepared {
                        plan: Engine::Browser(Box::new(active)),
                        request,
                        context,
                        target: location,
                        revision,
                    });
                }
                _ => {
                    let path = request.arguments["path"].as_str().unwrap_or(".");
                    location["path"] = json!(path);
                    if let Some(limit)=source_limit {
                        location["source_path"]=request.arguments["source_path"].clone();
                        location["source_max_bytes"]=json!(limit);
                    }
                    files::translate(&request, path,source_limit).map_err(message)?
                }
            };
            let plan = match raw {
                native::Request::Workspace(command) => {
                    let host = effects::host::requested(&request.arguments);
                    let script = request.arguments["command"].is_string();
                    location["program"] = json!(&command.program);
                    location["cwd"] = json!(&command.cwd);
                    let prepared = executor
                        .prepare_shell(&target.tree, command, script, host)
                        .map_err(message)?;
                    if host {
                        let (program, cwd) = prepared.host_paths().map_err(message)?;
                        location["resolved_program"] = serde_json::to_value(program)?;
                        location["resolved_cwd"] = serde_json::to_value(cwd)?;
                    }
                    Ok(prepared)
                }
                _ => executor.prepare(&target.tree, raw),
            }
            .map_err(|error| {
                if name == "write_file" && matches!(error, native::Error::FileConflict) {
                    if source_limit.is_some(){
                        return Error::new(422,"invalid_request",
                            "The source or destination changed. Recheck both file digests before copying.");
                    }
                    // A failed replacement must never be retried as an unconditional write.
                    Error::new(422, "invalid_request", concat!(
                        "Write precondition failed. List the parent to check the path. ",
                        "For a new file omit expected_digest entirely (even the digest of empty bytes). ",
                        "For an existing file read it and supply its current whole-file digest."
                    ))
                } else {
                    message(error)
                }
            })?;
            Ok::<_, Error>(Prepared {
                plan: Engine::Native(plan),
                request,
                context,
                target: location,
                revision,
            })
        })
        .await
        .map_err(|_| Error::unavailable())??;
        Ok(Ok(task))
    }

    /// Only a durable, current, closed measurement may replace a new execution.
    async fn reuse(
        &self,
        job: &Job,
        request: &Request,
        paths: &[String],
        capture: &inputs::Capture,
        remeasure: Option<&str>,
        cancel: &Cancellation,
    ) -> Result<Option<Value>> {
        if !zeekagent_verification::named_measurement(&request.arguments) {
            return Ok(None);
        }
        let owner = job.owner.clone();
        let collector = job.read_only;
        let actor = job.invocation.clone();
        let key = job.key.clone();
        let self_directed = verification::self_directed(&owner.configuration);
        let argv = request.arguments["argv"].to_string();
        let has_prior = self
            .store
            .read(move |db| {
                if collector && !may_reference_measurement(db, &owner, &actor, &key, true)? {
                    return Ok(false);
                }
                // A different entry point cannot reuse an earlier developer receipt.
                // Avoid an extra workspace capture on the first real benchmark.
                if self_directed {
                    return Ok(db.prepare_cached(
                        "SELECT 1 FROM zeek_verification_evidence v
                         JOIN zeek_operations o ON o.id=v.operation_id
                         WHERE v.run_id=? AND v.generation=? AND v.invocation_id=? AND v.process_id IS NOT NULL
                           AND json_extract(o.snapshot_json,'$.normalized_action.arguments.argv')=json(?) LIMIT 1"
                    )?.exists(rusqlite::params![owner.run_id,owner.generation,actor,argv])?);
                }
                Ok(db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_verification_evidence
                 WHERE run_id=? AND generation=? AND process_id IS NOT NULL LIMIT 1",
                    )?
                    .exists(rusqlite::params![owner.run_id, owner.generation])?)
            })
            .await?;
        if !has_prior {
            return Ok(None);
        }
        let scope = self
            .capture(
                job.owner.clone(),
                inputs::Stage::Current,
                None,
                false,
                cancel,
            )
            .await?
            .scope;
        let req = call(&self.store, "considerMeasurement");
        let owner = job.owner.clone();
        let actor = job.invocation.clone();
        let (m, source, from_collection, ordinary_review) = if self_directed {
            if collector {
                return Ok(None);
            }
            let history = self
                .store
                .read(move |db| {
                    verification::DeveloperMeasurements::capture(db, &req, &owner, &actor, scope)
                })
                .await?;
            let Some(sample) = history
                .find(&self.store, &request.arguments, paths, remeasure)
                .await?
            else {
                return Ok(None);
            };
            (sample, job.invocation.clone(), false, false)
        } else {
            let frozen = self
                .store
                .read(move |db| {
                    let requirements = verification::required_for_run(db, &req, &owner)?;
                    verification::prepare(
                        db,
                        &req,
                        &owner,
                        &verification::ReviewRequest {
                            invocation_id: actor,
                            requirements,
                            snapshot_id: scope.snapshot_id,
                            environment_digest: scope.environment_digest,
                            capture_digest: scope.capture_digest,
                            policy_digest: scope.policy_digest,
                            readable: scope.readable,
                        },
                    )
                })
                .await?;
            let view = frozen.inspect(&self.store).await?;
            if collector && (view.project_fingerprint().is_some() || view.blocked_project_review())
            {
                return Ok(None);
            }
            let developer = &view.plan().developer.invocation_id;
            // A failed or stale collector sample also supersedes an earlier
            // developer sample. Do not fall back to a second search on a miss.
            let reference = if cfg!(windows) && collector && remeasure.is_none() {
                view.collected_script(&request.arguments, paths)
            } else {
                view.measurement(&request.arguments, paths, remeasure)
                    .map(|m| (m, developer.clone()))
            };
            let Some((m, source)) = reference else {
                return Ok(None);
            };
            let from_collection = &source != developer;
            (
                m,
                source,
                from_collection,
                !view.plan().independent_required(),
            )
        };
        if m.validation_snapshot_digest != capture.files.digest() || cancel.cancelled() {
            return Ok(None);
        }
        let id = m.process_id.clone();
        let owner = job.owner.clone();
        let actor = job.invocation.clone();
        let key = job.key.clone();
        let checked = call(&self.store, "reuseMeasurement");
        let prior=self.store.read(move|db|{
            execution::validate_lease(db,&checked,&owner)?;
            if collector && !may_reference_measurement(db,&owner,&actor,&key,ordinary_review)? {
                return Ok(None);
            }
            if from_collection && !db.prepare_cached(
                "SELECT 1 FROM zeek_verification_admissions a
                 WHERE a.run_id=?1 AND a.generation=?2 AND a.invocation_id=?3
                   AND a.action='collect_references'
                   AND EXISTS (
                     SELECT 1 FROM zeek_verification_admissions b
                     JOIN zeek_invocations i ON i.id=b.invocation_id
                     WHERE b.run_id=a.run_id AND b.generation=a.generation
                       AND b.input_revision=a.input_revision AND b.action=a.action
                       AND b.invocation_id=?4 AND i.status='succeeded')"
            )?.exists(rusqlite::params![owner.run_id,owner.generation,actor,source])? {
                return Ok(None);
            }
            delegations::guard_keyed(db,&owner,&actor,"run_validation",&key)?;
            let raw:String=db.prepare_cached("SELECT o.snapshot_json FROM zeek_processes p JOIN zeek_operations o
                ON p.operation_id=o.id JOIN zeek_verification_evidence v ON v.operation_id=o.id AND v.process_id=p.id
                WHERE p.id=? AND o.run_id=? AND o.generation=? AND o.status='succeeded' AND p.status='exited'
                AND v.invocation_id=? AND v.permission_revision=? AND v.input_revision=(
                    SELECT count(*) FROM zeek_run_inputs i WHERE i.run_id=o.run_id AND i.status='applied'
                )")?.query_row(rusqlite::params![id,owner.run_id,owner.generation,source,
                    execution::permission_revision(db,&owner.session_id)?],
                    |row|row.get(0))?;
            let operation: Value = serde_json::from_str(&raw)?;
            let result = &operation["result"];
            if collector {
                let stdout = result["stdout"].as_str().ok_or_else(invalid)?;
                if result["stdout_digest"] != zeekagent_verification::bytes_digest(stdout.as_bytes())
                    || result["stdout_preview_truncated"] != false
                    || result["process_id"] != id
                    || result["manifest_digest"] != m.validation_snapshot_digest {
                    return Err(invalid());
                }
                // No new operation, stream handles or independent test observations.
                return Ok(Some(json!({"process_id":id, "source_operation_id":operation["id"],
                    "source_argv":operation["normalized_action"]["arguments"]["argv"],
                    "validation_snapshot_digest":m.validation_snapshot_digest,
                    "elapsed_ms":result["elapsed_ms"], "stdout":stdout, "stdout_digest":result["stdout_digest"]})));
            }
            Ok(Some(result.clone()))
        }).await?;
        let Some(mut result) = prior else {
            return Ok(None);
        };
        result["reused_measurement"] = json!(true);
        result["new_process_started"] = json!(false);
        Ok(Some(result))
    }

    pub(super) async fn watch_process(&self, owner: Arc<Lease>, op: String) {
        let mut signals = self.changes.clone();
        let mut internal = self.process_controls.subscribe();
        loop {
            signals.borrow_and_update();
            let id = op.clone();
            let lease = owner.clone();
            let check = call(&self.store, "processControl");
            if self
                .store
                .read(move |db| {
                    effects::authority(db, &check, &lease, &id)?;
                    processes::stopping(db, &lease, &id)
                })
                .await
                .unwrap_or(true)
            {
                return;
            }
            let change = tokio::select! {
                external = signals.changed() => external,
                local = internal.changed() => local,
            };
            if change.is_err() {
                return;
            }
        }
    }
}

impl Live {
    pub(super) fn record_launch(&self, record: &native::LaunchRecord) -> io::Result<()> {
        let owner = self.owner.clone();
        let op = self.operation.clone();
        let pid = self.process.clone();
        let req = call(&self.store, "registerProcess");
        let data = serde_json::to_value(record).map_err(io::Error::other)?;
        self.handle
            .block_on(
                self.store
                    .write(move |db| processes::launch(db, &req, &owner, &op, &pid, &data)),
            )
            .map_err(io::Error::other)?;
        if let Some(notice) = &self.notice {
            notice.notify_one();
        }
        Ok(())
    }

    pub(super) fn streams(
        &self,
        result: &mut Value,
        complete: bool,
        streams: [(&'static str, &[u8]); 2],
    ) -> Result<Vec<PreparedStream>> {
        let mut outputs = Vec::with_capacity(2);
        for (which, bytes) in streams {
            let part = PreparedStream::prepare(
                &self.store,
                &self.owner,
                &self.operation,
                which,
                bytes,
                STREAM as u64,
            )?;
            result[format!("{which}_artifact_id")] = json!(part.id());
            result[format!("{which}_digest")] = json!(part.digest());
            result[format!("{which}_truncated")] = json!(!complete);
            let prefix = String::from_utf8_lossy(&bytes[..bytes.len().min(16 * 1024)]);
            result[which] = json!(prefix);
            result[format!("{which}_preview_truncated")] = json!(bytes.len() > 16 * 1024);
            if bytes.len() > 16 * 1024 {
                let tail = &bytes[bytes.len() - 4096..];
                result[format!("{which}_preview_tail")] = json!(String::from_utf8_lossy(tail));
            }
            outputs.push(part);
        }
        Ok(outputs)
    }
    pub(super) fn output(
        &self,
        op: &Value,
        executed: Execution,
        started: Instant,
    ) -> Result<Finished> {
        let raw = &executed.receipt;
        let launch = &raw.launch;
        let context = &op["execution_context"];
        if launch.operation_id != self.operation
            || launch.session_id != self.owner.session_id
            || launch.run_id != self.owner.run_id
            || launch.run_generation != self.owner.generation as u64
            || raw.owned_processes == 0
        {
            return Err(invalid());
        }
        let mut receipt = serde_json::to_value(raw)?;
        let complete = raw.termination == Termination::Completed;
        let streams = [
            ("stdout", executed.stdout.as_slice()),
            ("stderr", executed.stderr.as_slice()),
        ];
        let mut result = json!({"process_id":self.process,"termination":receipt["termination"],"exit_code":raw.exit_code,
            "elapsed_ms":started.elapsed().as_millis().max(1) as u64,"new_process_started":true,
            "owned_processes":raw.owned_processes,"manifest_digest":launch.input_digest,
            "before_snapshot_id":context["snapshot_id"],"after_snapshot_id":context["snapshot_id"]});
        let outputs = self.streams(&mut result, complete, streams)?;
        if complete {
            let binding = LaunchBinding {
                run_id: &self.owner.run_id,
                generation: self.owner.generation as u64,
                invocation_id: op["invocation_id"].as_str().ok_or_else(invalid)?,
                process_id: &self.process,
                operation_id: &self.operation,
                command_digest: op["action_digest"].as_str().ok_or_else(invalid)?,
            };
            let mut references = binding.references(&executed.stderr, &executed.launches);
            references.extend(binding.node_references(&executed.stdout, &executed.node_launches));
            result["launch_refs"] = json!(references);
        } else {
            result["error"] = json!(
                "The command did not complete normally. Inspect its termination and bounded streams."
            );
        }
        receipt["elapsed_ms"] = result["elapsed_ms"].clone();
        Ok(Finished {
            result,
            receipt,
            outputs,
        })
    }
}
