//! One durable identity per logical step. Registration alone never grants execution.
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::conflict;
use crate::{Call, Error, Result, new_id, visible_job, visible_run};
use zeekagent_kernel::{JobLease, Lease};

#[derive(Clone, Copy)]
pub enum Owner<'a> {
    Job(&'a JobLease),
    Run(&'a Lease),
}

pub(crate) fn transaction(db: &Connection, req: &Call) -> Result<()> {
    if db.is_autocommit()
        || req.epoch.is_empty()
        || !db
            .prepare_cached("SELECT 1 FROM native_profile WHERE id=1 AND epoch=?")?
            .exists([&req.epoch])?
    {
        return Err(conflict(
            "An active transaction on the selected profile is required.",
        ));
    }
    Ok(())
}

impl<'a> Owner<'a> {
    pub fn run(self) -> Option<&'a str> {
        match self {
            Owner::Run(l) => Some(&l.run_id),
            _ => None,
        }
    }
    pub fn job(self) -> Option<&'a str> {
        match self {
            Owner::Job(l) => Some(&l.job_id),
            _ => None,
        }
    }
    pub fn generation(self) -> Option<i64> {
        match self {
            Owner::Run(l) => Some(l.generation),
            _ => None,
        }
    }
    pub fn workspace(self) -> Option<&'a str> {
        match self {
            Owner::Run(l) => l.workspace_id.as_deref(),
            Owner::Job(l) => l.workspace_id.as_deref(),
        }
    }
    pub fn session(self) -> Option<&'a str> {
        match self {
            Owner::Run(l) => Some(&l.session_id),
            Owner::Job(l) => l.session_id.as_deref(),
        }
    }
    pub fn key(self) -> String {
        match self {
            Owner::Run(l) => format!("run:{}", l.run_id),
            Owner::Job(l) => format!("job:{}", l.job_id),
        }
    }
    pub(crate) fn token(self) -> &'a str {
        match self {
            Owner::Run(l) => &l.token,
            Owner::Job(l) => &l.token,
        }
    }
    pub fn validate(self, db: &Connection, req: &Call, settling: bool) -> Result<()> {
        transaction(db, req)?;
        let valid = match self {
            Owner::Job(l) => {
                if !settling {
                    return crate::execution::validate_job_lease(db, req, l).map(|_| ());
                }
                visible_job(db, &l.job_id)?;
                l.epoch==req.epoch && db.prepare_cached(
                    "SELECT 1 FROM zeek_jobs WHERE id=? AND attempts=? AND worker_token=? AND kind=?
                     AND (status='running' OR (status='cancelling' AND ?))"
                )?.exists(params![l.job_id,l.attempt,l.token,l.kind,settling])?
            }
            Owner::Run(l) => {
                if !settling {
                    return crate::execution::validate_lease(db, req, l).map(|_| ());
                }
                visible_run(db, &l.run_id)?;
                l.epoch==req.epoch&&db.prepare_cached(
                    "SELECT 1 FROM zeek_runs r JOIN zeek_sessions s ON s.id=r.session_id
                       JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
                     WHERE r.id=? AND r.session_id=? AND r.generation=? AND r.worker_owner=?
                       AND r.turn_id=? AND r.slot_session_id=s.id AND s.active_run_id=r.id
                       AND s.workspace_id IS ? AND c.digest=json_extract(r.snapshot_json,'$.config_digest')
                       AND c.snapshot_json=? AND (r.status='running' OR (r.status='cancelling' AND ?))"
                )?.exists(params![l.run_id,l.session_id,l.generation,l.token,l.turn_id,l.workspace_id,
                    l.configuration.to_string(),settling])?
            }
        };
        if !valid || self.token().is_empty() {
            return Err(lost());
        }
        Ok(())
    }
}

fn lost() -> Error {
    conflict("The active executor no longer owns this operation.")
}

pub fn digest(value: &Value) -> Result<String> {
    Ok(format!(
        "sha256:{}",
        hex::encode(Sha256::digest(serde_json::to_vec(value)?))
    ))
}

pub struct Plan<'a> {
    pub key: &'a str,
    pub invocation: Option<&'a str>,
    pub action: Value,
    pub target: Value,
    pub context: Value,
    pub permission_epoch: u64,
}

fn parse_row(
    id: &str,
    row: (
        String,
        i64,
        String,
        Option<String>,
        Option<String>,
        Option<i64>,
    ),
) -> Result<Value> {
    let (raw, version, status, run, job, generation) = row;
    let doc: Value = serde_json::from_str(&raw)?;
    if doc["id"] != id
        || doc["version"] != version
        || doc["status"] != status
        || doc["run_id"] != json!(run)
        || doc["job_id"] != json!(job)
        || doc["generation"] != json!(generation)
        || !doc["action_digest"].is_string()
        || !doc["target"].is_object()
        || !doc["normalized_action"].is_object()
    {
        return Err(Error::unavailable());
    }
    if run.is_some() && !doc["generation"].is_i64() {
        return Err(Error::unavailable());
    }
    Ok(doc)
}

pub fn get(db: &Connection, id: &str) -> Result<Value> {
    let row=db.prepare_cached(
        "SELECT snapshot_json,version,status,run_id,job_id,generation FROM zeek_operations WHERE id=?"
    )?.query_row([id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?)))
      .optional()?.ok_or_else(Error::missing)?;
    let doc = parse_row(id, row)?;
    check_visibility(db, &doc)?;
    Ok(doc)
}

pub fn check_visibility(db: &Connection, doc: &Value) -> Result<()> {
    match (doc["run_id"].as_str(), doc["job_id"].as_str()) {
        (Some(id), None) => visible_run(db, id),
        (None, Some(id)) => visible_job(db, id),
        _ => Err(Error::missing()),
    }
}

pub fn registered(db: &Connection, owner: Owner<'_>, key: &str) -> Result<Option<Value>> {
    let id: Option<String> = db
        .prepare_cached("SELECT id FROM zeek_operations WHERE owner_key=? AND logical_key=?")?
        .query_row(params![owner.key(), key], |r| r.get(0))
        .optional()?;
    id.map(|id| get(db, &id)).transpose()
}

pub fn register(db: &Connection, req: &Call, owner: Owner<'_>, p: Plan<'_>) -> Result<Value> {
    owner.validate(db, req, false)?;
    if p.key.trim().is_empty()
        || p.key.len() > 1024
        || !p.action.is_object()
        || !p.target.is_object()
        || !matches!(
            p.context["mode"].as_str(),
            Some("trusted_local" | "isolated")
        )
    {
        return Err(Error::invalid("Invalid operation plan."));
    }
    if let Some(id) = p.invocation
        && !db
            .prepare_cached(
                "SELECT 1 FROM zeek_invocations WHERE id=? AND run_id=? AND generation=?",
            )?
            .exists(params![id, owner.run(), owner.generation()])?
    {
        return Err(lost());
    }
    let fingerprint =
        digest(&json!({"action":p.action,"target":p.target,"execution_context":p.context}))?;
    if let Some(prior) = registered(db, owner, p.key)? {
        if prior["generation"] != json!(owner.generation())
            || prior["invocation_id"] != json!(p.invocation)
            || prior["action_digest"] != fingerprint
            || prior["normalized_action"] != p.action
            || prior["target"] != p.target
            || prior["execution_context"] != p.context
            || prior["permission_epoch"].as_u64().unwrap_or(0) != p.permission_epoch
        {
            return Err(conflict(
                "The original operation identity is already bound to different inputs.",
            ));
        }
        return Ok(prior);
    }
    let id = new_id("operation");
    let mut row = json!({
        "id":id,"created_at":req.now,"updated_at":req.now,"version":1,"status":"not_started",
        "job_id":owner.job(),"run_id":owner.run(),"generation":owner.generation(),"invocation_id":p.invocation,
        "action_digest":fingerprint,"normalized_action":p.action,"target":p.target,"execution_context":p.context,
        "result":null
    });
    if p.permission_epoch != 0 {
        row["permission_epoch"] = json!(p.permission_epoch);
    }
    db.prepare_cached(
        "INSERT INTO zeek_operations(id,version,created_at,updated_at,owner_key,logical_key,
        run_id,job_id,generation,status,snapshot_json) VALUES(?1,1,?2,?2,?3,?4,?5,?6,?7,'not_started',?8)"
    )?.execute(params![id,req.now,owner.key(),p.key,owner.run(),owner.job(),owner.generation(),row.to_string()])?;
    Ok(row)
}

pub(super) fn update(
    db: &Connection,
    req: &Call,
    mut row: Value,
    status: &str,
    result: Value,
    token: Option<&str>,
) -> Result<Value> {
    transaction(db, req)?;
    let version = row["version"].as_i64().ok_or_else(Error::unavailable)?;
    row["version"] = json!(version.checked_add(1).ok_or_else(Error::unavailable)?);
    row["updated_at"] = json!(req.now);
    row["status"] = json!(status);
    row["result"] = result;
    if db.prepare_cached(
        "UPDATE zeek_operations SET version=version+1,updated_at=?,status=?,claim_token=?,snapshot_json=?
         WHERE id=? AND version=?"
    )?.execute(params![req.now,status,token,row.to_string(),row["id"].as_str(),version])?!=1{return Err(lost());}
    if matches!(status, "succeeded" | "failed" | "unknown") {
        crate::execution::notify_changes(db, req, &row)?;
    }
    Ok(row)
}

/// The only path from not_started to running. The caller owns the final
/// live authorization check and commits the transaction before any I/O.
pub(crate) fn start(
    db: &Connection,
    req: &Call,
    owner: Owner<'_>,
    operation: &Value,
) -> Result<Value> {
    owner.validate(db, req, false)?;
    let id = operation["id"].as_str().ok_or_else(lost)?;
    if get(db, id)? != *operation
        || operation["generation"] != json!(owner.generation())
        || operation["run_id"] != json!(owner.run())
        || operation["job_id"] != json!(owner.job())
        || operation["status"] != "not_started"
        || db
            .prepare_cached(
                "SELECT 1 FROM zeek_approvals WHERE operation_id=? AND (status='pending' OR
             (request_version=? AND status IN ('rejected','expired','superseded')))",
            )?
            .exists(params![id, operation["version"].as_i64()])?
    {
        return Err(lost());
    }
    update(
        db,
        req,
        operation.clone(),
        "running",
        Value::Null,
        Some(owner.token()),
    )
}

#[derive(Copy, Clone)]
pub enum Outcome {
    Succeeded,
    Failed,
    Unknown,
}
impl Outcome {
    pub fn status(self) -> &'static str {
        match self {
            Self::Succeeded => "succeeded",
            Self::Failed => "failed",
            Self::Unknown => "unknown",
        }
    }
}

pub fn settle(
    db: &Connection,
    req: &Call,
    owner: Owner<'_>,
    id: &str,
    outcome: Outcome,
    result: Value,
) -> Result<Value> {
    owner.validate(db, req, true)?;
    let row = get(db, id)?;
    if row["run_id"] != json!(owner.run())
        || row["job_id"] != json!(owner.job())
        || row["generation"] != json!(owner.generation())
    {
        return Err(lost());
    }
    if row["status"] == outcome.status() && row["result"] == result {
        return Ok(row);
    }
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_operations WHERE id=? AND status='running' AND claim_token=?",
        )?
        .exists(params![id, owner.token()])?
    {
        return Err(lost());
    }
    update(db, req, row, outcome.status(), result, None)
}

/// Called once under exclusive service ownership, before accepting new work.
/// No result is inferred from a PID, process absence or a partially written file.
pub fn recover(db: &Connection, req: &Call) -> Result<usize> {
    transaction(db, req)?;
    let ids = db
        .prepare_cached("SELECT id FROM zeek_operations WHERE status='running'")?
        .query_map([], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for id in &ids {
        update(db, req, get(db, id)?, "unknown", Value::Null, None)?;
    }
    db.execute(
        "UPDATE zeek_processes SET version=version+1,updated_at=?1,status='recovery_required',
            snapshot_json=json_set(snapshot_json,'$.version',version+1,'$.updated_at',?1,
               '$.status','recovery_required','$.termination_reason','unknown')
         WHERE status IN ('starting','running','stopping')",
        [&req.now],
    )?;
    Ok(ids.len())
}
