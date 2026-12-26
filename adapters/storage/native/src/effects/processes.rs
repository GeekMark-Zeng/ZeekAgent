//! Persist the identity supplied by the suspended broker before execution.
//! No API accepts a PID. Stop is a signal to the owner of the private handle.
use super::{Owner, authority, catalog::current, conflict, get, ledger::transaction};
use crate::{Call, Error, Reply, Result, emit, execution::Lease};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

fn mismatch() -> Error {
    conflict("Process identity, status or authority changed.")
}

pub(crate) fn event_scope(db: &Connection, doc: &Value) -> Result<Value> {
    let run = doc["run_id"].as_str().ok_or_else(mismatch)?;
    let scope = db.prepare_cached(
        "SELECT r.session_id,r.turn_id,a.id FROM zeek_runs r
         LEFT JOIN zeek_effect_permits p ON p.operation_id=?2 AND p.invocation_id=?3
         LEFT JOIN zeek_attempts a ON a.id=p.attempt_id AND a.invocation_id=p.invocation_id
              AND a.run_id=r.id AND a.kind='tool'
         WHERE r.id=?1")?
        .query_row(params![run,doc["operation_id"].as_str(),doc["invocation_id"].as_str()],|r|
            Ok(json!({"run_id":run,"session_id":r.get::<_,String>(0)?,"turn_id":r.get::<_,String>(1)?,
                "generation":doc["generation"],"invocation_id":doc["invocation_id"],
                "attempt_id":r.get::<_,Option<String>>(2)?})))?;
    Ok(scope)
}

fn event(db: &Connection, req: &Call, doc: &Value) -> Result<()> {
    emit(
        db,
        req,
        "process.status",
        json!({"process_id":doc["id"],"status":doc["status"],
        "version":doc["version"],"exit_code":doc["exit_code"],"termination_reason":doc["termination_reason"]}),
        event_scope(db, doc)?,
    )?;
    Ok(())
}

pub fn launch(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &str,
    process: &str,
    native: &Value,
) -> Result<()> {
    let auth = authority(db, req, lease, op)?;
    let operation = get(db, op)?;
    if !matches!(
        operation["normalized_action"]["tool"].as_str(),
        Some("run_command" | "run_browser")
    ) || process.is_empty()
        || !native.is_object()
        || native["operation_id"] != op
        || native["workspace_id"] != json!(lease.workspace_id)
        || native["run_id"] != lease.run_id
        || native["session_id"] != lease.session_id
        || native["run_generation"] != lease.generation
        || native["permission_revision"] != auth.binding.permission_revision
        || native["database_generation"] != auth.binding.database_generation
        || native["input_digest"] != operation["execution_context"]["manifest_digest"]
    {
        return Err(mismatch());
    }
    let fp: [u8; 32] =
        serde_json::from_value(native["action_fingerprint"].clone()).map_err(|_| mismatch())?;
    if operation["normalized_action"]["request_digest"] != format!("sha256:{}", hex::encode(fp)) {
        return Err(mismatch());
    }
    let snapshot = json!({"id":process,"created_at":req.now,"updated_at":req.now,"version":1,
        "run_id":lease.run_id,"job_id":null,"invocation_id":operation["invocation_id"],"generation":lease.generation,
        "operation_id":op,"command_digest":operation["action_digest"],"status":"running",
        "execution_context":operation["execution_context"],"started_at":req.now,"finished_at":null,
        "exit_code":null,"termination_reason":null,"stdout_artifact_id":null,"stderr_artifact_id":null,
        "output_cursor":null});
    db.execute(
        "INSERT INTO zeek_processes(id,version,created_at,updated_at,run_id,working_copy_id,
        operation_id,status,snapshot_json) VALUES(?1,1,?2,?2,?3,?4,?5,'running',?6)",
        params![
            process,
            req.now,
            lease.run_id,
            lease.working_copy_id,
            op,
            snapshot.to_string()
        ],
    )?;
    db.execute(
        "INSERT INTO zeek_launches(process_id,identity_json) VALUES(?,?)",
        params![process, native.to_string()],
    )?;
    event(db, req, &snapshot)
}

pub(super) fn advance(db: &Connection, req: &Call, doc: &mut Value, next: &str) -> Result<()> {
    let current = doc["version"].as_i64().ok_or_else(mismatch)?;
    doc["version"] = json!(current + 1);
    doc["updated_at"] = json!(req.now);
    doc["status"] = json!(next);
    if db.execute(
        "UPDATE zeek_processes SET version=version+1,updated_at=?,status=?,snapshot_json=?
        WHERE id=? AND version=? AND (status IN ('running','stopping','starting') OR
            (status='recovery_required' AND ? AND ?='failed'))",
        params![
            req.now,
            next,
            doc.to_string(),
            doc["id"].as_str(),
            current,
            req.operation == "resolveOperation",
            next
        ],
    )? != 1
    {
        return Err(mismatch());
    }
    event(db, req, doc)
}

pub fn exit(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &str,
    result: &Value,
    native: Value,
) -> Result<()> {
    Owner::Run(lease).validate(db, req, true)?;
    let process = result["process_id"].as_str().ok_or_else(mismatch)?;
    let mut doc = current(db, "process", process)?;
    let original: String = db
        .prepare_cached(
            "SELECT identity_json FROM zeek_launches WHERE process_id=? AND receipt_json IS NULL",
        )?
        .query_row([process], |row| row.get(0))
        .optional()?
        .ok_or_else(mismatch)?;
    if doc["operation_id"] != op
        || doc["run_id"] != lease.run_id
        || doc["generation"] != lease.generation
        || get(db, op)?["status"] != "running"
        || !native.is_object()
        || native["launch"] != serde_json::from_str::<Value>(&original)?
        || result["exit_code"] != native["exit_code"]
        || result["termination"] != native["termination"]
        || !matches!(
            result["termination"].as_str(),
            Some("completed" | "timeout" | "cancelled" | "error" | "output_limit" | "unknown")
        )
    {
        return Err(mismatch());
    }
    let unknown = result["termination"] == "unknown";
    let state = if unknown {
        "recovery_required"
    } else if result["exit_code"].is_number() {
        "exited"
    } else {
        "failed"
    };
    doc["finished_at"] = if unknown { Value::Null } else { json!(req.now) };
    doc["termination_reason"] = if result["termination"] == "output_limit" {
        json!("error")
    } else {
        result["termination"].clone()
    };
    doc["exit_code"] = result["exit_code"].clone();
    for key in ["stdout_artifact_id", "stderr_artifact_id"] {
        if let Some(id) = result[key].as_str() {
            let item = crate::artifacts::get(db, id)?;
            if item["origin"]["process_id"] != process
                || item["origin"]["operation_id"] != op
                || item["origin"]["run_id"] != lease.run_id
                || item["status"] != "ready"
            {
                return Err(mismatch());
            }
            doc[key] = json!(id);
        }
    }
    if db.execute(
        "UPDATE zeek_launches SET receipt_json=? WHERE process_id=? AND receipt_json IS NULL",
        params![native.to_string(), process],
    )? != 1
    {
        return Err(mismatch());
    }
    advance(db, req, &mut doc, state)
}

pub fn interrupted(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &str,
    unknown: bool,
) -> Result<()> {
    Owner::Run(lease).validate(db, req, true)?;
    let found: Option<String> = db
        .prepare_cached(
            "SELECT id FROM zeek_processes
        WHERE operation_id=? AND run_id=? AND status IN ('running','stopping','starting')",
        )?
        .query_row([op, &lease.run_id], |r| r.get(0))
        .optional()?;
    if let Some(id) = found {
        let mut doc = current(db, "process", &id)?;
        if doc["generation"] != lease.generation {
            return Err(mismatch());
        }
        doc["termination_reason"] = json!(if unknown { "unknown" } else { "error" });
        if !unknown {
            doc["finished_at"] = json!(req.now);
        }
        advance(
            db,
            req,
            &mut doc,
            if unknown {
                "recovery_required"
            } else {
                "failed"
            },
        )?;
    }
    Ok(())
}

pub fn stop(db: &Connection, req: &Call) -> Result<Reply> {
    transaction(db, req)?;
    let id = req.parameter("process_id").ok_or_else(Error::missing)?;
    let mut doc = current(db, "process", id)?;
    let version = doc["version"].as_i64().ok_or_else(mismatch)?;
    if req.version != Some(version) || req.body["expected_version"] != version {
        return Err(Error::new(
            412,
            "version_conflict",
            "The process version changed.",
        ));
    }
    if req.body["expected_generation"] != doc["generation"] {
        return Err(Error::new(
            409,
            "run_generation_conflict",
            "The process generation changed.",
        ));
    }
    if doc["status"] != "stopping" {
        advance(db, req, &mut doc, "stopping")?;
    }
    let actual = doc["version"].as_i64().ok_or_else(mismatch)?;
    Ok(Reply::json(202, doc).version(actual))
}

pub fn stopping(db: &Connection, lease: &Lease, op: &str) -> Result<bool> {
    let status: Option<String> = db
        .prepare_cached(
            "SELECT p.status FROM zeek_processes p JOIN zeek_operations o ON o.id=p.operation_id
        WHERE o.id=? AND o.run_id=? AND o.generation=? AND o.claim_token=?",
        )?
        .query_row(
            params![op, lease.run_id, lease.generation, lease.token],
            |r| r.get(0),
        )
        .optional()?;
    Ok(status.is_some_and(|s| s != "running" && s != "starting"))
}

pub fn running_command(db: &Connection, lease: &Lease, actor: &str) -> Result<bool> {
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_effect_permits p
         JOIN zeek_operations o ON o.id=p.operation_id
         JOIN zeek_processes child ON child.operation_id=o.id AND child.run_id=o.run_id
         WHERE o.run_id=?1 AND o.generation=?2 AND o.status='running' AND o.claim_token=?3
           AND p.invocation_id=?4 AND json_extract(o.snapshot_json,'$.normalized_action.adapter')='run_shell'
           AND json_extract(o.snapshot_json,'$.normalized_action.arguments.background')=1"
    )?.exists(rusqlite::params![lease.run_id,lease.generation,lease.token,actor])?)
}
