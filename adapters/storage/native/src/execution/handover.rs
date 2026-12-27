//! Accept a reserved assignment only after all earlier side effects are
//! known. Re-enter the ordinary scheduler so the same global, workspace
//! and managed capacity rules also cover the first managed model call.
use super::{Lease, Status, checkpoints, finish_invocation, queue, runs::Run};
use crate::{Call, Error, Result, hyper::handover};
use rusqlite::Connection;
use serde_json::json;
use zeekagent_kernel::EffectState;
use zeekagent_security::PermissionLevel;

/// A private run adopted in progress keeps its original configuration
/// digest. Read its authenticated live overlay before presenting a status
/// or transferring control of the execution back to the workspace.
pub(crate) fn managed_permission(
    db: &Connection,
    run_id: &str,
    session: &str,
    task: &str,
) -> Result<PermissionLevel> {
    let run = Run::load(db, run_id)?;
    if !run.enabled
        || run.session != session
        || run.snapshot["execution_limit"]["work_item_id"] != task
    {
        return Err(super::conflict("The managed task owner changed."));
    }
    crate::hyper::validate_mandate(db, &run.snapshot, &run.config)?;
    Ok(run.permission)
}

fn idle(db: &Connection, run: &Run) -> Result<bool> {
    let facts = run.facts(db)?;
    Ok(run.status == Status::Running
        && matches!(facts.effects, EffectState::Clear)
        && !facts.active_children
        && !facts.awaiting_children
        && !facts.pending_input
        && !facts.pending_approval
        && !facts.pending_question
        && !crate::delegations::unsettled(db, &run.id, run.generation)?
        && !db
            .prepare_cached("SELECT 1 FROM zeek_attempts WHERE run_id=? AND status='running'")?
            .exists([&run.id])?)
}

fn activate(db: &Connection, req: &Call, lease: &Lease, invocation: Option<&str>) -> Result<Run> {
    let mut run = Run::leased(db, req, lease)?;
    run.current_authority(db)?;
    if let Some(id) = invocation {
        checkpoints::confirmed(db, &run)?;
        finish_invocation(db, req, lease, id, "succeeded", None, None)?;
    }
    let limit = handover::begin(db, req, lease)?;
    run.snapshot["execution_limit"] = limit;
    run.snapshot["generation"] = json!(
        lease
            .generation
            .checked_add(1)
            .ok_or_else(Error::unavailable)?
    );
    run.save(db, req)?;
    let accepted = Run::load(db, &run.id)?;
    accepted.current_authority(db)?;
    accepted.event(
        db,
        req,
        "run.status",
        json!({"status":"running","version":accepted.version}),
    )?;
    if invocation.is_some() {
        let owner = accepted.lease(req, &lease.worker)?;
        // Publish a fresh cursor with the old checkpoint as its verified
        // parent. A restart cannot replay effects from the private cursor.
        let model = super::field(&owner.configuration, "model_ref")?;
        let main = super::InvocationSpec::active_main(&owner, model);
        let invocation = super::begin_invocation(db, req, &owner, &main)?;
        if !invocation.created {
            return Err(super::conflict("The managed invocation already exists."));
        }
        let actor = super::field(&invocation.snapshot, "id")?;
        // Transferring ownership never changes the task's frozen completion policy.
        let formal = !crate::verification::self_directed(&owner.configuration);
        let state =
            zeekagent_runtime::Cursor::start(&owner.run_id, owner.generation, actor, formal)
                .and_then(|cursor| cursor.checkpoint())
                .map_err(|_| Error::unavailable())?;
        super::save_checkpoint(db, req, &owner, state)?;
        let mut waiting = Run::load(db, &run.id)?;
        let yield_worker = waiting.plan(db, zeekagent_kernel::Transition::YieldAssignment)?;
        waiting.transition(db, req, yield_worker, None, None)?;
        queue::schedule(db, req, &waiting, "adoption")?;
        Ok(waiting)
    } else {
        Ok(accepted)
    }
}

fn transfer(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    invocation: Option<&str>,
) -> Result<Option<Run>> {
    if !lease.run["execution_limit"].is_null() || !handover::requested(db, &lease.run_id)? {
        return Ok(None);
    }
    if !idle(db, &Run::leased(db, req, lease)?)? {
        return Ok(None);
    }
    db.execute_batch("SAVEPOINT live_transfer")?;
    match activate(db, req, lease, invocation) {
        Ok(accepted) => {
            db.execute_batch("RELEASE live_transfer")?;
            Ok(Some(accepted))
        }
        Err(error) => {
            db.execute_batch("ROLLBACK TO live_transfer; RELEASE live_transfer")?;
            if error.status >= 500 {
                return Err(error);
            }
            handover::invalidate(db, req, &lease.run_id)?;
            Ok(None)
        }
    }
}

pub(super) fn newly_claimed(
    db: &Connection,
    req: &Call,
    lease: Lease,
    limits: super::Limits,
) -> Result<Lease> {
    if !lease.run["execution_limit"].is_null() || !handover::requested(db, &lease.run_id)? {
        return Ok(lease);
    }
    let room:bool=db.query_row(
        "SELECT count(*)<min(?,(SELECT ceiling FROM zeek_hyper_config WHERE id=1))
         FROM zeek_hyper_work_items i JOIN zeek_runs r ON r.id=i.run_id
         WHERE i.management_state='managed' AND r.status IN('running','cancelling') AND r.worker_owner IS NOT NULL",
         [limits.concurrent_managed_runs],|r|r.get(0))?;
    if room && let Some(run) = transfer(db, req, &lease, None)? {
        return run.lease(req, &lease.worker);
    }
    Ok(lease)
}

pub fn transfer_at_boundary(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    invocation: &str,
) -> Result<bool> {
    Ok(transfer(db, req, lease, Some(invocation))?.is_some())
}
