//! Retrying a turn creates a fresh owner for the original immutable user
//! input. No prior answer, approval, review receipt or authorization transfers.
mod preview;
use super::{conflict, field, runs::Run};
use crate::{
    Call, Error, Reply, Result,
    conversations::{self, admission},
};
pub use preview::{replay_request, replay_source};
use rusqlite::{Connection, OptionalExtension};
use serde_json::{Value, json};

const ACTIVE: &str = "Finish or cancel active and queued work before replay.";

/// A session can have queued work behind a paused or unresolved owner. The
/// same blocker applies to all checkpoints, including those of older turns.
pub(super) fn replay_blocker(db: &Connection, session: &str) -> Result<Option<&'static str>> {
    let status: Option<String> = db.prepare_cached(
        "SELECT status FROM zeek_runs WHERE session_id=?1 AND status NOT IN ('succeeded','failed','cancelled')
           ORDER BY CASE status WHEN 'recovery_required' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END LIMIT 1"
    )?.query_row([session], |row| row.get(0)).optional()?;
    Ok(match status.as_deref() {
        Some("recovery_required") => {
            Some("Resolve the pending recovery in this conversation before replay.")
        }
        Some("paused") => Some(
            "Continue the paused task in the conversation. Replay is available when the session is idle.",
        ),
        Some(_) => Some(ACTIVE),
        None if db
            .prepare_cached("SELECT 1 FROM zeek_sessions WHERE id=? AND active_run_id IS NOT NULL")?
            .exists([session])? =>
        {
            Some(ACTIVE)
        }
        None => None,
    })
}

pub(super) fn guard(db: &Connection, run: &Run) -> Result<()> {
    conversations::require_session(db, &run.session, true)?;
    if let Some(reason) =
        replay_blocker(db, &run.session)?.or_else(|| (!run.status.terminal()).then_some(ACTIVE))
    {
        return Err(Error::new(409, "session_busy", reason));
    }
    let unresolved: Option<String> = db
        .prepare_cached(
            "SELECT o.id FROM zeek_operations o JOIN zeek_runs r ON r.id=o.run_id
             WHERE r.session_id=?1 AND o.status IN ('running','unknown')
           UNION ALL SELECT p.operation_id FROM zeek_processes p JOIN zeek_runs r ON r.id=p.run_id
             WHERE r.session_id=?1 AND p.status NOT IN ('exited','failed') LIMIT 1",
        )?
        .query_row([&run.session], |r| r.get(0))
        .optional()?;
    if let Some(id) = unresolved {
        return Err(Error::new(
            409,
            "operation_result_unknown",
            "Reconcile pending session effects before replay.",
        )
        .details(json!({"operation_id":id})));
    }
    if crate::delegations::unsettled(db, &run.id, run.generation)? {
        return Err(conflict("Reconcile unresolved child work before replay."));
    }
    Ok(())
}

fn managed(run: &Run) -> bool {
    !run.snapshot["execution_limit"].is_null()
        || !run.config["execution_limit"].is_null()
        || !run.config["mandate"].is_null()
}

fn retry_request(db: &Connection, req: &Call) -> Result<(Run, Call)> {
    let turn = req.parameter("turn_id").ok_or_else(Error::missing)?;
    let run = Run::load(db, field(&req.body, "retry_of_run_id")?)?;
    if run.turn != turn {
        return Err(Error::new(
            422,
            "invalid_request",
            "The retry source belongs to another turn.",
        ));
    }
    guard(db, &run)?;
    let original = conversations::current(db, "turn", turn)?;
    let mut call = Call::new("createTurn");
    call.epoch = req.epoch.clone();
    call.now = req.now.clone();
    if let Some(flow) = run.config.get("workflow").filter(|v| v.is_object()) {
        if managed(&run) {
            return Err(conflict("A workflow may not inherit a managed assignment."));
        }
        call.operation = "createWorkflowRun".into();
        call.path
            .insert("workflow_id".into(), field(flow, "workflow_id")?.to_owned());
        call.body = json!({"version_id":flow["version_id"],"input":flow["input"],"session_id":run.session,
            "debug":flow["debug"],"busy_action":"reject"});
    } else {
        call.path.insert("session_id".into(), run.session.clone());
        call.body = json!({"input":original["input"],"busy_action":"reject"});
        if let Some(development) = run.config["development_id"].as_str() {
            call.body["development_action"] = json!("continue");
            call.body["development_id"] = json!(development);
        } else {
            call.body["development_action"] = json!("new");
        }
        if let Some(selected) = req
            .body
            .get("model_ref")
            .or_else(|| run.config.get("model_ref").filter(|v| !v.is_null()))
        {
            call.body["model_ref"] = selected.clone();
        }
    }
    Ok((run, call))
}

pub(crate) fn prepare_retry(db: &Connection, req: &Call) -> Result<Value> {
    let (run, mut call) = retry_request(db, req)?;
    if call.operation == "createWorkflowRun" {
        crate::workflows::prepare_retry(db, &mut call)?;
    } else {
        if managed(&run) {
            crate::hyper::retry_assignment(db, req, &run.id)?;
        }
        call.prepared = admission::prepare(db, &call)?;
    }
    Ok(
        json!({"admission":call.prepared,"source_version":run.version,"generation":run.generation,
        "request":call.body,"workspace":call.prepared["workspace"],"source":run.id}),
    )
}

pub(crate) fn retry(db: &Connection, req: &Call) -> Result<Reply> {
    super::transaction(db, req)?;
    let (run, mut call) = retry_request(db, req)?;
    if req.prepared["source_version"] != run.version
        || req.prepared["generation"] != run.generation
        || req.prepared["request"] != call.body
        || req.prepared["source"] != run.id
    {
        return Err(conflict("The original turn changed during admission."));
    }
    call.prepared = req.prepared["admission"].clone();
    if call.operation == "createWorkflowRun" {
        crate::workflows::admit_retry(db, &call, &run.turn, &run.id)
    } else if managed(&run) {
        let grant = crate::hyper::retry_assignment(db, req, &run.id)?;
        let reply = admission::retry(db, &call, &run.turn, &run.id, Some(&grant))?;
        crate::hyper::bind_retry(db, req, &run.id, &grant, field(&reply.body, "run_id")?)?;
        Ok(reply)
    } else {
        admission::retry(db, &call, &run.turn, &run.id, None)
    }
}
