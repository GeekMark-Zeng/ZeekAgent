//! A checkpoint identifies an exact journal boundary. A run may offer
//! continuation only if no later dispatch, settlement or materialized input
//! has changed the position. Reconciliation never submits a model request.
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_kernel::{EffectState, Transition};

use super::{Action, Status, checkpoints, conflict, journal, runs::Run, streams};
use crate::{Call, Result, conversations::digest};

pub(super) fn watermark(db: &Connection, run: &Run) -> Result<String> {
    journal_position(db, run, None)
}

/// For one proven interrupted effect, compare the saved position to the
/// exact pre-dispatch journal. No unrelated advancement can be ignored.
pub(super) fn journal_position(
    db: &Connection,
    run: &Run,
    interrupted: Option<(&str, &str)>,
) -> Result<String> {
    // Keep payloads and private provider state out of this comparison.
    // An unstarted approval proposal has not crossed the effect boundary.
    let raw:String=db.prepare_cached(
        "SELECT json_object(
            'attempts',(SELECT json_group_array(json_array(id,version,status) ORDER BY ordinal)
                        FROM zeek_attempts WHERE run_id=?1 AND id IS NOT ?2),
            'effects',(SELECT json_group_array(json_array(id,version,status) ORDER BY id)
                        FROM zeek_operations WHERE run_id=?1 AND status<>'not_started' AND id IS NOT ?3),
            'messages',(SELECT json_group_array(json_array(m.id,m.version,m.status,m.content_digest) ORDER BY a.ordinal)
                        FROM zeek_attempts a JOIN zeek_message_streams s ON s.attempt_id=a.id
                        JOIN zeek_messages m ON m.id=s.message_id WHERE a.run_id=?1),
            'inputs',(SELECT json_group_array(id ORDER BY id) FROM zeek_run_inputs
                      WHERE run_id=?1 AND status='applied'))"
    )?.query_row(params![run.id,interrupted.map(|v|v.0),interrupted.map(|v|v.1)],|row|row.get(0))?;
    digest(&Value::String(raw))
}

pub(super) fn inflight(db: &Connection, run: &Run) -> Result<bool> {
    has_unfinished(db, run, false)
}

// A human disposition allows an interrupted request to be abandoned.
// It cannot replace the provider receipt needed to resume a checkpoint.
fn has_unfinished(db: &Connection, run: &Run, abandoning: bool) -> Result<bool> {
    Ok(db
        .prepare_cached(
            "SELECT 1 FROM zeek_attempts WHERE run_id=?1 AND status='running'
         UNION ALL SELECT 1 FROM zeek_attempts a JOIN zeek_message_streams s ON s.attempt_id=a.id
              JOIN zeek_messages m ON m.id=s.message_id WHERE a.run_id=?1 AND m.status='streaming'
         UNION ALL SELECT 1 FROM zeek_operations o JOIN zeek_model_requests m ON m.operation_id=o.id
              WHERE o.run_id=?1 AND m.receipt_json IS NULL
                AND NOT (?2 AND o.status IN ('failed','not_started','succeeded') AND EXISTS(
                    SELECT 1 FROM zeek_operation_resolutions d WHERE d.operation_id=o.id
                    AND json_extract(d.request_json,'$.expected_version')=o.version-1
                    AND json_extract(d.request_json,'$.action_digest')=json_extract(o.snapshot_json,'$.action_digest')))
         LIMIT 1",
        )?
        .exists(params![run.id,abandoning])?)
}

pub(super) fn require_boundary(db: &Connection, run: &Run, saved: &Value) -> Result<()> {
    if saved["journal_digest"] != watermark(db, run)? || inflight(db, run)? {
        return Err(conflict(
            "The execution journal advanced beyond this checkpoint. Reconcile it before continuing.",
        ));
    }
    Ok(())
}

pub(super) fn close_idle(db: &Connection, req: &Call, run: &Run, outcome: &str) -> Result<()> {
    if has_unfinished(db, run, outcome == "cancelled")? {
        return Err(conflict(
            "Reconcile the active attempts before closing this execution.",
        ));
    }
    db.execute(
        "UPDATE zeek_invocations SET status=?1,version=version+1,updated_at=?2,snapshot_json=json_set(
         snapshot_json,'$.status',?1,'$.updated_at',?2,'$.version',version+1)
         WHERE run_id=?3 AND generation=?4 AND parent_id IS NULL
           AND (status='running' OR (?1='cancelled' AND status IN
               ('waiting_input','waiting_approval','recovery_required','paused')))
           AND NOT EXISTS(SELECT 1 FROM zeek_invocations c WHERE c.parent_id=zeek_invocations.id
                          AND c.status NOT IN ('succeeded','failed','cancelled'))",
        params![outcome,req.now,run.id,run.generation]
    )?;
    Ok(())
}

fn pause(db: &Connection, req: &Call, run: &mut Run) -> Result<bool> {
    if run.status != Status::Running || run.worker.is_none() || !run.slot || inflight(db, run)? {
        return Ok(false);
    }
    let facts = run.facts(db)?;
    if facts.effects != EffectState::Clear
        || facts.active_children
        || facts.pending_approval
        || facts.pending_question
        || run.current_authority(db).is_err()
    {
        return Ok(false);
    }
    let saved = match checkpoints::confirmed(db, run) {
        Ok(saved) => saved,
        Err(_) => {
            if !run.snapshot["checkpoint_ref"].is_null() {
                run.snapshot["checkpoint_sync"] = json!("mismatch");
            }
            return Ok(false);
        }
    };
    if require_boundary(db, run, &saved).is_err()
        || saved["permission_revision"] != super::permission_revision(db, &run.session)?
        || saved["epoch"] != req.epoch
    {
        return Ok(false);
    }
    let reason = "The previous worker stopped at a verified checkpoint. Continue when ready.";
    let plan = run.plan(
        db,
        Transition::Worker(&Action::Pause {
            reason: reason.into(),
        }),
    )?;
    run.transition(db, req, plan, None, Some(reason))?;
    db.execute(
        "DELETE FROM zeek_run_continuations WHERE run_id=?",
        [&run.id],
    )?;
    Ok(true)
}

pub(super) fn reconcile(db: &Connection, req: &Call, run: &mut Run) -> Result<bool> {
    if pause(db, req, run)? {
        return Ok(true);
    }
    if checkpoints::McpCheckpoint::interrupt(db, req, run)?
        || checkpoints::ExternalCheckpoint::interrupt(db, req, run)?
    {
        // The run still transitions to recovery_required. Its one pending
        // invocation can resume only after a typed receipt and explicit user action.
        return Ok(false);
    }
    // Seal lost local attempts in reverse order, retaining the last committed
    // prefix and unavailable usage. No external receipt is inferred here.
    let ids=db.prepare_cached(
        "SELECT a.id FROM zeek_attempts a JOIN zeek_invocations i ON i.id=a.invocation_id
         LEFT JOIN zeek_message_streams s ON s.attempt_id=a.id LEFT JOIN zeek_messages m ON m.id=s.message_id
         WHERE a.run_id=? AND i.generation=? AND (a.status='running' OR m.status='streaming')
         ORDER BY a.ordinal DESC"
    )?.query_map(params![run.id,run.generation],|r|r.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
    for id in ids {
        let item = journal::attempt(db, run, &id)?;
        streams::orphan(db, req, run, &item)?;
        if item["status"] == "running" {
            journal::lose_attempt(db, req, run, &id)?;
        }
    }
    db.execute(
        "UPDATE zeek_invocations SET status='failed',version=version+1,updated_at=?1,
           snapshot_json=json_set(snapshot_json,'$.status','failed','$.version',version+1,'$.updated_at',?1)
         WHERE run_id=?2 AND generation=?3 AND status='running'",
        params![req.now,run.id,run.generation]
    )?;
    crate::delegations::recover(db, &run.id, run.generation)?;
    Ok(false)
}
