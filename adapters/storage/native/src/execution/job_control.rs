use rusqlite::{Connection, params};
use serde_json::{Value, json};

use super::{
    JobLease,
    approvals::{self, Owner},
    conflict, field,
    job_workers::{Record, live, record},
    jobs::event,
    transaction,
};
use crate::{Call, Error, Reply, Result, effects};

fn release(db: &Connection, req: &Call, mut row: Record, status: &str) -> Result<Value> {
    let id = field(&row.snapshot, "id")?.to_owned();
    row.snapshot["version"] = json!(row.version.checked_add(1).ok_or_else(Error::unavailable)?);
    row.snapshot["updated_at"] = json!(req.now);
    row.snapshot["status"] = json!(status);
    if db.execute(
        "UPDATE zeek_jobs SET status=?,version=version+1,worker_token=NULL,updated_at=?,snapshot_json=?
         WHERE id=? AND version=? AND worker_token IS ?",
        params![status,req.now,row.snapshot.to_string(),id,row.version,row.token]
    )?!=1{return Err(conflict("The job changed during handoff."));}
    event(db, req, &row.snapshot, &row.payload)?;
    Ok(row.snapshot)
}

/// Disconnect can withdraw only jobs which have not started or are waiting
/// for consent. An active external connection must be reconciled by its owner.
pub fn cancel_connection_job(
    db: &Connection,
    req: &Call,
    session: &str,
    connection: &str,
) -> Result<()> {
    transaction(db, req)?;
    crate::conversations::require_session(db, session, true)?;
    let ids=db.prepare_cached(
        "SELECT id FROM zeek_jobs WHERE kind='mcp_connection' AND run_id IS NULL
           AND json_extract(payload_json,'$.session_id')=? AND json_extract(payload_json,'$.connection_id')=?
           AND status NOT IN ('succeeded','failed','cancelled') ORDER BY ordinal"
    )?.query_map([session,connection],|row|row.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
    for id in ids {
        let mut row = record(db, &id)?;
        if row.token.is_some()
            || !matches!(
                row.snapshot["status"].as_str(),
                Some("queued" | "waiting_approval")
            )
        {
            return Err(conflict("The connection worker still owns its operation."));
        }
        effects::ensure_settled(db, None, Some(&id))?;
        approvals::withdraw(
            db,
            req,
            None,
            Some(&id),
            json!({"session_id":session,"job_id":id}),
        )?;
        row.snapshot["approval_ids"] = json!([]);
        release(db, req, row, "cancelled")?;
    }
    Ok(())
}

/// A running worker owns its effects until acknowledged. Sending the stop
/// signal never makes the workspace free by itself.
pub(crate) fn stop_job(db: &Connection, req: &Call, id: &str) -> Result<()> {
    transaction(db, req)?;
    let mut row = record(db, id)?;
    match row.snapshot["status"].as_str() {
        Some("succeeded" | "failed" | "cancelled" | "cancelling" | "recovery_required") => {
            return Ok(());
        }
        Some("queued" | "waiting_approval") if row.token.is_none() => {
            effects::ensure_settled(db, None, Some(id))?;
        }
        Some("running") if row.token.is_some() => {}
        _ => return Err(conflict("A job needs reconciliation before cancellation.")),
    }
    approvals::withdraw(
        db,
        req,
        None,
        Some(id),
        json!({"job_id":id,"session_id":row.payload["session_id"]}),
    )?;
    row.snapshot["approval_ids"] = json!([]);
    if row.token.is_none() {
        let status = cancel_status(db, req, id, &row)?;
        release(db, req, row, status)?;
    } else {
        row.snapshot["status"] = json!("cancelling");
        row.snapshot["version"] = json!(row.version.checked_add(1).ok_or_else(Error::unavailable)?);
        row.snapshot["updated_at"] = json!(req.now);
        if db.execute(
            "UPDATE zeek_jobs SET version=version+1,status='cancelling',updated_at=?,snapshot_json=?
               WHERE id=? AND status='running' AND worker_token=? AND version=?",
            params![req.now,row.snapshot.to_string(),id,row.token,row.version]
        )?!=1 {return Err(conflict("The job changed before cancellation."));}
        event(db, req, &row.snapshot, &row.payload)?;
    }
    Ok(())
}

fn cancel_status(db: &Connection, req: &Call, id: &str, row: &Record) -> Result<&'static str> {
    if row.snapshot["kind"] == "installation"
        && !crate::configuration::cancel_installation(db, req, id, &row.payload)?
    {
        return Ok("recovery_required");
    }
    Ok("cancelled")
}

pub fn wait_job_approval(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    ids: &[String],
) -> Result<Value> {
    let mut row = live(db, req, lease)?;
    if row.snapshot["status"] != "running" {
        return Err(conflict("Only an active worker may wait for an approval."));
    }
    effects::ensure_settled(db, None, Some(&lease.job_id))?;
    approvals::check(
        db,
        Owner {
            run: None,
            job: Some(&lease.job_id),
            generation: None,
        },
        ids,
        true,
    )?;
    row.snapshot["approval_ids"] = json!(ids);
    release(db, req, row, "waiting_approval")
}

pub fn resume_approved_job(db: &Connection, req: &Call, id: &str) -> Result<()> {
    transaction(db, req)?;
    let mut row = record(db, id)?;
    if row.snapshot["status"] != "waiting_approval" {
        return Ok(());
    }
    let ids: Vec<String> = serde_json::from_value(row.snapshot["approval_ids"].clone())?;
    let owner = Owner {
        run: None,
        job: Some(id),
        generation: None,
    };
    if !approvals::check(db, owner, &ids, false)? {
        return Ok(());
    }
    effects::ensure_settled(db, None, Some(id))?;
    row.snapshot["approval_ids"] = json!([]);
    release(db, req, row, "queued")?;
    Ok(())
}

fn can_retry(db: &Connection, id: &str) -> Result<bool> {
    Ok(!db.prepare_cached(
        "SELECT 1 FROM zeek_operations WHERE job_id=?1 AND status NOT IN ('succeeded','not_started')
         UNION ALL SELECT 1 FROM zeek_processes WHERE job_id=?1 AND status NOT IN ('exited','failed')
         UNION ALL SELECT 1 FROM zeek_approvals WHERE job_id=?1 AND status='pending' LIMIT 1"
    )?.exists([id])?)
}

/// An aborted write or startup is non-retryable. After every effect is
/// reconciled, release the workspace or session connection in the same
/// transaction. Abort never manufactures a success receipt.
pub(crate) fn reconcile_aborted_job(db: &Connection, req: &Call, id: &str) -> Result<()> {
    transaction(db, req)?;
    let mut row = record(db, id)?;
    if !matches!(row.snapshot["kind"].as_str(), Some("git" | "mcp_connection"))
        || row.snapshot["status"] != "recovery_required"
        || !db.prepare_cached(
            "SELECT 1 FROM zeek_operations o JOIN zeek_operation_resolutions r ON r.operation_id=o.id
              WHERE o.job_id=?1 AND o.status='failed' AND json_extract(r.request_json,'$.outcome')='abort'
                AND NOT EXISTS(SELECT 1 FROM zeek_history_jobs WHERE job_id=?1 AND held=1)"
        )?.exists([id])?
    {
        return Ok(());
    }
    match effects::ensure_settled(db, None, Some(id)) {
        Ok(()) => (),
        Err(e) if e.status == 409 => return Ok(()),
        Err(e) => return Err(e),
    }
    approvals::withdraw(
        db,
        req,
        None,
        Some(id),
        json!({"job_id":id,"session_id":row.payload["session_id"]}),
    )?;
    row.snapshot["approval_ids"] = json!([]);
    row.snapshot["result"] = Value::Null;
    release(db, req, row, "failed")?;
    Ok(())
}

/// Only the startup owner may recover every active job. A model operation
/// that left the process requires its original receipt before any restart.
pub fn recover_jobs(db: &Connection, req: &Call) -> Result<Vec<Value>> {
    transaction(db, req)?;
    let mut stmt = db.prepare_cached(
        "SELECT id FROM zeek_jobs WHERE status IN ('running','cancelling') ORDER BY ordinal",
    )?;
    let ids = stmt
        .query_map([], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    let mut updated = Vec::with_capacity(ids.len());
    for id in ids {
        let mut row = record(db, &id)?;
        let status = if can_retry(db, &id)? {
            if row.snapshot["status"] == "cancelling" {
                cancel_status(db, req, &id, &row)?
            } else if row.policy == "restart" {
                "queued"
            } else {
                "recovery_required"
            }
        } else {
            "recovery_required"
        };
        row.snapshot["diagnostics"] = json!([{
            "code":"job_interrupted","message":"The previous worker stopped before confirming its result.",
            "severity":"warning"
        }]);
        updated.push(release(db, req, row, status)?);
    }
    Ok(updated)
}

pub(super) fn resume(db: &Connection, req: &Call) -> Result<Reply> {
    transaction(db, req)?;
    let id = req.parameter("job_id").ok_or_else(Error::missing)?;
    if db
        .prepare_cached("SELECT 1 FROM zeek_history_jobs WHERE job_id=? AND held=1")?
        .exists([id])?
    {
        return Err(conflict("This historical job cannot be submitted again."));
    }
    let mut row = record(db, id)?;
    let version = req
        .version
        .ok_or_else(|| Error::new(428, "version_required", "An If-Match version is required."))?;
    if req.body["expected_version"] != version {
        return Err(Error::new(
            422,
            "invalid_request",
            "If-Match and expected_version must agree.",
        ));
    }
    if row.version != version {
        return Err(Error::new(
            412,
            "version_conflict",
            "The job version changed.",
        ));
    }
    if !matches!(
        row.snapshot["status"].as_str(),
        Some("recovery_required" | "failed")
    ) {
        return Err(conflict("Only interrupted or failed jobs can be resumed."));
    }
    if !can_retry(db, id)? {
        return Err(Error::new(
            409,
            "operation_result_unknown",
            "Reconcile unknown operations before resuming.",
        ));
    }
    row.snapshot["diagnostics"] = json!([]);
    release(db, req, row, "queued")?;
    let location = format!("/api/v1/jobs/{id}");
    Ok(Reply::json(
        202,
        json!({"job_id":id,"status":"queued","links":{"job":location}}),
    )
    .location(location))
}

/// Invalidate publication, but leave each owner able to settle an already
/// transmitted request. The running version changes even on a rapid off/on.
pub(crate) fn fence_coordination(db: &Connection, req: &Call) -> Result<()> {
    transaction(db, req)?;
    let ids=db.prepare_cached(
        "SELECT id FROM zeek_jobs WHERE status='running' AND worker_token IS NOT NULL
            AND kind IN ('hyper_coordination','hyper_conversation','hyper_review') ORDER BY ordinal"
    )?.query_map([],|r|r.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
    for id in ids {
        let mut row = record(db, &id)?;
        row.snapshot["version"] = json!(row.version.checked_add(1).ok_or_else(Error::unavailable)?);
        row.snapshot["updated_at"] = json!(req.now);
        if db.execute(
            "UPDATE zeek_jobs SET version=version+1,updated_at=?,snapshot_json=?
                WHERE id=? AND version=? AND worker_token=? AND status='running'",
            params![
                req.now,
                row.snapshot.to_string(),
                id,
                row.version,
                row.token
            ],
        )? != 1
        {
            return Err(conflict(
                "The coordination lease changed during suspension.",
            ));
        }
        event(db, req, &row.snapshot, &row.payload)?;
    }
    Ok(())
}

/// Requeue the same accepted job only after the previous exchange is known.
/// The new logical request is unique to this explicit reactivation. A crash
/// during that request still recovers its original key.
pub(crate) fn park_coordination(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    settled: Option<&str>,
) -> Result<Option<Value>> {
    let mut row = live(db, req, lease)?;
    if row.snapshot["status"] != "running" || lease.snapshot["version"] == row.version {
        return Ok(None);
    }
    if !crate::hyper::jobs::KINDS.contains(&lease.kind.as_str())
        || !lease.snapshot["version"]
            .as_i64()
            .is_some_and(|v| v < row.version)
        || !can_retry(db, &lease.job_id)?
    {
        return Err(conflict(
            "Reconcile the interrupted coordination job first.",
        ));
    }
    if let Some(op) = settled {
        let stored = effects::get(db, op)?;
        if stored["job_id"] != lease.job_id
            || stored["status"] != "succeeded"
            || stored["normalized_action"]["tool"] != "model_request"
            || !stored["result"]["usage"].is_object()
        {
            return Err(Error::outstanding());
        }
        row.payload["restart_after"] = json!(op);
        if db.execute(
            "UPDATE zeek_jobs SET payload_json=? WHERE id=? AND version=? AND worker_token=?",
            params![
                row.payload.to_string(),
                lease.job_id,
                row.version,
                lease.token
            ],
        )? != 1
        {
            return Err(conflict("The interrupted coordination ownership changed."));
        }
    }
    release(db, req, row, "queued").map(Some)
}
