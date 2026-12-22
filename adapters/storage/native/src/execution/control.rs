use rusqlite::Connection;
use serde_json::{Value, json};
use zeekagent_kernel::Transition;

use super::{
    Action, Lease, Status,
    approvals::{self, Owner},
    checkpoints, conflict, inputs, queue,
    runs::Run,
    transaction,
};
use crate::{Call, Error, Reply, Result, effects};

pub(super) fn accepted(run: &Run) -> Reply {
    let path = format!("/api/v1/runs/{}", run.id);
    Reply::json(202,json!({
       "turn_id":run.turn,"run_id":run.id,"status":run.status,"version":run.version,
       "generation":run.generation,"links":{"run":path,"events":format!("/api/v1/events?run_id={}",run.id)}
    })).version(run.version).location(path)
}

fn phase(db: &Connection, req: &Call, run: &mut Run, mut summary: Value) -> Result<()> {
    super::change_record::delivery(db, run, &mut summary)?;
    let phases = run.snapshot["phases"]
        .as_array_mut()
        .ok_or_else(Error::unavailable)?;
    let old = phases.iter().position(|entry| {
        entry["phase"] == summary["phase"]
            && entry["generation"] == summary["generation"]
            && entry["iteration"] == summary["iteration"]
    });
    let mut stored = summary.clone();
    stored["usage"] = json!({"estimated":false,"source":"unavailable"});
    if let Some(index) = old {
        let before = &phases[index];
        stored["usage"] = before["usage"].clone();
        if *before == stored {
            return Ok(());
        }
        if before["status"] != "started" {
            return Err(conflict(
                "The execution phase already has a different outcome.",
            ));
        }
        phases[index] = stored;
    } else {
        phases.push(stored);
    }
    run.save(db, req)?;
    if summary["reason"].is_null() {
        summary
            .as_object_mut()
            .ok_or_else(Error::unavailable)?
            .remove("reason");
    }
    run.event(db, req, "phase.change", summary)
}

fn recovery_event(db: &Connection, req: &Call, run: &Run, reason: &str) -> Result<()> {
    let unknown=db.prepare_cached(
        "SELECT id FROM zeek_operations WHERE run_id=? AND status IN ('unknown','running') ORDER BY id"
    )?.query_map([&run.id],|r|r.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
    run.event(
        db,
        req,
        "recovery.required",
        json!({
            "operation_ids":unknown,"reason":reason,"available_actions":["reconcile","abort"]
        }),
    )
}

fn approval_owner(run: &Run) -> Owner<'_> {
    Owner {
        run: Some(&run.id),
        job: None,
        generation: Some(run.generation),
    }
}

pub fn resume_approved(db: &Connection, req: &Call, run_id: &str) -> Result<()> {
    transaction(db, req)?;
    let mut run = Run::load(db, run_id)?;
    if run.status != Status::WaitingApproval {
        return Ok(());
    }
    let ids: Vec<String> = serde_json::from_value(run.snapshot["pending_approval_ids"].clone())?;
    if ids.is_empty()
        && db
            .prepare_cached(
                "SELECT 1 FROM zeek_run_continuations WHERE run_id=? AND status='queued'",
            )?
            .exists([run_id])?
    {
        return Ok(());
    }
    if !approvals::check(db, approval_owner(&run), &ids, false)? {
        return Ok(());
    }
    effects::ensure_settled(db, Some(run_id), None)?;
    run.snapshot["pending_approval_ids"] = json!([]);
    run.save(db, req)?;
    queue::schedule(db, req, &run, "approval")?;
    run.event(
        db,
        req,
        "run.status",
        json!({"status":run.status,"version":run.version,"reason":"Decision received."}),
    )
}

fn terminal(db: &Connection, req: &Call, run: &mut Run, goal: Status) -> Result<()> {
    effects::ensure_settled(db, Some(&run.id), None)?;
    if goal == Status::Succeeded {
        let (decision,source):(String,String)=db.prepare_cached(
            "SELECT decision,source_id FROM zeek_run_dispositions WHERE run_id=?1 AND generation=?2
              AND config_digest=?3 AND decision IN ('verified','not_required') AND
              input_revision=(SELECT count(*) FROM zeek_run_inputs WHERE run_id=?1 AND status='applied')"
        )?.query_row(rusqlite::params![run.id,run.generation,run.snapshot["config_digest"].as_str()],
             |r|Ok((r.get(0)?,r.get(1)?)))?;
        queue::confirm_disposition(db, run, &decision, &source)?;
    }
    if goal == Status::Cancelled {
        super::recovery::close_idle(db, req, run, "cancelled")?;
    }
    if db.prepare_cached(
        "SELECT 1 FROM zeek_attempts WHERE run_id=?1 AND status='running'
         UNION ALL SELECT 1 FROM zeek_invocations WHERE run_id=?1 AND status NOT IN ('succeeded','failed','cancelled')
         UNION ALL SELECT 1 FROM zeek_attempts a JOIN zeek_message_streams s ON s.attempt_id=a.id
              JOIN zeek_messages m ON m.id=s.message_id WHERE a.run_id=?1 AND m.status='streaming'
         LIMIT 1"
    )?.exists([&run.id])?{
        return Err(conflict("Settle all attempts and invocations before closing the run."));
    }
    if goal != Status::Succeeded {
        inputs::cancel(db, req, run, goal == Status::Failed)?;
        run.snapshot["pending_approval_ids"] = json!([]);
    }
    approvals::withdraw(db, req, Some(&run.id), None, run.scope())?;
    db.execute(
        "DELETE FROM zeek_run_continuations WHERE run_id=?",
        [&run.id],
    )?;
    Ok(())
}

pub fn apply(db: &Connection, req: &Call, lease: &Lease, action: Action) -> Result<Value> {
    let mut run = Run::leased(db, req, lease)?;
    let plan = run.plan(db, Transition::Worker(&action))?;
    let reason = match action {
        Action::Phase {
            phase: name,
            iteration,
            status,
            details,
            reason,
        } => {
            let summary = json!({
                "phase":name,"iteration":iteration,"generation":run.generation,
                "status":status,"details":details,"reason":reason
            });
            phase(db, req, &mut run, summary)?;
            return Ok(run.snapshot);
        }
        Action::RejectInput { input_id, .. } => {
            inputs::reject(db, req, &mut run, &input_id)?;
            return Ok(run.snapshot);
        }
        Action::Ask {
            prompt,
            input_schema,
            reason,
        } => {
            checkpoints::confirmed(db, &run)?;
            inputs::ask(db, req, &run, &prompt, &input_schema, &reason)?;
            Some(reason)
        }
        Action::WaitApproval { approval_ids } => {
            checkpoints::confirmed(db, &run)?;
            approvals::check(db, approval_owner(&run), &approval_ids, true)?;
            run.snapshot["pending_approval_ids"] = json!(approval_ids);
            Some("Waiting for an approval decision.".to_owned())
        }
        Action::WaitChildren => {
            checkpoints::confirmed(db, &run)?;
            Some("Waiting for delegated work.".to_owned())
        }
        Action::Pause { reason } => {
            checkpoints::confirmed(db, &run)?;
            Some(reason)
        }
        Action::Finish { reason, .. } => {
            if plan.status.terminal() {
                terminal(db, req, &mut run, plan.status)?;
            }
            reason
        }
    };
    run.transition(db, req, plan, None, reason.as_deref())?;
    if run.status == Status::RecoveryRequired {
        recovery_event(
            db,
            req,
            &run,
            reason
                .as_deref()
                .unwrap_or("The run requires reconciliation."),
        )?;
    }
    Ok(run.snapshot)
}

/// Cancellation is monotone within one generation. Routine phase or clock
/// updates cannot invalidate an already issued stop.
pub(super) fn cancel(db: &Connection, req: &Call) -> Result<Reply> {
    transaction(db, req)?;
    let mut run = Run::load(db, req.parameter("run_id").ok_or_else(Error::missing)?)?;
    let version = req
        .version
        .ok_or_else(|| Error::new(428, "version_required", "An If-Match version is required."))?;
    if req.body["expected_version"] != version || version < 1 {
        return Err(Error::invalid("If-Match and expected_version must agree."));
    }
    run.check_generation(
        req.body["expected_generation"]
            .as_i64()
            .ok_or_else(|| Error::invalid("Missing generation."))?,
    )?;
    if version > run.version {
        run.check_version(req)?;
    }
    let plan = run.plan(db, Transition::RequestCancel)?;
    if plan.status == run.status {
        return Ok(accepted(&run));
    }
    let reason = req.body["reason"]
        .as_str()
        .unwrap_or("Cancelled by the user.");
    let token = run.worker.clone();
    run.transition(db, req, plan, token, Some(reason))?;
    approvals::withdraw(db, req, Some(&run.id), None, run.scope())?;
    if run.worker.is_none() {
        if let Ok(settled) = run.plan(db, Transition::SettleCancellation) {
            terminal(db, req, &mut run, settled.status)?;
            run.transition(db, req, settled, None, Some(reason))?;
        } else {
            interrupt(db, req, &mut run, "Cancellation requires reconciliation.")?;
        }
    }
    Ok(accepted(&run))
}

fn interrupt(db: &Connection, req: &Call, run: &mut Run, reason: &str) -> Result<()> {
    let plan = run.plan(db, Transition::Interrupt)?;
    run.transition(db, req, plan, None, Some(reason))?;
    db.execute(
        "DELETE FROM zeek_run_continuations WHERE run_id=?",
        [&run.id],
    )?;
    recovery_event(db, req, run, reason)
}

pub fn recover_worker(db: &Connection, req: &Call, lease: &Lease) -> Result<Value> {
    let mut run = Run::leased(db, req, lease)?;
    if super::recovery::reconcile(db, req, &mut run)? {
        return Ok(run.snapshot);
    }
    interrupt(
        db,
        req,
        &mut run,
        "The previous worker stopped before reconciliation.",
    )?;
    Ok(run.snapshot)
}

/// Called under the exclusive profile lock at cold startup, after reconciling
/// externally observable operations. Paused and waiting records remain idle.
pub fn recover(db: &Connection, req: &Call) -> Result<Vec<Value>> {
    transaction(db, req)?;
    let ids=db.prepare_cached(
        "SELECT id FROM zeek_runs WHERE status='cancelling' OR (status='running'
         AND (worker_owner IS NOT NULL OR (coalesce(json_extract(snapshot_json,'$.awaiting_children'),0)<>1
          AND NOT EXISTS(SELECT 1 FROM zeek_run_continuations k JOIN zeek_hyper_adoptions a
              ON a.run_id=k.run_id AND a.state='accepted'
              WHERE k.run_id=zeek_runs.id AND k.status='queued' AND json_extract(k.payload,'$.kind')='adoption'
                AND json_extract(a.detail_json,'$.effective.generation')=zeek_runs.generation))))
         ORDER BY created_at,id"
    )?.query_map([],|r|r.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
    let mut interrupted = Vec::with_capacity(ids.len());
    for id in ids {
        let mut run = Run::load(db, &id)?;
        if super::recovery::reconcile(db, req, &mut run)? {
            interrupted.push(run.snapshot);
            continue;
        }
        if run.status == Status::Cancelling
            && !run.slot
            && run.worker.is_none()
            && let Ok(plan) = run.plan(db, Transition::SettleCancellation)
        {
            terminal(db, req, &mut run, plan.status)?;
            run.transition(db, req, plan, None, Some("Cancelled before execution."))?;
        } else {
            interrupt(
                db,
                req,
                &mut run,
                "The previous worker stopped before reconciliation.",
            )?;
        }
        interrupted.push(run.snapshot);
    }
    Ok(interrupted)
}

pub(super) fn resume(db: &Connection, req: &Call) -> Result<Reply> {
    transaction(db, req)?;
    let mut run = Run::load(db, req.parameter("run_id").ok_or_else(Error::missing)?)?;
    run.check_version(req)?;
    if req.body["expected_version"] != run.version {
        return Err(Error::invalid("If-Match and expected_version must agree."));
    }
    run.check_generation(
        req.body["expected_generation"]
            .as_i64()
            .ok_or_else(|| Error::invalid("Missing generation."))?,
    )?;
    if !matches!(run.status, Status::Paused | Status::RecoveryRequired)
        || req.body["action"] != "continue"
        || req.body["checkpoint_ref"] != run.snapshot["checkpoint_ref"]
        || !run.slot
    {
        return Err(conflict(
            "Select the latest confirmed checkpoint of a paused or interrupted run.",
        ));
    }
    if req
        .body
        .get("resume_values")
        .is_some_and(|v| !v.as_object().is_some_and(|o| o.is_empty()))
    {
        return Err(conflict(
            "This continuation requires explicit, typed responses.",
        ));
    }
    effects::ensure_settled(db, Some(&run.id), None)?;
    let facts = run.facts(db)?;
    if facts.pending_approval || facts.pending_question || facts.active_children {
        return Err(conflict(
            "Resolve pending inputs and child work before continuing.",
        ));
    }
    queue::schedule(db, req, &run, "explicit")?;
    run.save(db, req)?;
    run.event(
        db,
        req,
        "run.status",
        json!({"status":run.status,"version":run.version,"reason":"Continuation queued."}),
    )?;
    Ok(accepted(&run))
}
