//! The read-only hint and writer claim share eligibility. Order ready
//! work fairly by the least recently served workspace within each class.
//! Aging eventually promotes queued work above new foreground requests.
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_kernel::{Transition, decide};

use super::{
    Lease, Limits, Status, checkpoints, conflict, field,
    job_workers::worker_token,
    runs::{Run, refusal},
    transaction,
};
use crate::{Call, Error, Result};

const NEXT: &str = r#"
WITH active AS (
  SELECT count(*) AS total,
      coalesce(sum(EXISTS(SELECT 1 FROM zeek_hyper_work_items x
          WHERE x.run_id=zeek_runs.id AND x.management_state='managed')),0) AS managed
  FROM zeek_runs WHERE worker_owner IS NOT NULL AND status IN ('running','cancelling')
)
SELECT r.id,k.run_id IS NOT NULL
FROM zeek_runs r JOIN zeek_sessions s ON r.session_id=s.id
JOIN zeek_turns t ON t.id=r.turn_id AND t.session_id=s.id AND t.effective_run_id=r.id
JOIN zeek_development_executions e ON e.run_id=r.id
JOIN zeek_developments d ON e.development_id=d.id AND d.session_id=s.id
LEFT JOIN zeek_run_continuations k ON k.run_id=r.id AND k.status='queued'
LEFT JOIN zeek_workspaces w ON w.id=s.workspace_id
LEFT JOIN zeek_working_copies b ON b.id=s.working_copy_id AND b.workspace_id=w.id AND b.session_id=s.id
CROSS JOIN active
WHERE active.total<min(?1,(SELECT json_extract(body,'$.limits.concurrent_runs') FROM zeek_settings WHERE id=1))
AND (json_type(r.snapshot_json,'$.execution_limit') IS NULL
 OR EXISTS(SELECT 1 FROM zeek_detached_executions de JOIN zeek_hyper_work_items t
    ON t.id=de.task_id AND t.run_id=de.source_run_id AND t.session_id=r.session_id
    WHERE de.run_id=r.id AND t.management_state='detached' AND t.intent<>'stopped'
       AND t.id=json_extract(r.snapshot_json,'$.execution_limit.work_item_id')) OR EXISTS (
  SELECT 1 FROM zeek_hyper_config hc JOIN zeek_hyper_work_items hi ON hi.run_id=r.id
  JOIN zeek_hyper_objectives ho ON ho.id=hi.objective_id
  WHERE hc.enabled AND hc.dispatch_enabled AND active.managed<min(?2,hc.ceiling)
    AND hi.management_state='managed' AND hi.intent='active' AND ho.intent='active'
    AND hi.state='dispatched' AND ho.review_required=0
    AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake WHERE workspace_id=hi.workspace_id AND intake='paused')
))
AND r.worker_owner IS NULL AND s.archived_at IS NULL AND s.deleted_at IS NULL
AND NOT EXISTS (SELECT 1 FROM zeek_history_runs h WHERE h.run_id=r.id AND h.held=1)
AND ((r.status='queued' AND k.run_id IS NULL AND s.active_run_id IS NULL AND t.status='queued' AND e.status='queued'
      AND NOT EXISTS (SELECT 1 FROM zeek_runs older JOIN zeek_turns earlier ON earlier.id=older.turn_id
          WHERE older.status='queued' AND older.session_id=s.id AND earlier.ordinal<t.ordinal))
  OR (k.run_id IS NOT NULL AND s.active_run_id=r.id AND r.slot_session_id=s.id AND e.status='active'
       AND (r.status IN ('waiting_approval','waiting_input','paused','recovery_required')
            OR (r.status='running' AND (json_extract(r.snapshot_json,'$.awaiting_children')=1
                OR (json_extract(k.payload,'$.kind')='adoption'
                    AND json_type(r.snapshot_json,'$.execution_limit')='object'))))))
AND ((s.workspace_id IS NULL AND s.working_copy_id IS NULL) OR (
    w.id IS NOT NULL AND w.deleted_at IS NULL AND w.archived_at IS NULL
    AND b.status='ready' AND b.capture_job_id IS NULL
    AND EXISTS (SELECT 1 FROM zeek_snapshots snap WHERE snap.workspace_id=w.id
        AND snap.id=json_extract(b.snapshot_json,'$.base_snapshot_id'))
    AND NOT EXISTS (SELECT 1 FROM zeek_sessions peer WHERE peer.workspace_id=w.id
        AND peer.active_run_id IS NOT NULL AND peer.id<>s.id)
    AND NOT EXISTS (SELECT 1 FROM zeek_working_copies busy
        WHERE busy.workspace_id=w.id AND busy.capture_job_id IS NOT NULL)
    AND NOT EXISTS (SELECT 1 FROM zeek_workspace_job_owners j WHERE j.workspace_id=w.id)
    AND NOT EXISTS (SELECT 1 FROM zeek_operations o JOIN zeek_working_copies source
        ON source.id=json_extract(o.snapshot_json,'$.execution_context.working_copy_id')
        WHERE source.workspace_id=w.id AND o.status IN ('running','unknown'))
    AND NOT EXISTS (SELECT 1 FROM zeek_processes p JOIN zeek_working_copies source
        ON source.id=p.working_copy_id WHERE source.workspace_id=w.id AND p.status NOT IN ('exited','failed'))
))
AND NOT EXISTS (SELECT 1 FROM zeek_operations o WHERE o.run_id=r.id AND o.status IN ('running','unknown'))
AND NOT EXISTS (SELECT 1 FROM zeek_processes p WHERE p.run_id=r.id AND p.status NOT IN ('exited','failed'))
AND NOT EXISTS (SELECT 1 FROM zeek_approvals a WHERE a.run_id=r.id AND a.status='pending')
AND NOT EXISTS (SELECT 1 FROM zeek_run_questions q WHERE q.run_id=r.id AND q.status='pending')
ORDER BY CASE WHEN unixepoch(?3)-unixepoch(r.created_at)>=30 THEN 0 WHEN k.run_id IS NOT NULL THEN 1
      WHEN json_type(r.snapshot_json,'$.execution_limit') IS NULL THEN 2 ELSE 3 END,
    coalesce((SELECT max(q.ordinal) FROM zeek_dispatch_order q WHERE q.owner_key=coalesce(w.id,s.id)),0),
    t.created_at,t.ordinal,r.id LIMIT 1
"#;

fn candidate(db: &Connection, req: &Call, limits: Limits) -> Result<Option<(String, bool)>> {
    Ok(db
        .prepare_cached(NEXT)?
        .query_row(
            params![
                limits.concurrent_runs,
                limits.concurrent_managed_runs,
                req.now
            ],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?)
}

pub fn has_ready(db: &Connection, limits: Limits) -> Result<bool> {
    Ok(candidate(db, &Call::new("queueProbe"), limits)?.is_some())
}

pub(super) fn schedule(db: &Connection, req: &Call, run: &Run, kind: &str) -> Result<()> {
    let current = checkpoints::confirmed(db, run)?;
    if kind == "explicit" {
        super::recovery::require_boundary(db, run, &current)?;
    }
    let data = json!({
        "run_id":run.id,"generation":run.generation,"session_id":run.session,
        "config_digest":run.snapshot["config_digest"],"reference":current["reference"],
        "digest":current["digest"],"kind":kind,"epoch":req.epoch
    });
    let inserted=db.execute(
        "INSERT INTO zeek_run_continuations(run_id,status,payload) VALUES(?,'queued',?)
         ON CONFLICT(run_id) DO UPDATE SET status='queued',payload=excluded.payload
         WHERE zeek_run_continuations.status<>'queued' OR zeek_run_continuations.payload=excluded.payload",
        params![run.id,data.to_string()]
    )?;
    if inserted != 1 {
        return Err(conflict("Another continuation already owns this run."));
    }
    Ok(())
}

fn take_continuation(db: &Connection, req: &Call, run: &Run) -> Result<Transition<'static>> {
    let raw: String = db.query_row(
        "SELECT payload FROM zeek_run_continuations WHERE run_id=? AND status='queued'",
        [&run.id],
        |r| r.get(0),
    )?;
    let data: Value = serde_json::from_str(&raw)?;
    let current = checkpoints::confirmed(db, run)?;
    if data["kind"] == "explicit" {
        super::recovery::require_boundary(db, run, &current)?;
    }
    let adoption = data["kind"] == "adoption";
    if adoption
        && !db
            .prepare_cached(
                "SELECT 1 FROM zeek_hyper_adoptions WHERE run_id=? AND state='accepted'
             AND json_extract(detail_json,'$.effective.generation')=?",
            )?
            .exists(params![run.id, run.generation])?
    {
        return Err(conflict(
            "The selected assignment no longer owns this checkpoint.",
        ));
    }
    let valid = matches!(
        (run.status, data["kind"].as_str()),
        (Status::WaitingInput, Some("answer"))
            | (Status::WaitingApproval, Some("approval"))
            | (Status::Paused | Status::RecoveryRequired, Some("explicit"))
            | (Status::Running, Some("adoption"))
            | (Status::Running, Some("children"))
    );
    if !valid
        || data["run_id"] != run.id
        || data["session_id"] != run.session
        || data["generation"] != run.generation
        || data["config_digest"] != run.snapshot["config_digest"]
        || data["reference"] != current["reference"]
        || data["digest"] != current["digest"]
        || data["epoch"] != req.epoch
    {
        return Err(conflict(
            "The continuation no longer matches its checkpoint.",
        ));
    }
    if db.execute(
        "UPDATE zeek_run_continuations SET status='claimed' WHERE run_id=? AND status='queued'",
        [&run.id],
    )? != 1
    {
        return Err(conflict("This continuation is already being processed."));
    }
    Ok(if adoption {
        Transition::AcceptAssignment
    } else {
        Transition::Resume
    })
}

pub fn claim(db: &Connection, req: &Call, worker: &str, limits: Limits) -> Result<Option<Lease>> {
    transaction(db, req)?;
    let Some((id, resume)) = candidate(db, req, limits)? else {
        return Ok(None);
    };
    let mut run = Run::load(db, &id)?;
    let plan = if resume {
        let next = take_continuation(db, req, &run)?;
        let mut facts = run.facts(db)?;
        facts.verified_continuation = true;
        decide(facts, next).map_err(refusal)?
    } else {
        run.plan(db, Transition::Claim)?
    };
    let token = worker_token(worker)?;
    run.transition(db, req, plan, Some(token), None)?;
    if let Err(error) = run.current_authority(db) {
        if error.status >= 500 && error.retryable {
            return Err(error);
        }
        let plan = run.plan(db, Transition::Interrupt)?;
        let cause = "Execution authority changed before the worker could start.";
        run.transition(db, req, plan, None, Some(cause))?;
        run.event(
            db,
            req,
            "recovery.required",
            json!({
                "operation_ids":[],"reason":cause,"available_actions":["reconcile","abort"]
            }),
        )?;
        return Ok(None);
    }
    let owner = run.workspace.as_ref().unwrap_or(&run.session);
    db.execute("DELETE FROM zeek_dispatch_order WHERE owner_key=?", [owner])?;
    db.execute(
        "INSERT INTO zeek_dispatch_order(run_id,owner_key) VALUES(?,?)",
        [&run.id, owner],
    )?;
    let lease = run.lease(req, worker)?;
    if resume {
        Ok(Some(lease))
    } else {
        super::handover::newly_claimed(db, req, lease, limits).map(Some)
    }
}

pub(super) fn confirm_disposition(
    db: &Connection,
    run: &Run,
    decision: &str,
    source_id: &str,
) -> Result<()> {
    if matches!(decision, "verified" | "not_required")
        && crate::delegations::unsettled(db, &run.id, run.generation)?
    {
        return Err(conflict(
            "Resolve the outstanding delegated work before completing delivery.",
        ));
    }
    if decision == "verified" {
        crate::verification::require_pass(db, &run.id, source_id)?;
    }
    if decision=="not_required" &&
       (crate::verification::current_policy(db,&run.id,run.generation,&run.config)?["strategy"]!="standard"
        || !run.snapshot["execution_limit"].is_null() && !crate::verification::self_directed(&run.config)
        || db.prepare_cached(
            "SELECT 1 FROM zeek_developments WHERE id=? AND json_array_length(snapshot_json,'$.acceptance_criteria')>0"
        )?.exists([field(&run.config,"development_id")?])?) {
        return Err(conflict("Explicit verification requirements cannot be waived."));
    }
    Ok(())
}

/// A decision is a final judgment bound to this generation and configuration.
/// The verifier owns its evidence and source. A successful worker can never
/// promote a missing, blocked or failed decision to a verified delivery.
pub fn record_disposition(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    decision: &str,
    source_id: &str,
    details: Value,
) -> Result<()> {
    let run = Run::leased(db, req, lease)?;
    run.current_authority(db)?;
    if source_id.trim().is_empty()
        || !details.is_object()
        || !matches!(decision, "verified" | "not_required" | "blocked" | "failed")
    {
        return Err(Error::invalid(
            "A verification decision requires a valid source and evidence.",
        ));
    }
    let facts = run.facts(db)?;
    if facts.pending_input
        || facts.pending_question
        || facts.pending_approval
        || facts.active_children
    {
        return Err(conflict(
            "Process pending decisions before finalizing the run.",
        ));
    }
    crate::effects::ensure_settled(db, Some(&run.id), None)?;
    confirm_disposition(db, &run, decision, source_id)?;
    let written=db.execute(
        "INSERT INTO zeek_run_dispositions(run_id,generation,config_digest,decision,source_id,details_json,
          created_at,input_revision)
         VALUES(?1,?2,?3,?4,?5,?6,?7,(SELECT count(*) FROM zeek_run_inputs WHERE run_id=?1 AND status='applied'))
         ON CONFLICT DO NOTHING",
        params![run.id,run.generation,field(&run.snapshot,"config_digest")?,decision,source_id,
            details.to_string(),req.now]
    )?;
    if written!=1 && !db.prepare_cached(
       "SELECT 1 FROM zeek_run_dispositions WHERE run_id=?1 AND generation=?2 AND config_digest=?3
          AND decision=?4 AND source_id=?5 AND details_json=?6
          AND input_revision=(SELECT count(*) FROM zeek_run_inputs WHERE run_id=?1 AND status='applied')"
    )?.exists(params![run.id,run.generation,field(&run.snapshot,"config_digest")?,decision,source_id,
        details.to_string()])?{
        return Err(conflict("This run already has a different verification decision."));
    }
    Ok(())
}
