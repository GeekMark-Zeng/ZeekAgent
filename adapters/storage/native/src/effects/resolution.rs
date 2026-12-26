//! Human reconciliation records an observed result. It cannot mint a model
//! response, an execution receipt, an approval or a verification pass.
use super::{conflict, ledger, mcp::reconciliation as mcp};
use crate::{Call, Error, Reply, Result, artifacts, emit, new_id};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{collections::BTreeMap, path::Path};

fn changed() -> Error {
    conflict("Reconcile only the current unknown operation and its exact action.")
}

fn checked(db: &Connection, req: &Call) -> Result<Value> {
    let op = ledger::get(
        db,
        req.parameter("operation_id").ok_or_else(Error::missing)?,
    )?;
    if req.version.is_none() || req.body["expected_version"] != json!(req.version) {
        return Err(Error::invalid("If-Match must match the expected version."));
    }
    if req.version != op["version"].as_i64() {
        return Err(Error::new(
            412,
            "version_conflict",
            "The operation changed.",
        ));
    }
    if op["status"] != "unknown"
        || op["action_digest"] != req.body["action_digest"]
        || req.body["database_epoch"]
            .as_str()
            .is_some_and(|e| e != req.epoch)
    {
        return Err(changed());
    }
    Ok(op)
}

fn metadata(db: &Connection, op: &Value, id: &str) -> Result<Value> {
    let doc = artifacts::get(db, id)?;
    let origin = &doc["origin"];
    if doc["status"] != "ready"
        || ["run_id", "job_id"]
            .iter()
            .any(|k| origin[k].is_string() && origin[k] != op[k])
        || origin["generation"].is_number() && origin["generation"] != op["generation"]
    {
        return Err(Error::missing());
    }
    if let Some(owner) = origin["session_id"].as_str()
        && !db
            .prepare_cached("SELECT 1 FROM zeek_runs WHERE id=? AND session_id=?")?
            .exists(params![op["run_id"].as_str(), owner])?
    {
        return Err(Error::missing());
    }
    Ok(doc)
}

/// Read and verify blobs off the writer. Recheck visibility, owners and
/// current digests in the mutation before pinning them.
pub fn prepare_resolution(db: &Connection, req: &mut Call, profile: &Path) -> Result<()> {
    let op = checked(db, req)?;
    let ids = req.body["evidence_artifact_ids"]
        .as_array()
        .filter(|v| !v.is_empty())
        .ok_or_else(|| Error::invalid("Supply reconciliation evidence."))?;
    let mut verified = BTreeMap::new();
    let selected = mcp::selected(&op, req)?;
    let mut receipt = None;
    for id in ids
        .iter()
        .map(Value::as_str)
        .chain(selected.as_deref().map(Some))
    {
        let id = id.ok_or_else(Error::missing)?;
        if verified.contains_key(id) {
            continue;
        }
        let doc = metadata(db, &op, id)?;
        let size = doc["byte_length"].as_u64().ok_or_else(Error::missing)?;
        let bytes = artifacts::load_blob(
            profile,
            doc["digest"].as_str().ok_or_else(Error::missing)?,
            size,
            size,
        )?;
        if selected.as_deref() == Some(id) {
            receipt = Some(mcp::verify(db, &op, &req.body["result"], &doc, &bytes)?);
        }
        verified.insert(id, doc);
    }
    req.prepared = json!({"operation":op,"artifacts":verified,"mcp_receipt":receipt});
    Ok(())
}

fn settle_process(db: &Connection, req: &Call, op: &Value, status: &str) -> Result<()> {
    let Some((raw, receipt)) = db
        .prepare_cached(
            "SELECT p.snapshot_json,l.receipt_json FROM zeek_processes p
        LEFT JOIN zeek_launches l ON p.id=l.process_id WHERE p.operation_id=?",
        )?
        .query_row([op["id"].as_str()], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, Option<String>>(1)?))
        })
        .optional()?
    else {
        return Ok(());
    };
    let mut proc: Value = serde_json::from_str(&raw)?;
    let recorded = receipt
        .as_deref()
        .map(serde_json::from_str::<Value>)
        .transpose()?;
    if proc["operation_id"] != op["id"]
        || proc["run_id"] != op["run_id"]
        || matches!(
            proc["status"].as_str(),
            Some("running" | "starting" | "stopping")
        )
    {
        return Err(changed());
    }
    // An external note is never valid evidence that an automated test passed.
    if status == "succeeded"
        && (proc["status"] != "exited"
            || recorded.as_ref() != Some(&req.body["result"])
            || req.body["result"]["exit_code"] != proc["exit_code"])
    {
        return Err(Error::invalid("A matching process receipt is required."));
    }
    if status == "not_started"
        && recorded
            .as_ref()
            .is_some_and(|v| v["exit_code"].is_number())
    {
        return Err(changed());
    }
    if proc["status"] == "recovery_required" {
        if op["normalized_action"]["kind"] == "container_command"
            && !recorded.as_ref().is_some_and(|proof| {
                proof["kind"] == "container_removed"
                    && proof["operation_id"] == op["id"]
                    && proof["process_id"] == proc["id"]
                    && proof["environment"] == op["execution_context"]["environment_id"]
            })
        {
            return Err(conflict(
                "Confirm removal of the original container before closing this operation.",
            ));
        }
        if db
            .prepare_cached("SELECT 1 FROM zeek_runs WHERE id=? AND worker_owner IS NOT NULL")?
            .exists([op["run_id"].as_str()])?
        {
            return Err(changed());
        }
        proc["finished_at"] = json!(req.now);
        proc["termination_reason"] = json!("error");
        super::processes::advance(db, req, &mut proc, "failed")?;
    }
    Ok(())
}

fn result(db: &Connection, req: &Call, op: &Value, status: &str) -> Result<Value> {
    let id = op["id"].as_str().ok_or_else(changed)?;
    let tool = op["normalized_action"]["tool"].as_str().unwrap_or_default();
    let adapter = op["normalized_action"]["adapter"]
        .as_str()
        .unwrap_or_default();
    if op["normalized_action"]["kind"] == "mcp_round" && status == "succeeded" {
        return mcp::result(db, req, op);
    }
    if op["normalized_action"]["kind"] == "mcp_connection" {
        return super::job::resolve_startup(db, op, status, &req.body["result"]);
    }
    if super::external::recorded(op) {
        return super::external::resolve(db, req, op, status);
    }
    if status != "failed"
        && (op["normalized_action"]["execution_scope"] == "command_snapshot"
            || op["normalized_action"]["kind"] == "container_command"
            || op["normalized_action"]["kind"] == "command_publication"
            || op["target"]["command_publication_id"].is_string())
    {
        return Err(Error::invalid(
            "An interrupted command publication must be reconciled and aborted before starting a new request.",
        ));
    }
    // An interrupted native proposal may already have mutated a repository,
    // removed part of a tree or consumed a search credit. A note can close
    // the incident, but cannot mint a receipt or reinstate a spent permit.
    if op["run_id"].is_string()
        && status != "failed"
        && (matches!(
            adapter,
            "delete_directory" | "git_commit" | "git_push" | "git_pull" | "web_search"
        ) || adapter.starts_with("mcp_tool_"))
    {
        return Err(Error::invalid(
            "Without the original execution receipt, reconcile the actual state and abort the interrupted action.",
        ));
    }
    settle_process(db, req, op, status)?;
    if status != "succeeded" {
        return Ok(Value::Null);
    }
    let input = &req.body["result"];
    #[cfg(windows)]
    if op["normalized_action"]["kind"] == "git" && op["job_id"].is_string() {
        crate::conversations::git_jobs::validate_receipt(op, input)?;
        return Ok(input.clone());
    }
    if db
        .prepare_cached("SELECT 1 FROM zeek_file_intents WHERE operation_id=?")?
        .exists([id])?
    {
        let stored = super::file_result(db, id)?;
        if input != &stored {
            return Err(Error::invalid(
                "The file result does not match the original write intent.",
            ));
        }
        return Ok(stored);
    }
    if matches!(
        tool,
        "write_file"
            | "edit_file"
            | "delete_file"
            | "delete_directory"
            | "apply_task_changes"
            | "apply_command_changes"
            | "apply_publication_file"
    ) {
        return Err(Error::invalid("A trusted file receipt is required."));
    }
    if tool == "model_request" {
        // Only the provider journal can supply text, usage or tool proposals.
        if !input.is_null() {
            return Err(Error::invalid(
                "A model response cannot be supplied manually.",
            ));
        }
        return Ok(json!({"reconciled":true,"response_available":false}));
    }
    if !input.is_null() {
        let Some(artifact) = input["artifact_id"].as_str() else {
            return Err(Error::invalid("Expected the original result artifact."));
        };
        let doc = &req.prepared["artifacts"][artifact];
        if doc["origin"]["operation_id"] != id || input["digest"] != doc["digest"] {
            return Err(changed());
        }
        return Ok(json!({"artifact_id":artifact,"digest":doc["digest"],"reconciled":true}));
    }
    Ok(Value::Null)
}

pub(super) fn resolve(db: &Connection, req: &Call) -> Result<Reply> {
    let op = checked(db, req)?;
    if req.prepared["operation"] != op || db.is_autocommit() {
        return Err(changed());
    }
    let status = match req.body["outcome"].as_str() {
        Some("confirmed_not_executed") => "not_started",
        Some("confirmed_succeeded") => "succeeded",
        Some("abort") => "failed",
        _ => return Err(Error::invalid("Unknown resolution.")),
    };
    let value = result(db, req, &op, status)?;
    let id = new_id("resolution");
    db.execute(
        "INSERT INTO zeek_operation_resolutions(id,operation_id,request_json) VALUES(?,?,?)",
        params![id, op["id"].as_str(), req.body.to_string()],
    )?;
    let proofs = req.prepared["artifacts"]
        .as_object()
        .filter(|v| !v.is_empty())
        .ok_or_else(changed)?;
    for (artifact, expected) in proofs {
        if &metadata(db, &op, artifact)? != expected {
            return Err(changed());
        }
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
           VALUES('artifact',?,'operation_resolution',?,'Explicit reconciliation evidence')",
            [artifact, &id],
        )?;
    }
    let pending = if op["normalized_action"]["kind"] == "mcp_round" && status == "succeeded" {
        Some(crate::execution::McpCheckpoint::capture(db, req, &op)?)
    } else {
        None
    };
    let file = if op["normalized_action"]["kind"] == "external_file" && status == "succeeded" {
        Some(crate::execution::ExternalCheckpoint::capture(db, req, &op)?)
    } else {
        None
    };
    let updated = ledger::update(db, req, op, status, value, None)?;
    if let Some(pending) = pending {
        pending.finish(db, req, &updated)?;
    }
    if let Some(file) = file {
        file.finish(db, req, &updated)?;
    }
    if matches!(
        updated["normalized_action"]["kind"].as_str(),
        Some("git" | "mcp_connection")
    ) && let Some(job) = updated["job_id"].as_str()
    {
        crate::execution::reconcile_aborted_job(db, req, job)?;
    }
    if let Some(run) = updated["run_id"].as_str() {
        let scope = db.query_row(
            "SELECT session_id,turn_id,generation FROM zeek_runs WHERE id=?",
            [run],
            |r| {
                Ok(json!({"run_id":run,"session_id":r.get::<_,String>(0)?,
                "turn_id":r.get::<_,String>(1)?,"generation":r.get::<_,i64>(2)?}))
            },
        )?;
        emit(
            db,
            req,
            "run.recovery.changed",
            json!({"operation_id":updated["id"],
            "source":"user","status":status,"version":updated["version"]}),
            scope,
        )?;
        crate::hyper::after_resolution(db, req, run)?;
    }
    let v = updated["version"].as_i64().ok_or_else(Error::unavailable)?;
    Ok(Reply::json(200, updated).version(v))
}
