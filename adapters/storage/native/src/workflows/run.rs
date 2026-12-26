//! The run owns a checked stack of immutable workflow versions. Checkpoint
//! state is separate from actor grants and replay never restores permissions.
use super::*;
use kernel::{Action, Answer, Machine, Step};

pub(super) fn prepare(db: &Connection, req: &mut Call) -> Result<()> {
    ensure_fields(
        &req.body,
        &["version_id", "session_id", "input", "debug", "busy_action"],
    )?;
    let id = parameter(req, "workflow_id")?;
    let source = catalog::item(db, id)?;
    let session = field(&req.body, "session_id")?;
    conversations::require_session(db, session, true)?;
    let selected = conversations::current(db, "session", session)?;
    let owner = selected["workspace_id"].as_str();
    let version = field(&req.body, "version_id")?;
    let frozen = super::version(db, id, version)?;
    let (graph, deps) = dependencies::verified(db, owner, version)?;
    for binding in deps["bindings"].as_object().ok_or_else(conflict)?.values() {
        if binding["node_type"] == "agent"
            && binding["tool_calling"] != true
            && binding["tools"].as_array().is_some_and(|v| !v.is_empty())
        {
            return Err(Error::new(
                422,
                "model_capability_unsupported",
                "A workflow node requires tool calling.",
            ));
        }
    }
    graph.start(req.body["input"].clone()).map_err(convert)?;
    let descriptor = json!({"workflow_id":id,"version_id":version,"name":source["source"]["name"],
        "input":req.body["input"],"debug":bool_field(&req.body,"debug",false)?,
        "compiled_graph_digest":frozen["compiled_graph_digest"],"primary_model":deps["primary_model"]});
    req.prepared = conversations::admission::prepare_workflow(db, req, &descriptor)?;
    Ok(())
}

pub(super) fn frame(version: &str, graph: &Graph, input: Value, path: Value) -> Result<Value> {
    let machine = graph.start(input).map_err(convert)?;
    let mut row = json!({"version_id":version,"path":path});
    set_machine(&mut row, &machine)?;
    Ok(row)
}
pub(super) fn set_machine(row: &mut Value, machine: &Machine) -> Result<()> {
    row["machine"] = machine.checkpoint().map_err(convert)?;
    row["digest"] = json!(digest(&row["machine"]));
    Ok(())
}

pub(super) fn admit(db: &Connection, req: &Call) -> Result<Reply> {
    enqueue(db, req, None)
}

pub(crate) fn prepare_retry(db: &Connection, req: &mut Call) -> Result<()> {
    prepare(db, req)
}

pub(crate) fn admit_retry(
    db: &Connection,
    req: &Call,
    turn_id: &str,
    source_id: &str,
) -> Result<Reply> {
    let raw:String=db.prepare_cached(
        "SELECT c.snapshot_json FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
          JOIN zeek_turns t ON r.turn_id=t.id AND r.session_id=t.session_id
         WHERE r.id=? AND t.id=? AND t.session_id=? AND t.effective_run_id=r.id
           AND r.status IN ('succeeded','cancelled','failed')
           AND json_extract(r.snapshot_json,'$.config_digest')=c.digest"
    )?.query_row(params![source_id,turn_id,field(&req.body,"session_id")?],|r|r.get(0))
      .optional()?.ok_or_else(conflict)?;
    let frozen: Value = serde_json::from_str(&raw)?;
    let original = &frozen["workflow"];
    if !original.is_object()
        || [
            "workflow_id",
            "version_id",
            "input",
            "debug",
            "compiled_graph_digest",
        ]
        .iter()
        .any(|key| original[key] != req.prepared["workflow"][key])
    {
        return Err(conflict());
    }
    enqueue(db, req, Some((turn_id, source_id)))
}

fn enqueue(db: &Connection, req: &Call, retry: Option<(&str, &str)>) -> Result<Reply> {
    let binding = &req.prepared["workflow"];
    let id = field(binding, "version_id")?;
    let scope = req.prepared["config"]["workspace_id"].as_str();
    let (graph, deps) = dependencies::verified(db, scope, id)?;
    let resource = version(db, field(binding, "workflow_id")?, id)?;
    if binding["compiled_graph_digest"] != resource["compiled_graph_digest"]
        || deps["primary_model"] != binding["primary_model"]
    {
        return Err(conflict());
    }
    let body = match retry {
        Some((turn, source)) => {
            conversations::admission::admit_workflow_retry(db, req, turn, source)?
        }
        None => conversations::admission::admit_workflow(db, req)?,
    };
    let first = frame(id, &graph, binding["input"].clone(), json!([]))?;
    let initial = json!({"stack":[first],"next":1,"step":0});
    let breaks = if binding["debug"] == true {
        json!([{"graph_path":[],"node_id":graph.document()["entry"],
        "when":"before"}])
    } else {
        json!([])
    };
    db.execute("INSERT INTO zeek_workflow_runs(run_id,version_id,generation,revision,control_json,breakpoints_json)
       VALUES(?,?,1,1,?,?)",
       params![field(&body.body,"run_id")?,id,initial.to_string(),breaks.to_string()])?;
    Ok(body)
}

pub(super) struct Current {
    pub revision: i64,
    pub state: Value,
    pub breakpoints: Value,
    pub graph: Graph,
    pub machine: Machine,
    pub version: String,
    pub path: Value,
    pub deps: Value,
}

impl Current {
    pub(super) fn restore(
        db: &Connection,
        owner: Option<&str>,
        revision: i64,
        state: Value,
        breakpoints: Value,
    ) -> Result<Self> {
        let row = state["stack"]
            .as_array()
            .and_then(|a| a.last())
            .ok_or_else(conflict)?;
        let version = field(row, "version_id")?.to_owned();
        let (graph, deps) = dependencies::verified(db, owner, &version)?;
        let machine = graph
            .restore(&row["machine"], field(row, "digest")?)
            .map_err(convert)?;
        let path = row["path"].clone();
        Ok(Self {
            revision,
            state,
            breakpoints,
            graph,
            machine,
            version,
            path,
            deps,
        })
    }
    fn load(db: &Connection, req: &Call, lease: &Lease) -> Result<Self> {
        let snapshot = execution::validate_lease(db, req, lease)?;
        configuration::verify_selection(db, &lease.configuration)?;
        if snapshot["workflow_version_id"].is_null() {
            let control = inline::checked(db, lease)?;
            let revision:i64=db.query_row(
                "SELECT revision FROM zeek_workflow_runs WHERE run_id=? AND generation=? AND version_id=?",
                params![lease.run_id,lease.generation,field(&control["inline"],"version_id")?],|r|r.get(0))?;
            return Self::restore(
                db,
                lease.workspace_id.as_deref(),
                revision,
                control,
                json!([]),
            );
        }
        let version = field(&lease.configuration["workflow"], "version_id")?;
        if snapshot["workflow_version_id"] != version {
            return Err(conflict());
        }
        let (revision, raw, points): (i64, String, String) = db
            .prepare_cached(
                "SELECT revision,control_json,breakpoints_json FROM zeek_workflow_runs
              WHERE run_id=? AND generation=? AND version_id=?",
            )?
            .query_row(params![lease.run_id, lease.generation, version], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?))
            })?;
        let mut state: Value = serde_json::from_str(&raw)?;
        if state["stack"][0]["version_id"] != version {
            return Err(conflict());
        }
        if let Some(saved) = execution::checkpoint(db, lease)? {
            if saved["state"]["workflow"] != state {
                return Err(conflict());
            }
        } else if revision != 1 {
            return Err(conflict());
        }
        if db.execute(
            "UPDATE zeek_workflow_runs SET single_step=0 WHERE run_id=? AND single_step=1",
            [&lease.run_id],
        )? == 1
        {
            state["single"] = json!(true);
        }
        Self::restore(
            db,
            lease.workspace_id.as_deref(),
            revision,
            state,
            serde_json::from_str(&points)?,
        )
    }

    pub(super) fn encode(&mut self) -> Result<Value> {
        let last = self.state["stack"]
            .as_array_mut()
            .and_then(|rows| rows.last_mut())
            .ok_or_else(conflict)?;
        set_machine(last, &self.machine)?;
        Ok(json!({"format":"zeekagent.runtime.v1","workflow":self.state}))
    }

    pub(super) fn persist(&mut self, db: &Connection, run: &str, generation: i64) -> Result<()> {
        let seal = inline::stamp(
            db,
            run,
            generation,
            self.revision.checked_add(1).ok_or_else(conflict)?,
            &self.state,
        )?;
        if db.execute(
            "UPDATE zeek_workflow_runs SET revision=revision+1,control_json=?,inline_seal=?
            WHERE run_id=? AND generation=? AND revision=?",
            params![self.state.to_string(), seal, run, generation, self.revision],
        )? != 1
        {
            return Err(stale());
        }
        self.revision += 1;
        Ok(())
    }

    fn save(&mut self, db: &Connection, req: &Call, lease: &Lease) -> Result<()> {
        let record = self.encode()?;
        self.persist(db, &lease.run_id, lease.generation)?;
        if !self.state["inline"].is_object() {
            execution::save_checkpoint(db, req, lease, record)?;
        }
        Ok(())
    }

    fn flow_id(&self) -> Result<&str> {
        field(&self.state, "root")
    }
    fn increment(&mut self, key: &str) -> Result<u64> {
        let id = self.state[key].as_u64().ok_or_else(conflict)?;
        self.state[key] = json!(id.checked_add(1).ok_or_else(conflict)?);
        Ok(id)
    }
    fn actor_key(&self, lease: &Lease) -> Result<String> {
        if let Some(key) = self.state["inline"]["root_key"].as_str() {
            return Ok(format!(
                "{key}/{}",
                self.state["next"].as_u64().ok_or_else(conflict)?
            ));
        }
        Ok(format!(
            "wf/{}/{}",
            lease.generation,
            self.state["next"].as_u64().ok_or_else(conflict)?
        ))
    }

    fn event(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        step: &Step,
        stage: &str,
        status: &str,
    ) -> Result<()> {
        let id = self.actor_key(lease)?;
        crate::emit(
            db,
            req,
            "workflow.node",
            json!({"workflow_version_id":self.version,"graph_path":self.path,
            "node_id":step.node,"native_task_id":id,"stage":stage,"status":status}),
            json!({"session_id":lease.session_id,"turn_id":lease.turn_id,"run_id":lease.run_id,
                "generation":lease.generation,"invocation_id":self.flow_id()?}),
        )?;
        Ok(())
    }

    fn breakpoint(&self, node: &str, phase: &str) -> bool {
        self.breakpoints.as_array().is_some_and(|list| {
            list.iter()
                .any(|v| v["when"] == phase && v["graph_path"] == self.path && v["node_id"] == node)
        })
    }

    fn pause(
        &mut self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        reason: &str,
    ) -> Result<Progress> {
        self.state["resume"] = json!(true);
        self.save(db, req, lease)?;
        execution::apply(
            db,
            req,
            lease,
            execution::Action::Pause {
                reason: reason.into(),
            },
        )?;
        Ok(Progress::Suspended)
    }

    fn advance(
        &mut self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        step: &Step,
        outcome: Answer,
    ) -> Result<Progress> {
        let completed = self
            .graph
            .advance(&self.machine, step, outcome)
            .map_err(convert)?;
        self.event(db, req, lease, step, "execute", "completed")?;
        if self.state["single"] == true {
            let next = completed.checkpoint().map_err(convert)?;
            self.state["receipt"] = json!({"state":next,"digest":digest(&next),"node":step.node});
            self.state["single"] = json!(false);
            self.state["pending"] = Value::Null;
            self.state["waiting"] = Value::Null;
            self.increment("step")?;
            return self.pause(db, req, lease, "Workflow node receipt recorded.");
        }
        self.publish_receipt(db, req, lease, step, completed)
    }
    fn publish_receipt(
        &mut self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        step: &Step,
        completed: Machine,
    ) -> Result<Progress> {
        self.event(db, req, lease, step, "complete", "started")?;
        self.machine = completed;
        self.event(db, req, lease, step, "complete", "completed")?;
        self.state["pending"] = Value::Null;
        self.state["waiting"] = Value::Null;
        self.increment("next")?;
        self.increment("step")?;
        if self.state["single"] == true || self.breakpoint(&step.node, "after") {
            self.state["single"] = json!(false);
            self.state["suspend_after"] = json!(true);
        }
        self.save(db, req, lease)?;
        Ok(Progress::Continue)
    }

    fn ask(&mut self, db: &Connection, req: &Call, lease: &Lease, step: &Step) -> Result<Progress> {
        if self.state["waiting"].is_null() {
            self.event(db, req, lease, step, "execute", "waiting")?;
            self.state["single"] = json!(false);
            self.state["waiting"] =
                json!({"key":self.actor_key(lease)?,"step":digest(&json!(step))});
            self.save(db, req, lease)?;
            let input_schema = json!({"type":"object","required":["content_blocks"],
               "properties":{"content_blocks":{"type":"array","minItems":1,"maxItems":1,"items":{
                  "type":"object","properties":{"type":{"const":"text"},"text":{"type":"string"}},
                  "required":["type","text"]}}},"x-zeek-workflow-resume-schema":step.schema,
               "x-zeek-workflow-node-id":step.node,"x-zeek-workflow-graph-path":self.path});
            execution::apply(
                db,
                req,
                lease,
                execution::Action::Ask {
                    prompt: step.prompt.clone().ok_or_else(conflict)?,
                    input_schema,
                    reason: "Workflow decision required.".into(),
                },
            )?;
            return Ok(Progress::Suspended);
        }
        if self.state["waiting"]["key"] != self.actor_key(lease)?
            || self.state["waiting"]["step"] != digest(&json!(step))
        {
            return Err(conflict());
        }
        let applied = execution::boundary(db, req, lease, true)?;
        let mut answers = applied.applied.iter().filter(|v| v["kind"] == "answer");
        let answer = answers.next().ok_or_else(conflict)?;
        if answers.next().is_some() {
            return Err(conflict());
        }
        let raw = field(&answer["input"]["content_blocks"][0], "text")?;
        let submitted = zeekagent_domain::strict_json(raw).map_err(|_| invalid())?;
        self.advance(db, req, &applied.lease, step, Answer::Decision(submitted))
    }
}

pub enum Progress {
    Continue,
    Execute(Box<Work>),
    Suspended,
    Finished,
}

/// A work descriptor is capability-free. The host must still authorize every
/// tool and the model immediately before transport.
#[derive(Clone)]
pub struct Work {
    pub invocation: String,
    pub key: String,
    pub step: Step,
    pub spec: Value,
    pub binding: Value,
    revision: i64,
    retry_scope: String,
}

impl Work {
    /// The broker wraps the protocol result in an operation receipt. A valid
    /// schema must never turn that wrapper or display text into node output.
    pub fn tool_answer(&self, mut receipt: Value) -> Answer {
        let result = &receipt["result"];
        if self.step.action != Action::Tool
            || receipt["operation_id"].as_str().is_none_or(str::is_empty)
            || !receipt["error"].is_null()
            || !result["content"].is_array()
            || result["isError"] == true
            || result["is_error"] == true
            || !result["error"].is_null()
            || result.get("structuredContent").is_none()
        {
            return Answer::Failed;
        }
        // The protocol adapter has already validated the tool's output schema
        // and normalized the SDK alias. Check the graph's own schema too.
        self.check_output(receipt["result"]["structuredContent"].take())
    }

    fn check_tool_receipt(&self, db: &Connection, lease: &Lease, output: &Value) -> Result<()> {
        use crate::effects::{self, Owner};
        let op = effects::registered(db, Owner::Run(lease), &self.key)?
            .ok_or_else(Error::outstanding)?;
        let target = &op["target"];
        let receipt = &op["result"];
        let action = &op["normalized_action"];
        if op["status"] != "succeeded"
            || op["run_id"] != lease.run_id
            || op["generation"] != lease.generation
            || op["invocation_id"] != self.invocation
            || op["id"] != receipt["operation_id"]
            || target["session_id"] != lease.session_id
            || target["server_id"] != self.binding["server_id"]
            || target["server_version"] != self.binding["version"]
            || target["catalog_digest"] != self.binding["catalog_digest"]
            || target["tool_id"] != self.binding["name"]
            || action["tool"] != self.binding["name"]
            || action["arguments"] != self.step.input
            || receipt["result"].get("structuredContent") != Some(output)
        {
            return Err(Error::outstanding());
        }
        let permitted = db
            .prepare_cached(
                "SELECT 1 FROM zeek_effect_permits p
                 JOIN zeek_attempts t ON t.id=p.attempt_id AND t.invocation_id=p.invocation_id
                 JOIN zeek_approvals a ON a.id=p.approval_id AND a.operation_id=p.operation_id
                 WHERE p.operation_id=? AND p.invocation_id=? AND p.native_digest=? AND p.permission_revision=?
                   AND t.run_id=? AND t.kind='tool' AND t.status='succeeded' AND a.run_id=t.run_id
                   AND a.status='approved' AND json_extract(a.snapshot_json,'$.action_digest')=?"
            )?
            .exists(params![
                field(&op, "id")?,
                self.invocation,
                field(action, "request_digest")?,
                execution::permission_revision(db, &lease.session_id)?,
                lease.run_id,
                field(&op, "action_digest")?
            ])?;
        if !permitted {
            return Err(Error::outstanding());
        }
        Ok(())
    }

    /// Retrying a failed step does not undo its writes. Carry the changes
    /// forward only within this graph frame and iteration, never its verdict.
    pub(crate) fn review_actors(&self, db: &Connection, lease: &Lease) -> Result<Vec<String>> {
        let mut earlier = db.prepare_cached(
            "SELECT n.invocation_id FROM zeek_workflow_nodes n JOIN zeek_invocations i ON i.id=n.invocation_id
             JOIN zeek_invocations a ON a.id=? AND a.parent_id=i.parent_id AND a.ordinal>i.ordinal
             WHERE n.run_id=? AND n.generation=? AND n.node_id=? AND i.status='failed'
               AND json_extract(n.resolution_json,'$.retry_scope')=? ORDER BY i.ordinal"
        )?.query_map(params![self.invocation,lease.run_id,lease.generation,self.step.node,self.retry_scope],
            |r|r.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
        earlier.push(self.invocation.clone());
        Ok(earlier)
    }

    pub(crate) fn validate_pending(&self, db: &Connection, lease: &Lease) -> Result<()> {
        let (version, path, expected): (String, String, String) = db.prepare_cached(
            "SELECT n.version_id,json_extract(w.control_json,'$.stack[#-1].path'),n.request_digest
             FROM zeek_workflow_nodes n JOIN zeek_workflow_runs w
                ON w.run_id=n.run_id AND w.generation=n.generation
             WHERE n.run_id=? AND n.generation=? AND n.invocation_id=? AND n.actor_key=?
               AND n.node_id=? AND n.resolution_json IS NULL AND w.revision=?
               AND json_extract(w.control_json,'$.pending.key')=n.actor_key
               AND json_extract(w.control_json,'$.pending.version_id')=n.version_id
               AND json_extract(w.control_json,'$.pending.node_id')=n.node_id
               AND json_extract(w.control_json,'$.pending.digest')=n.request_digest"
        )?.query_row(params![lease.run_id,lease.generation,self.invocation,self.key,self.step.node,self.revision],
           |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?.ok_or_else(stale)?;
        let path: Value = serde_json::from_str(&path)?;
        if digest(&json!([self.step, self.binding, self.spec, path, version])) != expected {
            return Err(stale());
        }
        Ok(())
    }
    /// Untrusted output passes strict duplicate-key checks before the graph
    /// validates the exact node output schema and any downstream state writes.
    pub fn parse_output(&self, raw: &str) -> Answer {
        zeekagent_domain::strict_json(raw).map_or(Answer::Failed, |v| self.check_output(v))
    }
    pub fn check_output(&self, value: Value) -> Answer {
        if jsonschema::options()
            .with_draft(jsonschema::Draft::Draft202012)
            .build(&self.step.schema)
            .is_ok_and(|validator| validator.is_valid(&value))
        {
            Answer::Output(value)
        } else {
            Answer::Failed
        }
    }
}

fn finish(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    current: &Current,
    step: &Step,
) -> Result<Progress> {
    let done = step.action == Action::Completed;
    let id = current.flow_id()?;
    let reason = step.prompt.as_deref().unwrap_or("Workflow terminated.");
    let text = if done {
        step.input.to_string()
    } else {
        reason.to_owned()
    };
    let status = if done { "succeeded" } else { "failed" };
    let payload = json!({"output":step.input,"workflow_version_id":current.version});
    let message = conversations::append_message(
        db,
        req,
        conversations::NewMessage {
            session_id: &lease.session_id,
            turn_id: Some(&lease.turn_id),
            invocation_id: Some(id),
            attempt_id: None,
            role: "assistant",
            agent_name: Some("workflow"),
            status: "completed",
            source_ids: vec![],
            blocks: vec![json!({"type":"text","block_id":new_id("block"),"text":text,
            "tool_call_id":null,"tool_name":null,"artifact_id":null,"data":null})],
        },
    )?;
    let message_id = field(&message, "id")?;
    crate::emit(
        db,
        req,
        "message.completed",
        json!({"message_id":message_id,"content_digest":message["content_digest"],
        "message_url":format!("/api/v1/messages/{message_id}")}),
        json!({"run_id":lease.run_id,
        "session_id":lease.session_id,"turn_id":lease.turn_id,"generation":lease.generation,"invocation_id":id}),
    )?;
    execution::finish_invocation(db, req, lease, id, status, Some(&text), Some(payload))?;
    execution::record_disposition(
        db,
        req,
        lease,
        if done { "not_required" } else { "failed" },
        id,
        json!({"workflow_version_id":current.version,"schema_checked":done}),
    )?;
    execution::apply(
        db,
        req,
        lease,
        execution::Action::Finish {
            outcome: if done {
                execution::Outcome::Succeeded
            } else {
                execution::Outcome::Failed
            },
            reason: (!done).then_some(reason.to_owned()),
        },
    )?;
    Ok(Progress::Finished)
}

pub fn advance(db: &Connection, req: &Call, lease: &Lease) -> Result<Progress> {
    let mut current = Current::load(db, req, lease)?;
    if current.state["root"].is_null() {
        let inline = &current.state["inline"];
        let (key, parent, name) = if inline.is_object() {
            (
                field(inline, "root_key")?.to_owned(),
                Some(field(inline, "parent")?.to_owned()),
                field(inline, "name")?.to_owned(),
            )
        } else {
            (
                format!("workflow/root/{}", lease.generation),
                None,
                field(&lease.configuration["workflow"], "name")?.to_owned(),
            )
        };
        let root = execution::begin_invocation(
            db,
            req,
            lease,
            &execution::InvocationSpec {
                execution_key: key,
                kind: "workflow".into(),
                agent_ref: None,
                parent_id: parent,
                model_ref: None,
                task_id: None,
                title: Some(name),
            },
        )?;
        if !root.created {
            return Err(conflict());
        }
        current.state["root"] = root.snapshot["id"].clone();
    }
    let step = current.graph.next(&current.machine).map_err(convert)?;
    let unpause = current.state["resume"] == true;
    current.state["resume"] = json!(false);
    if !current.state["receipt"].is_null() {
        let receipt = current.state["receipt"].take();
        if receipt["node"] != step.node {
            return Err(conflict());
        }
        let result = current
            .graph
            .restore(&receipt["state"], field(&receipt, "digest")?)
            .map_err(convert)?;
        return current.publish_receipt(db, req, lease, &step, result);
    }
    if current.state["suspend_after"] == true {
        current.state["suspend_after"] = json!(false);
        return current.pause(db, req, lease, "Workflow step completed.");
    }
    if matches!(step.action, Action::Completed | Action::Terminated) {
        if current.path.as_array().is_none_or(Vec::is_empty) {
            if current.state["inline"].is_object() {
                current.state["result"] = json!({"output":step.input,
                    "status":if step.action==Action::Completed{"succeeded"}else{"failed"},
                    "reason":step.prompt.as_deref().unwrap_or("Workflow terminated.")});
                current.save(db, req, lease)?;
                return Ok(Progress::Finished);
            }
            return finish(db, req, lease, &current, &step);
        }
        current.state["stack"]
            .as_array_mut()
            .ok_or_else(conflict)?
            .pop();
        let mut parent = Current::restore(
            db,
            lease.workspace_id.as_deref(),
            current.revision,
            current.state,
            current.breakpoints,
        )?;
        let entry = parent.graph.next(&parent.machine).map_err(convert)?;
        if entry.action != Action::Subgraph {
            return Err(conflict());
        }
        let outcome = if step.action == Action::Completed {
            Answer::Output(step.input)
        } else {
            Answer::Failed
        };
        return parent.advance(db, req, lease, &entry, outcome);
    }
    let continuing = !current.state["waiting"].is_null() || !current.state["pending"].is_null();
    if !unpause && !continuing && current.breakpoint(&step.node, "before") {
        return current.pause(db, req, lease, "Before a workflow breakpoint.");
    }
    if !continuing {
        current.event(db, req, lease, &step, "execute", "started")?;
    }
    match step.action {
        Action::Automatic => current.advance(db, req, lease, &step, Answer::Automatic),
        Action::Approval | Action::Failure | Action::LoopLimit => {
            current.ask(db, req, lease, &step)
        }
        Action::Subgraph => {
            let id = field(&current.deps["bindings"][&step.node], "version_id")?;
            let mut path = current.path.clone();
            let list = path.as_array_mut().ok_or_else(conflict)?;
            if list.len() >= 63
                || current.state["stack"]
                    .as_array()
                    .ok_or_else(conflict)?
                    .iter()
                    .any(|row| row["version_id"] == id)
            {
                return Err(conflict());
            }
            list.push(json!(step.node));
            let (graph, _) = dependencies::verified(db, lease.workspace_id.as_deref(), id)?;
            let child = frame(id, &graph, step.input, path)?;
            current.state["stack"]
                .as_array_mut()
                .ok_or_else(conflict)?
                .push(child);
            current.increment("next")?;
            let mut selected = Current::restore(
                db,
                lease.workspace_id.as_deref(),
                current.revision,
                current.state,
                current.breakpoints,
            )?;
            selected.save(db, req, lease)?;
            Ok(Progress::Continue)
        }
        Action::Agent | Action::Tool => external(db, req, lease, current, step),
        _ => Err(conflict()),
    }
}

fn external(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    mut current: Current,
    step: Step,
) -> Result<Progress> {
    let key = current.actor_key(lease)?;
    let binding = current.deps["bindings"][&step.node].clone();
    let spec = current.graph.document()["nodes"][&step.node].clone();
    let fingerprint = digest(&json!([step, binding, spec, current.path, current.version]));
    let pending =
        json!({"key":key,"version_id":current.version,"node_id":step.node,"digest":fingerprint});
    let invocation = if current.state["pending"].is_null() {
        current.state["pending"] = pending;
        current.save(db, req, lease)?;
        let invocation = execution::begin_invocation(
            db,
            req,
            lease,
            &execution::InvocationSpec {
                execution_key: key.clone(),
                kind: "workflow".into(),
                agent_ref: spec["agent_ref"].as_str().map(String::from),
                parent_id: (step.action == Action::Agent).then_some(current.flow_id()?.into()),
                model_ref: binding["model_ref"].as_str().map(String::from),
                task_id: None,
                title: Some(step.node.clone()),
            },
        )?;
        if !invocation.created {
            return Err(conflict());
        }
        let id = field(&invocation.snapshot, "id")?;
        db.execute(
            "INSERT INTO zeek_workflow_nodes(invocation_id,run_id,generation,version_id,actor_key,
            node_id,request_digest) VALUES(?,?,?,?,?,?,?)",
            params![
                id,
                lease.run_id,
                lease.generation,
                current.version,
                key,
                step.node,
                fingerprint
            ],
        )?;
        id.to_owned()
    } else {
        if current.state["pending"] != pending || step.action != Action::Tool {
            return Err(Error::outstanding());
        }
        db.prepare_cached(
            "SELECT n.invocation_id FROM zeek_workflow_nodes n JOIN zeek_operations o ON o.run_id=n.run_id
                AND o.generation=n.generation AND o.logical_key=n.actor_key
                AND json_extract(o.snapshot_json,'$.invocation_id')=n.invocation_id
             WHERE n.run_id=? AND n.generation=? AND n.actor_key=? AND n.request_digest=? AND n.resolution_json IS NULL
              AND o.status='not_started' AND EXISTS(SELECT 1 FROM zeek_approvals a WHERE a.operation_id=o.id
                 AND a.status IN ('approved','rejected'))"
        )?.query_row(params![lease.run_id,lease.generation,key,fingerprint],|r|r.get::<_,String>(0))
          .optional()?.ok_or_else(Error::outstanding)?
    };
    let (_, parents) = current.state["stack"]
        .as_array()
        .and_then(|rows| rows.split_last())
        .ok_or_else(conflict)?;
    let retry_scope = digest(&json!([
        current.flow_id()?,
        parents,
        current.version,
        current.path,
        current.machine.superstep(),
        step.node
    ]));
    Ok(Progress::Execute(Box::new(Work {
        invocation,
        key,
        step,
        spec,
        binding,
        revision: current.revision,
        retry_scope,
    })))
}

pub fn complete(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    work: Work,
    answer: Answer,
) -> Result<Progress> {
    complete_reviewed(db, req, lease, work, answer, None)
}

pub fn complete_reviewed(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    work: Work,
    mut answer: Answer,
    review: Option<crate::verification::Evaluated>,
) -> Result<Progress> {
    let mut current = Current::load(db, req, lease)?;
    if current.revision != work.revision
        || current.state["pending"]["key"] != work.key
        || current.graph.next(&current.machine).map_err(convert)? != work.step
    {
        return Err(stale());
    }
    work.validate_pending(db, lease)?;
    if work.step.action == Action::Tool
        && let Answer::Output(value) = &answer
    {
        work.check_tool_receipt(db, lease, value)?;
    }
    if work.step.action == Action::Agent
        && crate::delegations::workflow_tasks_pending(db, lease, &work.invocation)?
    {
        return Err(Error::outstanding());
    }
    let assessment = crate::verification::workflow::settle(db, req, lease, &work, &answer, review)?;
    if assessment.as_ref().is_some_and(|a| a["status"] != "passed") {
        answer = Answer::Failed;
    }
    let mut result = match &answer {
        Answer::Output(v) => json!({"output":v}),
        Answer::Failed => json!({"error":"workflow_node_failed"}),
        _ => return Err(Error::outstanding()),
    };
    if let Some(assessment) = assessment {
        result["verification"] = assessment;
    }
    let mut resolution = result.clone();
    if work.step.action == Action::Agent && matches!(answer, Answer::Failed) {
        resolution["retry_scope"] = json!(work.retry_scope);
    }
    if db.execute(
        "UPDATE zeek_workflow_nodes SET resolution_json=? WHERE run_id=? AND generation=? AND invocation_id=?
          AND actor_key=? AND resolution_json IS NULL AND request_digest=?",
        params![resolution.to_string(),lease.run_id,lease.generation,work.invocation,work.key,
            current.state["pending"]["digest"].as_str()]
    )?!=1{return Err(stale())}
    let status = if matches!(answer, Answer::Failed) {
        "failed"
    } else {
        "succeeded"
    };
    execution::finish_invocation(db, req, lease, &work.invocation, status, None, Some(result))?;
    current.advance(db, req, lease, &work.step, answer)
}
