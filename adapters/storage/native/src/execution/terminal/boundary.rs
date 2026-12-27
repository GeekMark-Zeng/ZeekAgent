//! Validate the exact execution line. No normal retry, policy change,
//! reissued approval or second development may reuse this procedure.
use super::{blocked, field, files};
use crate::{
    Call, Error, Result, conversations, effects,
    execution::{Status, checkpoints, inputs, permission_revision, recovery, replay, runs::Run},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_runtime::{Cursor, Step};

fn advanced() -> Error {
    blocked(
        "continuation_journal_changed",
        "A request or effect advanced beyond the saved checkpoint. Reconcile it before continuing.",
    )
}

/// The service can have committed one conclusive model rejection after a
/// completed batch. Ignore exactly that attempt for comparison only, keep
/// its operation and receipt, and advance just the next model request key.
fn position(db: &Connection, run: &Run, saved: &Value, journal: &str) -> Result<Value> {
    let state = &saved["state"];
    let actor = field(state, "actor")?;
    let mut cursor =
        Cursor::resume(state.clone(), &run.id, run.generation, actor).map_err(|_| advanced())?;
    if !matches!(cursor.step(), Step::Model | Step::Review) || cursor.calls_remaining() != 0 {
        return Err(blocked(
            "continuation_pending_action",
            "The saved step contains a pending action. Review it before starting another execution.",
        ));
    }
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_invocations WHERE id=?1 AND run_id=?2 AND generation=?3
           AND parent_id IS NULL AND status=?4 AND json_extract(snapshot_json,'$.kind')='main_agent'
           AND json_extract(snapshot_json,'$.status')=status AND json_extract(snapshot_json,'$.id')=id
           AND json_extract(snapshot_json,'$.version')=version AND json_extract(snapshot_json,'$.generation')=generation
           AND json_extract(snapshot_json,'$.run_id')=run_id AND execution_key='main/'||generation
           AND json_extract(snapshot_json,'$.model_ref')=?5"
    )?.exists(params![actor,run.id,run.generation,run.status.as_str(),run.config["model_ref"].as_str()])? {
        return Err(blocked("continuation_owner_changed","The original agent no longer owns this checkpoint."));
    }
    if saved["journal_digest"] == journal {
        return Ok(state.clone());
    }
    if run.status != Status::Failed || cursor.step() != Step::Model {
        return Err(advanced());
    }
    let key = cursor.model_key();
    let (attempt,operation):(String,String)=db.prepare_cached(
        "SELECT a.id,o.id FROM zeek_attempts a
         JOIN zeek_operations o ON o.run_id=a.run_id AND o.logical_key='model/'||a.id
         JOIN zeek_model_requests m ON m.operation_id=o.id AND m.ordinal=0 AND m.purpose='inference'
         WHERE a.run_id=?1 AND a.invocation_id=?2 AND a.execution_key=?3 AND a.kind='model' AND a.status='failed'
           AND a.ordinal=(SELECT max(ordinal) FROM zeek_attempts WHERE run_id=a.run_id)
           AND json_extract(a.snapshot_json,'$.status')=a.status
           AND json_extract(a.snapshot_json,'$.version')=a.version
           AND json_extract(a.snapshot_json,'$.error.code')='model_failed'
           AND o.generation=?4 AND o.status='failed' AND o.claim_token IS NULL
           AND json_extract(o.snapshot_json,'$.normalized_action.tool')='model_request'
           AND json_extract(o.snapshot_json,'$.normalized_action.purpose')='inference'
           AND json_extract(o.snapshot_json,'$.normalized_action.model_ref')=?5
           AND json_extract(o.snapshot_json,'$.invocation_id')=a.invocation_id
           AND json_extract(o.snapshot_json,'$.result.confirmed')=1
           AND json_extract(m.receipt_json,'$.disposition')='rejected'
           AND json_extract(m.receipt_json,'$.operation_id')=o.id
           AND json_extract(m.receipt_json,'$.request_digest')=m.request_digest
           AND json_extract(m.receipt_json,'$.ordinal')=m.ordinal
           AND json_extract(m.receipt_json,'$.provider_id')=m.provider_id
           AND json_extract(m.receipt_json,'$.provider_version')=m.provider_version
           AND NOT EXISTS (SELECT 1 FROM zeek_model_requests WHERE operation_id=o.id AND ordinal<>0)
           AND NOT EXISTS (SELECT 1 FROM zeek_messages WHERE attempt_id=a.id)
           AND NOT EXISTS (SELECT 1 FROM zeek_message_streams WHERE attempt_id=a.id)
           AND NOT EXISTS (SELECT 1 FROM zeek_operation_resolutions WHERE operation_id=o.id)"
    )?.query_row(params![run.id,actor,key,run.generation,run.config["model_ref"].as_str()],
        |row|Ok((row.get(0)?,row.get(1)?))).optional()?.ok_or_else(advanced)?;
    if saved["journal_digest"] != recovery::journal_position(db, run, Some((&attempt, &operation)))?
    {
        return Err(advanced());
    }
    cursor.skip_rejected_request(&key).map_err(|_| advanced())?;
    cursor.checkpoint().map_err(|_| advanced())
}

fn current_session(db: &Connection, run: &Run) -> Result<Value> {
    let session = conversations::current(db, "session", &run.session)?;
    if session["active_run_id"].is_string() || db.prepare_cached(
        "SELECT 1 FROM zeek_turns t JOIN zeek_turns anchor ON anchor.id=?1
         WHERE t.session_id=?2 AND (t.ordinal>anchor.ordinal OR
           (t.id=anchor.id AND (t.effective_run_id<>?3 OR t.status<>?4)))
         UNION ALL SELECT 1 FROM zeek_runs other WHERE other.session_id=?2 AND other.id<>?3
           AND (other.created_at>=?5 OR other.status NOT IN ('succeeded','failed','cancelled')) LIMIT 1"
    )?.exists(params![run.turn,run.session,run.id,run.status.as_str(),field(&run.snapshot,"created_at")?])?{
        return Err(Error::new(409,"session_busy","A newer turn or active task owns the session. Review it first."));
    }
    if session["context_epoch"] != run.config["context_epoch"] {
        return Err(blocked(
            "context_changed",
            "A context reset separates this run from the current session.",
        ));
    }
    Ok(session)
}

fn development(db: &Connection, run: &Run) -> Result<i64> {
    let (revision, raw): (i64, String) = db
        .prepare_cached(
            "SELECT d.revision,d.snapshot_json FROM zeek_development_executions e
         JOIN zeek_developments d ON d.id=e.development_id AND d.session_id=?1
         WHERE e.run_id=?2 AND e.development_id=?3 AND e.epoch=?4 AND e.status='settled'
           AND d.status='paused' AND json_extract(d.snapshot_json,'$.status')=d.status
           AND json_extract(d.snapshot_json,'$.active_run_id') IS NULL
           AND json_extract(d.snapshot_json,'$.execution_epoch')=e.epoch
           AND NOT EXISTS(SELECT 1 FROM zeek_development_executions x WHERE x.development_id=d.id
               AND x.run_id<>e.run_id AND (x.epoch>=e.epoch OR x.status<>'settled'))",
        )?
        .query_row(
            params![
                run.session,
                run.id,
                field(&run.config, "development_id")?,
                run.config["development_epoch"].as_i64()
            ],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?
        .ok_or_else(|| {
            blocked(
                "development_changed",
                "The development was superseded, closed or is still executing.",
            )
        })?;
    let data: Value = serde_json::from_str(&raw)?;
    if data["verification_policy"] != run.config["verification_policy"]
        || data["baseline_refresh_required"] == true
    {
        return Err(blocked(
            "verification_policy_changed",
            "The development policy or baseline has changed.",
        ));
    }
    Ok(revision)
}

fn check_inputs(db: &Connection, run: &Run, saved: &Value) -> Result<()> {
    let pending = inputs::pending(db, run)?;
    let valid = pending.iter().all(|input| {
        run.status == Status::Failed
            && input["kind"] == "steer"
            && input["expected_generation"] == run.generation
    });
    let facts = run.facts(db)?;
    if !valid
        || facts.pending_input == pending.is_empty()
        || facts.pending_question
        || facts.pending_approval
        || !run.snapshot["pending_hyper_adoption"].is_null()
        || !saved["pending_approval_ids"]
            .as_array()
            .is_some_and(Vec::is_empty)
        || facts.active_children
        || facts.awaiting_children
    {
        return Err(blocked(
            "pending_input",
            "Resolve pending decisions and child work before continuing.",
        ));
    }
    effects::ensure_settled(db, Some(&run.id), None)?;
    if recovery::inflight(db,run)? || db.prepare_cached(
        "SELECT 1 FROM zeek_run_continuations WHERE run_id=?1 AND status IN ('queued','claimed')
         UNION ALL SELECT 1 FROM zeek_invocations WHERE run_id=?1 AND status NOT IN ('succeeded','failed','cancelled')
         UNION ALL SELECT 1 FROM zeek_history_runs WHERE run_id=?1 AND held=1 LIMIT 1"
    )?.exists([&run.id])?{
        return Err(blocked("unfinished_attempt","Reconcile the previous request, active work or held restoration first."));
    }
    Ok(())
}

pub(super) fn managed(db: &Connection, run: &Run) -> Result<()> {
    if run.config["execution_limit"].is_null() {
        return Ok(());
    }
    let active=db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_work_items w
         JOIN zeek_hyper_objectives g ON g.id=w.objective_id
         JOIN zeek_hyper_conversations c ON c.id=g.conversation_id
         JOIN zeek_hyper_config p ON p.id=1
         WHERE w.id=?1 AND w.run_id=?2 AND w.session_id=?3 AND w.intent='active' AND w.state='dispatched'
           AND w.management_state='managed' AND w.input_revision=g.input_revision
           AND g.intent='active' AND g.closure='open' AND g.review_required=0 AND g.restore_id IS NULL
           AND c.deleted_at IS NULL AND p.enabled AND p.dispatch_enabled
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake i WHERE i.workspace_id=w.workspace_id AND i.intake='paused')
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_dependencies e JOIN zeek_hyper_work_items downstream
                 ON downstream.id=e.downstream WHERE e.upstream=w.id AND downstream.run_id IS NOT NULL)"
    )?.exists(params![run.config["execution_limit"]["work_item_id"].as_str(),run.id,run.session])?;
    if !active {
        return Err(blocked(
            "managed_assignment_superseded",
            "The coordinator no longer authorizes this work. Review the assignment with HyperAgent.",
        ));
    }
    Ok(())
}

pub(super) fn inspect(db: &Connection, req: &Call, run: &Run) -> Result<Value> {
    run.check_version(req)?;
    run.check_generation(
        req.body["expected_generation"]
            .as_i64()
            .ok_or_else(advanced)?,
    )?;
    if req.body["expected_version"] != run.version {
        return Err(Error::invalid("If-Match and expected_version must agree."));
    }
    if !matches!(run.status, Status::Failed | Status::Cancelled)
        || run.worker.is_some()
        || run.slot
        || req.body["action"] != "continue"
        || req.body["checkpoint_ref"] != run.snapshot["checkpoint_ref"]
        || req
            .body
            .get("resume_values")
            .is_some_and(|v| !v.as_object().is_some_and(|o| o.is_empty()))
    {
        return Err(blocked(
            "continuation_checkpoint_changed",
            "Select the latest confirmed checkpoint without additional input.",
        ));
    }
    if run.snapshot["graph_version"] != "zeek-native-v1" || run.config["workflow"].is_object() {
        return Err(blocked(
            "continuation_incompatible",
            "This execution requires its own recovery or a reviewed replay.",
        ));
    }
    replay::guard(db, run)?;
    let session = current_session(db, run)?;
    let saved = checkpoints::confirmed(db, run)?;
    if saved["epoch"]!=req.epoch || saved["permission_revision"]!=permission_revision(db,&run.session)?
       || saved["message_boundary"]["context_epoch"]!=session["context_epoch"]
       || db.prepare_cached(
          "SELECT 1 FROM zeek_run_checkpoints WHERE run_id=?1 AND thread_id=?2 AND config_digest=?3
             AND (json_extract(snapshot_json,'$.step')>?4 OR parent_id=?5)"
       )?.exists(params![run.id,run.thread,run.snapshot["config_digest"].as_str(),saved["step"].as_i64(),
             run.snapshot["checkpoint_ref"]["checkpoint_id"].as_str()])? {
        return Err(blocked("continuation_authority_changed","The database, permissions or checkpoint changed."));
    }
    managed(db, run)?;
    run.validate_binding(db)?;
    let revision = development(db, run)?;
    check_inputs(db, run, &saved)?;
    if saved["verification"] != crate::verification::checkpoint(db, &run.id)? {
        return Err(blocked(
            "verification_changed",
            "Review evidence changed after the checkpoint.",
        ));
    }
    if db
        .prepare_cached("SELECT 1 FROM zeek_run_dispositions WHERE run_id=? AND generation=?")?
        .exists(params![run.id, run.generation])?
        || crate::verification::latest_decision(db, &run.id)?
            .is_some_and(|(_, d)| d.next == crate::verification::Next::Preserve)
    {
        return Err(blocked(
            "verification_already_decided",
            "Verification reached a final decision. Review the result before starting a different task.",
        ));
    }
    let journal = recovery::watermark(db, run)?;
    let state = position(db, run, &saved, &journal)?;
    Ok(
        json!({"session_version":session["version"],"development_revision":revision,
        "checkpoint":saved["digest"],"state":state,"journal":journal,
        "files":files::expected(db,run,&saved)?}),
    )
}
