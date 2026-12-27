//! Idempotent invocation and attempt identities. A repeated registration is
//! a lookup, never a second authorization to start an external operation.
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{Lease, conflict, field, runs::Run, usage};
use crate::{Call, Error, Result, emit, new_id};

pub struct Registered {
    pub snapshot: Value,
    pub created: bool,
}

pub struct InvocationSpec {
    pub execution_key: String,
    pub kind: String,
    pub agent_ref: Option<String>,
    pub model_ref: Option<String>,
    pub parent_id: Option<String>,
    pub task_id: Option<String>,
    pub title: Option<String>,
}

impl InvocationSpec {
    /// A recovered actor retains the exact historical identity. A new
    /// generation always receives the ordinary native binding.
    pub fn active_main(owner: &Lease, model_ref: &str) -> Self {
        let mut spec = Self::main(&format!("main/{}", owner.generation), model_ref);
        let anchor = &owner.configuration["historical_boundary"];
        if anchor["generation"] == owner.generation {
            spec.agent_ref = anchor["agent_ref"].as_str().map(str::to_owned);
            spec.title = anchor["title"].as_str().map(str::to_owned);
        }
        spec
    }

    pub fn main(key: &str, model_ref: &str) -> Self {
        Self {
            execution_key: key.to_owned(),
            kind: "main_agent".into(),
            agent_ref: None,
            model_ref: Some(model_ref.to_owned()),
            parent_id: None,
            task_id: None,
            title: None,
        }
    }
}

pub struct AttemptSpec {
    pub execution_key: String,
    pub invocation_id: String,
    pub kind: String,
    pub parent_attempt_id: Option<String>,
    pub model_ref: Option<String>,
    public_call: Option<Value>,
}

impl AttemptSpec {
    pub fn model(invocation_id: &str, key: &str, model_ref: &str) -> Self {
        Self {
            execution_key: key.to_owned(),
            invocation_id: invocation_id.to_owned(),
            kind: "model".into(),
            parent_attempt_id: None,
            model_ref: Some(model_ref.to_owned()),
            public_call: None,
        }
    }
    pub fn tool(invocation_id: &str, key: &str) -> Self {
        Self {
            execution_key: key.to_owned(),
            invocation_id: invocation_id.to_owned(),
            kind: "tool".into(),
            parent_attempt_id: None,
            model_ref: None,
            public_call: None,
        }
    }

    /// Keep the provider's identifier and visible alias. Arguments and observations
    /// belong to messages, not to broadly subscribed progress streams.
    pub fn for_call(self, call_id: &str, name: &str) -> Self {
        self.bind_call(call_id, name, None)
    }

    pub(crate) fn bind_call(mut self, call_id: &str, name: &str, operation: Option<&str>) -> Self {
        self.public_call = Some(json!({
            "tool_call_id":call_id,"tool_name":name,"operation_id":operation
        }));
        self
    }
}

fn key_valid(value: &str) -> bool {
    !value.trim().is_empty() && value.chars().count() <= 1024
}

fn mismatch() -> Error {
    conflict("This execution identity was already used with a different binding.")
}

pub(super) fn invocation(db: &Connection, run: &Run, id: &str) -> Result<Value> {
    let raw:String=db.query_row(
        "SELECT snapshot_json FROM zeek_invocations WHERE id=? AND run_id=? AND generation=?
         AND json_extract(snapshot_json,'$.run_id')=run_id AND json_extract(snapshot_json,'$.id')=id
         AND json_extract(snapshot_json,'$.generation')=generation AND json_extract(snapshot_json,'$.version')=version
         AND json_extract(snapshot_json,'$.status')=status AND json_extract(snapshot_json,'$.parent_id') IS parent_id",
        params![id,run.id,run.generation],|r|r.get(0)
    ).optional()?.ok_or_else(mismatch)?;
    Ok(serde_json::from_str(&raw)?)
}

pub fn begin_invocation(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    spec: &InvocationSpec,
) -> Result<Registered> {
    let run = Run::leased(db, req, lease)?;
    run.current_authority(db)?;
    let selected = if spec.kind == "workflow" && spec.parent_id.is_some() {
        spec.model_ref == crate::workflows::expected_model(db, lease, &spec.execution_key)?
    } else if spec.kind == "subagent"
        && let Some(parent) = spec.parent_id.as_deref()
        && invocation(db, &run, parent)?["kind"] == "workflow"
    {
        let pinned = crate::workflows::delegation(db, lease, parent)?;
        spec.model_ref.as_deref() == Some(field(&pinned.binding, "model_ref")?)
    } else if spec.kind == "command_check"
        && spec.agent_ref.as_deref() == Some(crate::verification::workflow::REVIEWER)
    {
        crate::verification::workflow::validate_spec(db, lease, spec)?
    } else {
        spec.model_ref
            .as_ref()
            .is_none_or(|model| run.config["model_ref"] == *model)
    };
    if !key_valid(&spec.execution_key)
        || !matches!(
            spec.kind.as_str(),
            "main_agent" | "workflow" | "subagent" | "command_check"
        )
        || !selected
    {
        return Err(Error::invalid("Invalid agent execution binding."));
    }
    let current: Option<String> = db
        .query_row(
            "SELECT id FROM zeek_invocations WHERE run_id=? AND execution_key=?",
            [&run.id, &spec.execution_key],
            |r| r.get(0),
        )
        .optional()?;
    if crate::verification::self_directed(&run.config) {
        let permitted =
            match spec.kind.as_str() {
                "main_agent" => spec.parent_id.is_none()
                    && spec.task_id.is_none()
                    && spec.agent_ref.is_none()
                    && (current.is_some()
                        || !db
                            .prepare_cached(
                                "SELECT 1 FROM zeek_invocations WHERE run_id=? AND generation=?",
                            )?
                            .exists(params![run.id, run.generation])?),
                "workflow" => crate::workflows::owns_control_step(db, lease, spec)?,
                _ => false,
            };
        if !permitted {
            return Err(Error::new(
                403,
                "permission_denied",
                "Minimal execution permits only the owning workspace agent.",
            ));
        }
    }
    if run.config["harness"]["mode"] == "sim" && spec.kind == "subagent" {
        return Err(Error::new(
            403,
            "permission_denied",
            "Sim cannot delegate a development task.",
        ));
    }
    if let Some(id) = current {
        let snapshot = invocation(db, &run, &id)?;
        if snapshot["agent_ref"].as_str() != spec.agent_ref.as_deref()
            || snapshot["model_ref"].as_str() != spec.model_ref.as_deref()
            || snapshot["parent_id"].as_str() != spec.parent_id.as_deref()
            || snapshot["task_id"].as_str() != spec.task_id.as_deref()
            || snapshot["title"].as_str() != spec.title.as_deref()
            || snapshot["kind"] != spec.kind
        {
            return Err(mismatch());
        }
        return Ok(Registered {
            snapshot,
            created: false,
        });
    }
    let depth = if let Some(parent) = spec.parent_id.as_deref() {
        let owner = invocation(db, &run, parent)?;
        if owner["status"] != "running" {
            return Err(mismatch());
        }
        owner["depth"]
            .as_u64()
            .and_then(|n| n.checked_add(1))
            .ok_or_else(mismatch)?
    } else {
        0
    };
    let id = new_id("invocation");
    let debug = if spec.kind == "workflow" {
        json!(["events"])
    } else {
        json!(["events", "context"])
    };
    let snapshot = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,"run_id":run.id,
        "parent_id":spec.parent_id,"kind":spec.kind,"agent_ref":spec.agent_ref,"task_id":spec.task_id,
        "title":spec.title,"depth":depth,"generation":run.generation,"status":"running",
        "model_ref":spec.model_ref,"summary":null,"structured_result":null,"artifact_ids":[],
        "usage":usage::empty(),"debug_capabilities":debug
    });
    db.execute(
        "INSERT INTO zeek_invocations(id,version,created_at,updated_at,run_id,parent_id,ordinal,execution_key,
            generation,status,snapshot_json)
         SELECT ?1,1,?2,?2,?3,?4,coalesce(max(ordinal),0)+1,?5,?6,'running',?7
         FROM zeek_invocations WHERE run_id=?3",
        params![id,req.now,run.id,spec.parent_id,spec.execution_key,run.generation,snapshot.to_string()]
    )?;
    Ok(Registered {
        snapshot,
        created: true,
    })
}

pub fn finish_invocation(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    id: &str,
    status: &str,
    summary: Option<&str>,
    structured_result: Option<Value>,
) -> Result<Value> {
    let run = Run::leased(db, req, lease)?;
    let mut row = invocation(db, &run, id)?;
    let details = structured_result.unwrap_or(Value::Null);
    if !matches!(
        status,
        "succeeded"
            | "failed"
            | "cancelled"
            | "paused"
            | "waiting_input"
            | "waiting_approval"
            | "recovery_required"
    ) || !details.is_null() && !details.is_object()
    {
        return Err(Error::invalid("Invalid invocation outcome."));
    }
    if row["status"] == status
        && row["summary"].as_str() == summary
        && row["structured_result"] == details
    {
        return Ok(row);
    }
    if row["status"]!="running" || db.prepare_cached(
        "SELECT 1 FROM zeek_attempts WHERE run_id=?1 AND invocation_id=?2 AND status='running'
         UNION ALL SELECT 1 FROM zeek_invocations WHERE run_id=?1 AND parent_id=?2
              AND status NOT IN ('succeeded','failed','cancelled') LIMIT 1"
    )?.exists([&run.id,id])? {
        return Err(conflict("An invocation must settle its own attempts and children before closing."));
    }
    if row["kind"] == "workflow"
        && row["parent_id"].is_string()
        && status == "succeeded"
        && details.get("artifact_ids").is_some()
    {
        // Only the producer's completed output can populate the invocation
        // attachment list. Never promote arbitrary structured model data.
        let op = crate::effects::registered(
            db,
            crate::effects::Owner::Run(lease),
            &format!("workflow/output/{id}"),
        )?
        .ok_or_else(mismatch)?;
        let output = field(&op["result"], "artifact_id")?;
        let artifact = crate::artifacts::get_for_session(db, output, &lease.session_id)?;
        let origin = &artifact["origin"];
        if op["status"] != "succeeded"
            || op["generation"] != lease.generation
            || op["invocation_id"] != id
            || op["normalized_action"]["tool"] != "workflow_output"
            || op["normalized_action"]["version_id"] != details["workflow_version_id"]
            || details["invocation_id"] != id
            || details["artifact_ids"] != json!([output])
            || artifact["status"] != "ready"
            || origin["kind"] != "workflow"
            || origin["operation_id"] != op["id"]
            || origin["invocation_id"] != id
        {
            return Err(mismatch());
        }
        row["artifact_ids"] = json!([output]);
    }
    let version = row["version"].as_i64().ok_or_else(mismatch)?;
    row["version"] = json!(version.checked_add(1).ok_or_else(mismatch)?);
    row["updated_at"] = json!(req.now);
    row["status"] = json!(status);
    row["summary"] = json!(summary);
    if row["kind"] == "workflow" && details["verification"].is_object() {
        let check = &details["verification"];
        let child = invocation(db, &run, field(check, "invocation_id")?)?;
        if !crate::verification::workflow::is_reviewer(&child)
            || child["parent_id"] != id
            || child["status"] != status
            || child["usage"] != check["usage"]
            || child["structured_result"]["assessment"]["version"] != check["version"]
            || child["structured_result"]["assessment"]["status"] != check["status"]
        {
            return Err(mismatch());
        }
        row["phases"] = json!([{
            "phase":"verify","status":if check["status"]=="passed" {"completed"} else {"failed"},
            "generation":lease.generation,"iteration":0,"reason":null,"usage":check["usage"],
            "details":{"invocation_id":check["invocation_id"],"version":check["version"],"status":check["status"]},
            "intent":null
        }]);
    }
    row["structured_result"] = details;
    if db.execute(
        "UPDATE zeek_invocations SET status=?,version=version+1,updated_at=?,snapshot_json=?
         WHERE id=? AND run_id=? AND generation=? AND version=? AND status='running'",
        params![
            status,
            req.now,
            row.to_string(),
            id,
            run.id,
            run.generation,
            version
        ],
    )? != 1
    {
        return Err(mismatch());
    }
    Ok(row)
}

pub(super) fn attempt(db: &Connection, run: &Run, id: &str) -> Result<Value> {
    let raw:String=db.query_row(
        "SELECT a.snapshot_json FROM zeek_attempts a JOIN zeek_invocations i ON i.id=a.invocation_id
         WHERE a.id=? AND a.run_id=? AND i.run_id=a.run_id AND i.generation=?
         AND json_extract(a.snapshot_json,'$.id')=a.id AND json_extract(a.snapshot_json,'$.run_id')=a.run_id
         AND json_extract(a.snapshot_json,'$.version')=a.version AND json_extract(a.snapshot_json,'$.kind')=a.kind
         AND json_extract(a.snapshot_json,'$.status')=a.status
         AND json_extract(a.snapshot_json,'$.invocation_id')=a.invocation_id
         AND json_extract(a.snapshot_json,'$.parent_attempt_id') IS a.parent_attempt_id",
        params![id,run.id,run.generation],|r|r.get(0)
    ).optional()?.ok_or_else(mismatch)?;
    Ok(serde_json::from_str(&raw)?)
}

/// An attempt can fail after an operation has a definitive receipt, or while
/// its outcome is still unknown. Only the matching effect can tell them apart.
fn visible_tool_status(
    db: &Connection,
    run: &Run,
    row: &Value,
    begin: bool,
) -> Result<Option<&'static str>> {
    let Some(id) = row["tool_execution"]["operation_id"].as_str() else {
        return Ok((!begin).then_some(if row["status"] == "succeeded" {
            "succeeded"
        } else {
            "failed"
        }));
    };
    let effect = db
        .prepare_cached(
            "SELECT status, json_extract(snapshot_json,'$.normalized_action.kind')
         FROM zeek_operations WHERE id=? AND run_id=? AND generation=?
           AND json_extract(snapshot_json,'$.invocation_id')=?",
        )?
        .query_row(
            params![id, run.id, run.generation, field(row, "invocation_id")?],
            |r| Ok((r.get::<_, String>(0)?, r.get::<_, Option<String>>(1)?)),
        )
        .optional()?;
    let Some((state, kind)) = effect else {
        return Ok((!begin).then_some("unknown"));
    };
    // A physical MCP round may only have returned a question. Expose the
    // dispatch and any uncertainty, but reserve success for the logical call.
    if begin {
        return Ok((kind.as_deref() != Some("mcp_tool")).then_some("running"));
    }
    let status = match state.as_str() {
        "succeeded" => "succeeded",
        "failed" => "failed",
        _ => "unknown",
    };
    Ok((kind.as_deref() != Some("mcp_round") || status == "unknown").then_some(status))
}

fn event(db: &Connection, req: &Call, run: &Run, row: &Value, begin: bool) -> Result<()> {
    let mut scope = run.scope();
    scope["invocation_id"] = row["invocation_id"].clone();
    scope["attempt_id"] = row["id"].clone();
    let attempt = |kind| {
        emit(
            db,
            req,
            kind,
            json!({
                "attempt_id":row["id"],"kind":row["kind"],
                "attempt_number":row["attempt_number"],"status":row["status"]
            }),
            scope.clone(),
        )
    };
    if begin {
        attempt("attempt.started")?;
    }
    let progress = &row["tool_execution"];
    // Never announce a running effect for a locally rejected proposal. Tool
    // attempts without a public model call (e.g. a Git probe) stay private.
    if row["kind"] == "tool"
        && progress.is_object()
        && let Some(status) = visible_tool_status(db, run, row, begin)?
    {
        emit(
            db,
            req,
            "tool.execution",
            json!({
                "tool_call_id":field(progress,"tool_call_id")?,
                "tool_name":field(progress,"tool_name")?,
                "operation_id":progress["operation_id"].as_str(),
                "status":status,
            }),
            scope.clone(),
        )?;
    }
    if !begin {
        attempt("attempt.finished")?;
    }
    Ok(())
}

pub fn begin_attempt(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    spec: &AttemptSpec,
) -> Result<Registered> {
    begin_bound_attempt(db, req, lease, spec, None)
}

pub(crate) fn begin_bound_attempt(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    spec: &AttemptSpec,
    fallback: Option<&crate::inference::run::Fallback>,
) -> Result<Registered> {
    let run = Run::leased(db, req, lease)?;
    run.current_authority(db)?;
    if !key_valid(&spec.execution_key)
        || !matches!(spec.kind.as_str(), "graph" | "model" | "tool")
        || spec.kind != "model" && (spec.model_ref.is_some() || fallback.is_some())
        || spec.public_call.as_ref().is_some_and(|call| {
            spec.kind != "tool"
                || !call["tool_call_id"]
                    .as_str()
                    .is_some_and(|id| !id.trim().is_empty())
                || !call["tool_name"]
                    .as_str()
                    .is_some_and(|name| !name.trim().is_empty())
        })
    {
        return Err(Error::invalid("Invalid attempt identity."));
    }
    let own = invocation(db, &run, &spec.invocation_id)?;
    let model = if spec.kind == "model" {
        let selected = spec
            .model_ref
            .as_deref()
            .or_else(|| own["model_ref"].as_str())
            .ok_or_else(mismatch)?;
        let pinned = crate::workflows::actor_binding(db, lease, &spec.invocation_id)?;
        let primary = &pinned.as_ref().unwrap_or(&run.config)["model_ref"];
        if own["model_ref"] != *primary {
            return Err(mismatch());
        }
        if let Some(proof) = fallback {
            if pinned.is_some()
                || !own["parent_id"].is_null()
                || own["kind"] != "main_agent"
                || spec.parent_attempt_id.is_some()
                || primary == selected
                || !proof.matches(lease, &spec.invocation_id, &spec.execution_key, selected)
            {
                return Err(mismatch());
            }
            proof.verify(db)?;
        } else if primary != selected {
            return Err(mismatch());
        }
        Some(selected)
    } else {
        None
    };
    let found: Option<String> = db
        .query_row(
            "SELECT id FROM zeek_attempts WHERE run_id=? AND execution_key=?",
            [&run.id, &spec.execution_key],
            |r| r.get(0),
        )
        .optional()?;
    if let Some(id) = found {
        let snapshot = attempt(db, &run, &id)?;
        if snapshot["invocation_id"] != spec.invocation_id
            || snapshot["kind"] != spec.kind
            || snapshot["parent_attempt_id"].as_str() != spec.parent_attempt_id.as_deref()
            || snapshot["model_ref"].as_str() != model
            || snapshot.get("tool_execution") != spec.public_call.as_ref()
        {
            return Err(mismatch());
        }
        return Ok(Registered {
            snapshot,
            created: false,
        });
    }
    if own["status"] != "running" {
        return Err(mismatch());
    }
    if let Some(id) = spec.parent_attempt_id.as_deref()
        && attempt(db, &run, id)?["status"] != "running"
    {
        return Err(mismatch());
    }
    let number: i64 = db.query_row(
        "SELECT coalesce(max(attempt_number),0)+1 FROM zeek_attempts
         WHERE run_id=? AND invocation_id=? AND kind=?",
        [&run.id, &spec.invocation_id, &spec.kind],
        |r| r.get(0),
    )?;
    let id = new_id("attempt");
    let mut snapshot = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,"run_id":run.id,
        "invocation_id":spec.invocation_id,"parent_attempt_id":spec.parent_attempt_id,
        "kind":spec.kind,"attempt_number":number,"model_ref":model,"status":"running","error":null
    });
    if let Some(call) = &spec.public_call {
        snapshot["tool_execution"] = call.clone();
    }
    db.execute(
        "INSERT INTO zeek_attempts(id,version,created_at,updated_at,run_id,invocation_id,parent_attempt_id,
            ordinal,execution_key,kind,attempt_number,status,snapshot_json)
         SELECT ?1,1,?2,?2,?3,?4,?5,coalesce(max(ordinal),0)+1,?6,?7,?8,'running',?9
         FROM zeek_attempts WHERE run_id=?3",
        params![id,req.now,run.id,spec.invocation_id,spec.parent_attempt_id,spec.execution_key,spec.kind,
            number,snapshot.to_string()]
    )?;
    event(db, req, &run, &snapshot, true)?;
    Ok(Registered {
        snapshot,
        created: true,
    })
}

pub fn finish_attempt(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    id: &str,
    status: &str,
    usage: Option<Value>,
    error: Option<Value>,
) -> Result<Value> {
    let mut run = Run::leased(db, req, lease)?;
    finish_owned(db, req, &mut run, id, status, usage, error)
}

pub(super) fn lose_attempt(db: &Connection, req: &Call, run: &mut Run, id: &str) -> Result<Value> {
    finish_owned(db, req, run, id, "failed", None, None)
}

fn finish_owned(
    db: &Connection,
    req: &Call,
    run: &mut Run,
    id: &str,
    status: &str,
    usage: Option<Value>,
    error: Option<Value>,
) -> Result<Value> {
    let mut row = attempt(db, run, id)?;
    let diagnostic = error.unwrap_or(Value::Null);
    if !matches!(status, "succeeded" | "failed" | "cancelled")
        || !diagnostic.is_null() && (!diagnostic.is_object() || status == "succeeded")
        || row["kind"] != "model" && usage.is_some()
    {
        return Err(Error::invalid("Invalid attempt result or usage."));
    }
    let actual = usage::measured(usage.as_ref())?;
    let measured = row["kind"] == "model";
    if row["status"] == status && row["error"] == diagnostic {
        if measured {
            let saved: String = db.query_row(
                "SELECT usage_json FROM zeek_usage_records WHERE attempt_id=? AND run_id=?",
                [id, &run.id],
                |r| r.get(0),
            )?;
            if serde_json::from_str::<Value>(&saved)? != actual {
                return Err(mismatch());
            }
        }
        return Ok(row);
    }
    if row["status"] != "running"
        || db
            .prepare_cached(
                "SELECT 1 FROM zeek_attempts WHERE parent_attempt_id=? AND status='running'",
            )?
            .exists([id])?
    {
        return Err(mismatch());
    }
    let own = invocation(db, run, field(&row, "invocation_id")?)?;
    let version = row["version"].as_i64().ok_or_else(mismatch)?;
    row["status"] = json!(status);
    row["version"] = json!(version.checked_add(1).ok_or_else(mismatch)?);
    row["updated_at"] = json!(req.now);
    row["error"] = diagnostic;
    if measured {
        row["output_performance"] = super::metrics::performance(db, &row, &actual)?;
    }
    if db.execute(
        "UPDATE zeek_attempts SET status=?,version=version+1,updated_at=?,snapshot_json=?
         WHERE id=? AND run_id=? AND version=? AND status='running'",
        params![status, req.now, row.to_string(), id, run.id, version],
    )? != 1
    {
        return Err(mismatch());
    }
    if measured {
        usage::record(db, req, run, &own, &row, actual)?;
    }
    event(db, req, run, &row, false)?;
    Ok(row)
}

pub fn get_invocation(db: &Connection, id: &str) -> Result<Value> {
    let (run,raw):(String,String)=db.query_row(
        "SELECT run_id,snapshot_json FROM zeek_invocations WHERE id=?
         AND json_extract(snapshot_json,'$.id')=id AND json_extract(snapshot_json,'$.run_id')=run_id",
        [id],|row|Ok((row.get(0)?,row.get(1)?))
    ).optional()?.ok_or_else(Error::missing)?;
    crate::visible_run(db, &run)?;
    Ok(serde_json::from_str(&raw)?)
}

pub fn get_attempt(db: &Connection, id: &str) -> Result<Value> {
    let (run,raw):(String,String)=db.query_row(
        "SELECT run_id,snapshot_json FROM zeek_attempts WHERE id=?
          AND json_extract(snapshot_json,'$.id')=id AND json_extract(snapshot_json,'$.run_id')=run_id",
        [id],|row|Ok((row.get(0)?,row.get(1)?))
    ).optional()?.ok_or_else(Error::missing)?;
    crate::visible_run(db, &run)?;
    Ok(serde_json::from_str(&raw)?)
}
