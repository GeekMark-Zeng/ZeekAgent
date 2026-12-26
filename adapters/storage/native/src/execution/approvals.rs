//! An approval is bound to exactly one registered action and one owner.
//! A decision wakes the owner, never authorizes the worker by itself.
use std::collections::BTreeSet;

use rusqlite::{Connection, params};
use serde_json::Value;

use super::conflict;
use crate::{Error, Result};

pub(super) struct Owner<'a> {
    pub run: Option<&'a str>,
    pub job: Option<&'a str>,
    pub generation: Option<i64>,
}

fn mismatch() -> Error {
    conflict("The approval no longer matches its operation or owner.")
}

/// A nonempty, exact set is required when the worker first yields. At
/// wakeup the same set must be settled, without a newer pending request.
pub(super) fn check(
    db: &Connection,
    owner: Owner<'_>,
    ids: &[String],
    initial: bool,
) -> Result<bool> {
    let unique = ids.iter().collect::<BTreeSet<_>>();
    if ids.is_empty() || ids.len() != unique.len() || ids.iter().any(|v| v.is_empty()) {
        return Err(mismatch());
    }
    let mut statement = db.prepare_cached(
        "SELECT a.id,a.status,a.snapshot_json,o.snapshot_json,a.decision_json
           FROM zeek_approvals a JOIN zeek_operations o ON o.id=a.operation_id
          WHERE a.id IN (SELECT value FROM json_each(?1))
            AND a.run_id IS ?2 AND a.job_id IS ?3 AND o.run_id IS a.run_id AND o.job_id IS a.job_id
            AND o.generation IS ?4 AND o.version=a.request_version AND o.status='not_started'
            AND json_extract(a.snapshot_json,'$.id')=a.id
            AND json_extract(a.snapshot_json,'$.operation_id')=o.id
            AND json_extract(a.snapshot_json,'$.request_version')=a.request_version
            AND json_extract(a.snapshot_json,'$.status')=a.status
            AND json_extract(a.snapshot_json,'$.run_id') IS a.run_id
            AND json_extract(a.snapshot_json,'$.job_id') IS a.job_id
            AND json_extract(a.snapshot_json,'$.generation') IS o.generation
            AND json_extract(o.snapshot_json,'$.id')=o.id
            AND json_extract(o.snapshot_json,'$.run_id') IS o.run_id
            AND json_extract(o.snapshot_json,'$.job_id') IS o.job_id
            AND json_extract(o.snapshot_json,'$.generation') IS o.generation",
    )?;
    let mut rows = statement.query(params![
        serde_json::to_string(ids)?,
        owner.run,
        owner.job,
        owner.generation
    ])?;
    let mut count = 0usize;
    let mut pending = 0usize;
    while let Some(row) = rows.next()? {
        count += 1;
        let state: String = row.get(1)?;
        let approval: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let operation: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
        let decision = row.get::<_, Option<String>>(4)?;
        let digest = &approval["action_digest"];
        if !digest.as_str().is_some_and(|s| {
            s.strip_prefix("sha256:")
                .is_some_and(|v| v.len() == 64 && v.bytes().all(|c| c.is_ascii_hexdigit()))
        }) || digest != &operation["action_digest"]
            || !["normalized_action", "target"]
                .iter()
                .all(|key| approval[*key].is_object() && approval[*key] == operation[*key])
        {
            return Err(mismatch());
        }
        match state.as_str() {
            "pending" if decision.is_none() => pending += 1,
            "approved" | "rejected" if !initial && decision.is_some() => {}
            "expired" if !initial => {}
            "superseded" if !initial && owner.run.is_some() => {
                let saved = decision.as_deref().ok_or_else(mismatch)?;
                let decision: Value = serde_json::from_str(saved)?;
                crate::effects::edits::validate(&approval, &decision).map_err(|_| mismatch())?;
            }
            _ => return Err(mismatch()),
        }
    }
    let all_pending:usize=db.query_row(
        "SELECT count(*) FROM zeek_approvals WHERE run_id IS ? AND job_id IS ? AND status='pending'",
        params![owner.run,owner.job],|r|r.get(0)
    )?;
    if count != ids.len() || all_pending != pending || (initial && count != pending) {
        return Err(mismatch());
    }
    Ok(pending == 0)
}

/// Consume no permission here. Only pending reviews and one-off approvals
/// whose operation was never dispatched are eligible for withdrawal.
pub(super) fn withdraw(
    db: &Connection,
    req: &crate::Call,
    run: Option<&str>,
    job: Option<&str>,
    scope: Value,
) -> Result<()> {
    if run.is_some() == job.is_some() {
        return Err(mismatch());
    }
    let mut q=db.prepare_cached(
        "UPDATE zeek_approvals SET version=version+1,status='superseded',
             snapshot_json=json_set(snapshot_json,'$.version',version+1,'$.status','superseded','$.updated_at',?1)
         WHERE run_id IS ?2 AND job_id IS ?3 AND (
             status='pending' OR (status='approved' AND EXISTS (
                 SELECT 1 FROM zeek_operations o WHERE o.id=zeek_approvals.operation_id AND o.status='not_started'
                   AND o.run_id IS ?2 AND o.job_id IS ?3 AND o.version=zeek_approvals.request_version)))
         RETURNING snapshot_json"
    )?;
    let updates = q
        .query_map(params![req.now, run, job], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for raw in updates {
        let current: Value = serde_json::from_str(&raw)?;
        crate::emit(
            db,
            req,
            "approval.resolved",
            serde_json::json!({
                "approval_id":current["id"],"request_version":current["request_version"],
                "operation_id":current["operation_id"],"action_digest":current["action_digest"],"status":"superseded"
            }),
            scope.clone(),
        )?;
    }
    Ok(())
}
