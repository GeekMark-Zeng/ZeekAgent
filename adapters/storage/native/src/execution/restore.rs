//! Recover a durable native boundary without claiming it. Only the explicit
//! answer, approval or resume request in the new epoch may queue this work.
use super::{
    Status, approvals, checkpoints, conflict, field, journal, permission_revision, recovery,
    runs::Run,
};
use crate::{Call, Result, conversations, effects};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_kernel::EffectState;
use zeekagent_models::ToolCall;
use zeekagent_runtime::{Cursor, Step};

fn invalid() -> crate::Error {
    conflict("The saved execution cannot be resumed safely. Keep the backup in review.")
        .details(json!({"check":"backup_boundary"}))
}

fn authority(db: &Connection, run: &Run) -> Result<()> {
    let state = run.facts(db)?;
    let session = conversations::current(db, "session", &run.session)?;
    let conflicts = db.prepare_cached(
        "SELECT 1 FROM zeek_run_continuations WHERE run_id=?1
         UNION ALL SELECT 1 FROM zeek_history_runs WHERE run_id=?1
         UNION ALL SELECT 1 FROM zeek_messages WHERE turn_id=?2 AND status='streaming'
         UNION ALL SELECT 1 FROM zeek_invocations WHERE run_id=?1 AND (parent_id IS NOT NULL
             OR generation<>?3) AND status NOT IN ('succeeded','failed','cancelled')
         UNION ALL SELECT 1 FROM zeek_hyper_work_items WHERE run_id=?1
         UNION ALL SELECT 1 FROM zeek_grants WHERE json_extract(snapshot_json,'$.revoked_at') IS NULL
         LIMIT 1",
    )?.exists(params![run.id, run.turn, run.generation])?;
    let active = db.prepare_cached(
        "SELECT 1 FROM zeek_turns t JOIN zeek_development_executions e ON e.run_id=t.effective_run_id
         WHERE t.id=? AND t.session_id=? AND t.effective_run_id=? AND e.status='active'",
    )?.exists(params![run.turn, run.session, run.id])?;
    if run.snapshot["graph_version"] != "zeek-native-v1"
        || !run.config["workflow"].is_null()
        || !run.config["historical_boundary"].is_null()
        || !run.config["replay_preview_id"].is_null()
        || !run.snapshot["execution_limit"].is_null()
        || !run.config["execution_limit"].is_null()
        || run.config["permission_level"] != json!(run.permission)
        || run.worker.is_some()
        || !run.slot
        || !run.enabled
        || state.active_children
        || state.pending_input
        || state.awaiting_children
        || state.effects != EffectState::Clear
        || crate::delegations::unsettled(db, &run.id, run.generation)?
        || run.config["context_epoch"] != session["context_epoch"]
        || conflicts
        || !active
    {
        return Err(invalid());
    }
    run.validate_binding(db)?;
    effects::ensure_settled(db, Some(&run.id), None)
}

fn proposal(db: &Connection, run: &Run, cursor: &Cursor) -> Result<ToolCall> {
    let raw: String = db.query_row(
        "SELECT v.snapshot_json FROM zeek_messages m JOIN zeek_attempts a ON m.attempt_id=a.id
         JOIN zeek_session_messages s ON s.message_id=m.id AND s.session_id=m.owner_session_id
         JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=m.version
         WHERE a.run_id=? AND a.invocation_id=? AND m.invocation_id=a.invocation_id AND m.turn_id=?
           AND m.owner_session_id=? AND s.context_visible AND s.frozen_version IS NULL AND s.inherited_from IS NULL
           AND m.status='completed' AND json_extract(v.snapshot_json,'$.content_digest')=m.content_digest
           AND json_extract(v.snapshot_json,'$.id')=m.id
         ORDER BY s.ordinal DESC LIMIT 1",
        params![run.id, cursor.actor(), run.turn, run.session],
        |r| r.get(0),
    )?;
    let message = serde_json::from_str::<Value>(&raw)?;
    if message["role"] != "assistant"
        || message["invocation_id"] != cursor.actor()
        || message["content_digest"] != conversations::digest(&message["content_blocks"])?
        || cursor.calls_remaining() != 1
        || !cursor.tool_key().ends_with("/0")
    {
        return Err(invalid());
    }
    let calls = crate::inference::context::calls(
        message["content_blocks"].as_array().ok_or_else(invalid)?,
    )?;
    let [call] = calls.as_slice() else {
        return Err(invalid());
    };
    cursor.verify(call).map_err(|_| invalid())?;
    Ok(call.clone())
}

fn question(db: &Connection, run: &Run, cursor: &Cursor) -> Result<()> {
    let call = proposal(db, run, cursor)?;
    let prompt = call
        .arguments
        .get("prompt")
        .and_then(Value::as_str)
        .ok_or_else(invalid)?;
    if call.name != "ask_user" || prompt.trim().is_empty() {
        return Err(invalid());
    }
    let mut q = db.prepare_cached(
        "SELECT id,generation,prompt,input_id,snapshot_json,input_schema FROM zeek_run_questions
         WHERE run_id=? AND status='pending'",
    )?;
    let mut rows = q.query([&run.id])?;
    let row = rows.next()?.ok_or_else(invalid)?;
    let item = serde_json::from_str::<Value>(&row.get::<_, String>(4)?)?;
    if row.get::<_, i64>(1)? != run.generation
        || row.get::<_, String>(2)? != prompt
        || row.get::<_, Option<String>>(3)?.is_some()
        || item["id"] != row.get::<_, String>(0)?
        || item["prompt"] != prompt
        || item["generation"] != run.generation
        || item["run_id"] != run.id
        || item["status"] != "pending"
        || !item["input_id"].is_null()
        || item["input_schema"] != serde_json::from_str::<Value>(&row.get::<_, String>(5)?)?
        || item["input_schema"]
            .get("x-zeek-workflow-resume-schema")
            .is_some()
        || rows.next()?.is_some()
    {
        return Err(invalid());
    }
    Ok(())
}

fn approval(
    db: &Connection,
    run: &Run,
    cursor: &Cursor,
    renew: Option<&Call>,
    version: i64,
) -> Result<String> {
    let proposal = proposal(db, run, cursor)?;
    // Only a single direct fetch can be matched without re-opening any
    // workspace path, loading search credentials or replaying a redirect.
    if proposal.name != "web_fetch"
        || proposal
            .arguments
            .keys()
            .any(|k| !matches!(k.as_str(), "url" | "allow_private"))
    {
        return Err(invalid());
    }
    let url = zeekagent_network::normalize(
        proposal
            .arguments
            .get("url")
            .and_then(Value::as_str)
            .ok_or_else(invalid)?,
    )
    .map_err(|_| invalid())?;
    let private = match proposal.arguments.get("allow_private") {
        Some(value) => value.as_bool().ok_or_else(invalid)?,
        None => false,
    };
    let key = format!("{}/web/0", cursor.tool_key());
    let [id]: [String; 1] = serde_json::from_value(run.snapshot["pending_approval_ids"].clone())?;
    approvals::check(
        db,
        approvals::Owner {
            run: Some(&run.id),
            job: None,
            generation: Some(run.generation),
        },
        std::slice::from_ref(&id),
        true,
    )?;
    let mut item = conversations::current(db, "approval", &id)?;
    let operation = field(&item, "operation_id")?;
    let op = effects::get(db, operation)?;
    let action = &op["normalized_action"];
    let expected = effects::digest(&json!({
        "action": action, "target": op["target"], "execution_context": op["execution_context"]
    }))?;
    let untouched = db.prepare_cached(
        "SELECT 1 FROM zeek_operations WHERE id=? AND logical_key=? AND status='not_started'
           AND claim_token IS NULL
           AND NOT EXISTS (SELECT 1 FROM zeek_effect_permits WHERE operation_id=zeek_operations.id)
           AND NOT EXISTS (SELECT 1 FROM zeek_operation_resolutions WHERE operation_id=zeek_operations.id)",
    )?.exists(params![operation, key])?;
    if !untouched
        || op["invocation_id"] != cursor.actor()
        || op["action_digest"] != expected
        || op["status"] != "not_started"
        || !op["result"].is_null()
        || op["version"] != 1
        || item["version"] != version
        || version > 1 && item["allowed_grant_scopes"] != json!(["none"])
        || op["execution_context"]["mode"] != run.config["execution_mode"]
        || op["execution_context"]["working_copy_id"] != json!(run.copy)
        || !op["execution_context"]["candidate_task_id"].is_null()
        || op["permission_epoch"] != permission_revision(db, &run.session)?
        || action["adapter"] != proposal.name
        || action["tool"] != proposal.name
        || action["arguments"] != json!({"allow_private":private,"url":url.as_str()})
        || action["high_risk"] != private
        || item["high_risk"] != private
        || op["target"] != json!({"workspace_id":run.workspace,"url":url.as_str()})
        || !item["expires_at"].is_null()
        || !item["allowed_grant_scopes"]
            .as_array()
            .is_some_and(|scopes| scopes.iter().any(|v| v == "none"))
        || item["allowed_decisions"] != json!(["approve", "reject"])
    {
        return Err(invalid());
    }
    if let Some(req) = renew {
        item["version"] = json!(version.checked_add(1).ok_or_else(invalid)?);
        item["updated_at"] = json!(req.now);
        item["allowed_grant_scopes"] = json!(["none"]);
        if db.execute(
            "UPDATE zeek_approvals SET version=version+1,snapshot_json=?
            WHERE id=? AND version=? AND status='pending' AND decision_json IS NULL",
            params![item.to_string(), id, version],
        )? != 1
        {
            return Err(invalid());
        }
    } else if item["allowed_grant_scopes"] != json!(["none"]) {
        return Err(invalid());
    }
    Ok(id)
}

fn inspect(
    db: &Connection,
    run: &Run,
    saved: &Value,
    epoch: &str,
    renew: Option<&Call>,
    version: i64,
) -> Result<Option<String>> {
    authority(db, run)?;
    recovery::require_boundary(db, run, saved)?;
    let actor = field(&saved["state"], "actor")?;
    let cursor = Cursor::resume(saved["state"].clone(), &run.id, run.generation, actor)
        .map_err(|_| invalid())?;
    let invocation = journal::invocation(db, run, actor)?;
    let model_count: u64 = db.query_row(
        "SELECT count(*) FROM zeek_attempts WHERE run_id=? AND invocation_id=? AND kind='model' AND status='succeeded'",
        params![run.id, actor],
        |r| r.get(0),
    )?;
    let main = db
        .prepare_cached("SELECT 1 FROM zeek_invocations WHERE id=? AND execution_key=?")?
        .exists(params![actor, format!("main/{}", run.generation)])?;
    let boundary = &saved["message_boundary"];
    let advanced = db.prepare_cached(
        "SELECT 1 FROM zeek_invocations WHERE run_id=?1 AND id<>?2 AND status NOT IN ('succeeded','failed','cancelled')
         UNION ALL SELECT 1 FROM zeek_attempts WHERE run_id=?1 AND execution_key=?3
         UNION ALL SELECT 1 FROM zeek_session_messages l JOIN zeek_messages m ON l.message_id=m.id
            JOIN zeek_message_versions v ON v.message_id=m.id AND m.version=v.version
            WHERE l.session_id=?4 AND m.turn_id=?5 AND (l.link_seq>?6 OR v.search_id>?7) LIMIT 1",
    )?.exists(params![
        run.id, actor, cursor.model_key(), run.session, run.turn,
        boundary["membership"].as_i64().ok_or_else(invalid)?,
        boundary["version"].as_i64().ok_or_else(invalid)?,
    ])?;
    if !main
        || advanced
        || saved["epoch"] != epoch
        || saved["permission_revision"] != permission_revision(db, &run.session)?
        || boundary["context_epoch"] != run.config["context_epoch"]
        || saved["pending_input_ids"] != json!([])
        || (renew.is_none()
            && saved["pending_approval_ids"] != run.snapshot["pending_approval_ids"])
        || actor.is_empty()
        || invocation["kind"] != "main_agent"
        || invocation["status"] != "running"
        || invocation["model_ref"] != run.config["model_ref"]
        || !invocation["parent_id"].is_null()
        || model_count != cursor.cycle()
    {
        return Err(invalid());
    }
    let state = run.facts(db)?;
    let untouched: u64 = db.query_row(
        "SELECT count(*) FROM zeek_operations WHERE run_id=? AND status='not_started'",
        [&run.id],
        |r| r.get(0),
    )?;
    match (
        run.status,
        cursor.step(),
        state.pending_question,
        state.pending_approval,
        untouched,
    ) {
        (Status::Paused, Step::Model, false, false, 0) => Ok(None),
        (Status::WaitingInput, Step::AwaitAnswer, true, false, 0) => {
            question(db, run, &cursor)?;
            Ok(None)
        }
        (Status::WaitingApproval, Step::Tools, false, true, 1) => {
            approval(db, run, &cursor, renew, version).map(Some)
        }
        _ => Err(invalid()),
    }
}

fn renewed_version(item: &Value) -> Result<i64> {
    match item.get("approval_version") {
        // The original handoff format could only produce version two.
        None => Ok(2),
        Some(v) => v.as_i64().filter(|v| *v >= 2).ok_or_else(invalid),
    }
}

fn prior_version(receipts: &[Value], run: &Run, saved: &Value) -> Result<i64> {
    let Some(current) = run.snapshot["pending_approval_ids"][0].as_str() else {
        return Ok(1);
    };
    let mut matching = receipts
        .iter()
        .filter(|item| item["approval_id"] == current);
    let Some(item) = matching.next() else {
        return Ok(1);
    };
    if matching.next().is_some()
        || item["run_id"] != run.id
        || item["session_id"] != run.session
        || item["checkpoint_digest"] != saved["digest"]
    {
        return Err(invalid());
    }
    renewed_version(item)
}

pub(crate) fn prepare(
    db: &Connection,
    req: &Call,
    prior: &str,
    session: &str,
    id: &str,
    receipts: &[Value],
) -> Result<Value> {
    super::transaction(db, req)?;
    let run = Run::load(db, id)?;
    if run.session != session || prior == req.epoch {
        return Err(invalid());
    }
    let saved = checkpoints::confirmed(db, &run)?;
    let version = prior_version(receipts, &run, &saved)?;
    let approval_id = inspect(db, &run, &saved, prior, Some(req), version)?;
    let fresh = checkpoints::publish(db, req, run, saved["state"].clone())?;
    if fresh["parent"]["digest"] != saved["digest"] || fresh["epoch"] != req.epoch {
        return Err(invalid());
    }
    let mut item = json!({"session_id":session,"run_id":id,"source_digest":saved["digest"],
        "checkpoint_digest":fresh["digest"],"approval_id":approval_id});
    if approval_id.is_some() {
        item["approval_version"] = json!(version.checked_add(1).ok_or_else(invalid)?);
    }
    Ok(item)
}

pub(crate) fn verify(db: &Connection, item: &Value, prior: &str, current: &str) -> Result<()> {
    let run = Run::load(db, field(item, "run_id")?)?;
    let saved = checkpoints::confirmed(db, &run)?;
    let parent = checkpoints::by_id(
        db,
        &run,
        field(&saved["parent"]["reference"], "checkpoint_id")?,
    )?;
    if item["session_id"] != run.session
        || item["checkpoint_digest"] != saved["digest"]
        || item["source_digest"] != parent["digest"]
        || parent["epoch"] != prior
        || parent["generation"] != run.generation
        || parent["permission_revision"] != saved["permission_revision"]
        || parent["journal_digest"] != saved["journal_digest"]
        || parent["state"] != saved["state"]
        || item["approval_id"]
            != json!(inspect(
                db,
                &run,
                &saved,
                current,
                None,
                renewed_version(item)?
            )?)
    {
        return Err(invalid());
    }
    Ok(())
}
