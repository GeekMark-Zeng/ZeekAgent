//! Checkpoints and their active pointer commit together. A continuation
//! must prove the complete ancestry and the immutable configuration again.
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::HashSet;

use super::{Lease, Status, conflict, field, runs::Run};
use crate::{Call, Error, Result, conversations::digest, new_id};

const FORMAT: &str = "zeekagent.checkpoint.v1";
const RUNTIME: &str = "zeekagent.runtime.v1";
mod external;
mod mcp;
pub(crate) use external::ExternalCheckpoint;
pub(crate) use mcp::McpCheckpoint;

fn broken() -> Error {
    conflict("The checkpoint chain cannot be verified. Reconcile the interrupted run.")
}

fn reference(run: &Run, id: &str) -> Value {
    json!({"thread_id":run.thread,"checkpoint_ns":"","checkpoint_id":id,
        "graph_version":run.snapshot["graph_version"],"config_digest":run.snapshot["config_digest"]})
}

pub(super) fn read(db: &Connection, run: &Run, full: bool) -> Result<Option<Value>> {
    walk(db, run, full, None)
}

pub(super) fn by_id(db: &Connection, run: &Run, id: &str) -> Result<Value> {
    if !db
        .prepare_cached("SELECT 1 FROM zeek_run_checkpoints WHERE run_id=? AND checkpoint_id=?")?
        .exists([&run.id, id])?
    {
        return Err(Error::new(
            410,
            "checkpoint_expired",
            "The checkpoint is no longer retained.",
        ));
    }
    if run.snapshot["graph_version"] != "zeek-native-v1"
        || run.config["historical_boundary"].is_object()
            && db
                .prepare_cached(
                    "SELECT 1 FROM zeek_run_checkpoints WHERE run_id=? AND checkpoint_id=?
            AND json_extract(snapshot_json,'$.format')='zeekagent.legacy.checkpoint.v1'",
                )?
                .exists([run.id.as_str(), id])?
    {
        return super::legacy::retained(db, run, id);
    }
    walk(db, run, true, Some(id))?.ok_or_else(Error::missing)
}

fn walk(db: &Connection, run: &Run, full: bool, target: Option<&str>) -> Result<Option<Value>> {
    let mut next = run.snapshot["checkpoint_ref"].clone();
    if next.is_null() {
        if run.snapshot["checkpoint_sync"] != "unverified"
            || db
                .prepare_cached(
                    "SELECT 1 FROM zeek_run_checkpoints c WHERE c.run_id=? AND NOT EXISTS(
                    SELECT 1 FROM zeek_history_handoffs h WHERE h.run_id=c.run_id
                      AND json_extract(c.snapshot_json,'$.format')='zeekagent.legacy.checkpoint.v1'
                      AND c.config_digest=json_extract(h.previous_ref,'$.config_digest'))",
                )?
                .exists([&run.id])?
        {
            return Err(broken());
        }
        return Ok(None);
    }
    if run.snapshot["checkpoint_sync"] != "confirmed" {
        return Err(broken());
    }
    let mut seen = HashSet::new();
    let mut expected = None;
    let mut generation = run.generation;
    let mut head = None;
    let mut level = None;
    let mut stmt=db.prepare_cached(
        "SELECT snapshot_json,digest,generation,parent_id
         FROM zeek_run_checkpoints WHERE checkpoint_id=? AND run_id=? AND thread_id=? AND config_digest=?"
    )?;
    loop {
        let id = field(&next, "checkpoint_id")?;
        if reference(run, id) != next || !seen.insert(id.to_owned()) {
            return Err(broken());
        }
        let (raw, hash, source, parent): (String, String, i64, Option<String>) = stmt
            .query_row(
                params![
                    id,
                    run.id,
                    run.thread,
                    field(&run.snapshot, "config_digest")?
                ],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
            )
            .optional()?
            .ok_or_else(broken)?;
        let mut record: Value = serde_json::from_str(&raw)?;
        let step = record["step"]
            .as_i64()
            .filter(|s| *s >= 0)
            .ok_or_else(broken)?;
        if source > generation
            || record["generation"] != source
            || record["format"] != FORMAT
            || record["reference"] != next
            || record["run_id"] != run.id
            || record["session_id"] != run.session
            || record["turn_id"] != run.turn
            || record["state"]["format"] != RUNTIME
            || level.is_some_and(|n| n != step)
            || expected.as_ref().is_some_and(|v| v != &hash)
            || digest(&record)? != hash
        {
            return Err(broken());
        }
        next = record["parent"]["reference"].clone();
        generation = source;
        expected = record["parent"]["digest"].as_str().map(str::to_owned);
        if parent.as_deref() != next["checkpoint_id"].as_str()
            || parent.is_some() != expected.is_some()
            || (step == 0) != parent.is_none()
            || (parent.is_none() && !record["parent"].is_null())
        {
            return Err(broken());
        }
        if head.is_none() && target.is_none_or(|id| record["reference"]["checkpoint_id"] == id) {
            record["digest"] = json!(hash);
            head = Some(record);
        }
        if !full || parent.is_none() {
            break;
        }
        level = Some(step - 1);
    }
    Ok(head)
}

pub fn checkpoint(db: &Connection, lease: &Lease) -> Result<Option<Value>> {
    let mut req = Call::new("readCheckpoint");
    req.epoch = lease.epoch.clone();
    let run = Run::leased(db, &req, lease)?;
    read(db, &run, true)
}

pub fn save_checkpoint(db: &Connection, req: &Call, lease: &Lease, state: Value) -> Result<Value> {
    let run = Run::leased(db, req, lease)?;
    if run.status != Status::Running || state["format"] != RUNTIME {
        return Err(conflict(
            "Only the current runtime can save this checkpoint.",
        ));
    }
    publish(db, req, run, state)
}

/// A scope decision can finish after the model's proposal but before
/// approval is requested. Capture the exact pre-decision head. Publishing
/// a new head may only carry forward that same pending tool cursor.
pub struct ScopeCheckpoint {
    digest: String,
}

impl ScopeCheckpoint {
    pub fn capture(
        db: &Connection,
        req: &Call,
        lease: &Lease,
        parent: &str,
    ) -> Result<Option<Self>> {
        let run = Run::leased(db, req, lease)?;
        let Some(saved) = read(db, &run, true)? else {
            return Ok(None);
        };
        if saved["state"]["actor"] != parent || saved["state"]["step"] != "tools" {
            return Ok(None);
        }
        let facts = run.facts(db)?;
        if facts.pending_input || facts.active_children || facts.awaiting_children {
            return Ok(None);
        }
        if saved["generation"] != run.generation
            || saved["epoch"] != req.epoch
            || saved["permission_revision"] != super::permission_revision(db, &run.session)?
        {
            return Err(broken());
        }
        super::recovery::require_boundary(db, &run, &saved)?;
        Ok(Some(Self {
            digest: field(&saved, "digest")?.into(),
        }))
    }

    pub fn finish(self, db: &Connection, req: &Call, lease: &Lease) -> Result<()> {
        let run = Run::leased(db, req, lease)?;
        let mut saved = confirmed(db, &run)?;
        if saved["digest"] != self.digest
            || saved["epoch"] != req.epoch
            || saved["permission_revision"] != super::permission_revision(db, &run.session)?
        {
            return Err(broken());
        }
        let facts = run.facts(db)?;
        if !facts.pending_input && !facts.active_children && !facts.awaiting_children {
            save_checkpoint(db, req, lease, saved["state"].take())?;
        }
        Ok(())
    }
}

fn workflow(db: &Connection, id: &str) -> Result<Run> {
    let run = Run::load(db, id)?;
    if !run.config["workflow"].is_object()
        || !run.snapshot["workflow_version_id"]
            .as_str()
            .is_some_and(|v| !v.is_empty())
        || run.snapshot["graph_version"] != "zeek-native-v1"
    {
        return Err(Error::missing());
    }
    Ok(run)
}

pub fn read_debug_checkpoint(
    db: &Connection,
    run_id: &str,
    checkpoint_id: Option<&str>,
) -> Result<Value> {
    let run = workflow(db, run_id)?;
    match checkpoint_id {
        Some(id) => by_id(db, &run, id),
        None => confirmed(db, &run),
    }
}

/// Only the internal workflow debugger can offer a validated state edit.
/// Append a new child record. Never mutate or detach the existing chain.
pub fn replace_debug_checkpoint(
    db: &Connection,
    req: &Call,
    run_id: &str,
    generation: i64,
    expected_ref: &Value,
    state: Value,
) -> Result<Value> {
    super::transaction(db, req)?;
    let run = workflow(db, run_id)?;
    run.check_generation(generation)?;
    if !run.enabled
        || run.status != Status::Paused
        || !run.slot
        || run.worker.is_some()
        || &run.snapshot["checkpoint_ref"] != expected_ref
        || state["format"] != RUNTIME
        || db
            .prepare_cached("SELECT 1 FROM zeek_run_continuations WHERE run_id=?")?
            .exists([run_id])?
    {
        return Err(conflict(
            "The workflow is no longer paused at this checkpoint.",
        ));
    }
    let saved = confirmed(db, &run)?;
    crate::effects::ensure_settled(db, Some(run_id), None)?;
    super::recovery::require_boundary(db, &run, &saved)?;
    let facts = run.facts(db)?;
    if saved["epoch"] != req.epoch
        || saved["permission_revision"] != super::permission_revision(db, &run.session)?
        || saved["pending_input_ids"] != run.snapshot["pending_input_ids"]
        || facts.pending_approval
        || facts.pending_question
        || facts.active_children
    {
        return Err(conflict(
            "Resolve the pending state before editing this checkpoint.",
        ));
    }
    publish(db, req, run, state)
}

pub(super) fn publish(db: &Connection, req: &Call, run: Run, state: Value) -> Result<Value> {
    publish_recovery(db, req, run, state, Value::Null)
}

pub(super) fn publish_recovery(
    db: &Connection,
    req: &Call,
    mut run: Run,
    state: Value,
    guard: Value,
) -> Result<Value> {
    let previous = read(db, &run, false)?;
    let revision = super::change_record::pin(db, &run)?;
    let verification = crate::verification::checkpoint(db, &run.id)?;
    let journal = super::recovery::watermark(db, &run)?;
    let authority = super::permission_revision(db, &run.session)?;
    if let Some(latest) = &previous
        && latest["terminal_boundary"] == guard
        && latest["generation"] == run.generation
        && latest["state"] == state
        && latest["verification"] == verification
        && latest["journal_digest"] == journal
        && latest["permission_revision"] == authority
        && latest["epoch"] == req.epoch
        && latest["changes_revision"].as_str() == revision.as_deref()
        && latest["pending_input_ids"] == run.snapshot["pending_input_ids"]
        && latest["pending_approval_ids"] == run.snapshot["pending_approval_ids"]
    {
        return Ok(previous.expect("present checkpoint"));
    }
    let id = new_id("checkpoint");
    let step = if let Some(prior) = &previous {
        prior["step"]
            .as_i64()
            .and_then(|s| s.checked_add(1))
            .ok_or_else(broken)?
    } else {
        0
    };
    let parent = previous
        .as_ref()
        .map(|prior| json!({"reference":prior["reference"],"digest":prior["digest"]}));
    let reference = reference(&run, &id);
    // Auto-incremented journal positions disambiguate streaming edits and
    // turns accepted in the same clock tick. Only two integers are retained.
    let (membership, version): (i64, i64) = db
        .prepare_cached(
            "SELECT coalesce((SELECT max(link_seq) FROM zeek_session_messages),0),
            coalesce((SELECT max(search_id) FROM zeek_message_versions),0)",
        )?
        .query_row([], |r| Ok((r.get(0)?, r.get(1)?)))?;
    let mut record = json!({
        "format":FORMAT,"reference":reference,"parent":parent,"step":step,"run_id":run.id,
        "session_id":run.session,"turn_id":run.turn,"generation":run.generation,"created_at":req.now,
        "changes_revision":revision,"journal_digest":journal,"permission_revision":authority,"epoch":req.epoch,
        "message_boundary":{"membership":membership,"version":version,"context_epoch":run.config["context_epoch"]},
        "pending_input_ids":run.snapshot["pending_input_ids"],
        "pending_approval_ids":run.snapshot["pending_approval_ids"]
    });
    record["state"] = state;
    record["verification"] = verification;
    if !guard.is_null() {
        record["terminal_boundary"] = guard;
    }
    let hash = digest(&record)?;
    db.execute(
        "INSERT INTO zeek_run_checkpoints(checkpoint_id,run_id,generation,thread_id,parent_id,config_digest,
             digest,created_at,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?)",
        params![id,run.id,run.generation,run.thread,run.snapshot["checkpoint_ref"]["checkpoint_id"].as_str(),
             field(&run.snapshot,"config_digest")?,hash,req.now,record.to_string()]
    )?;
    super::history::publish(db, &run, &record)?;
    run.snapshot["checkpoint_ref"] = reference.clone();
    run.snapshot["checkpoint_sync"] = json!("confirmed");
    run.save(db, req)?;
    run.event(
        db,
        req,
        "checkpoint.confirmed",
        json!({"checkpoint_ref":reference,"superstep":step}),
    )?;
    record["digest"] = json!(hash);
    Ok(record)
}

pub(super) fn confirmed(db: &Connection, run: &Run) -> Result<Value> {
    let current = read(db, run, true)?.ok_or_else(broken)?;
    if current["generation"] != run.generation {
        return Err(broken());
    }
    Ok(current)
}
