//! Consume a previously admitted question answer, without redispatching the graph.
//!
//! Only the deterministic ask_user result is settled. The next executable action
//! still requires the normal runtime's ownership, scope and permission checks.

use std::collections::BTreeSet;

use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::record::{Record, digest, id};
use crate::{CheckpointKey, Error, History, Result, data_version, parse};

mod recovery;

fn stored(db: &Connection, line: &[u8]) -> Result<Record> {
    parse(&crate::blocks::Cache::default().expand(db, line)?)
}

/// Borrow the exact offline review transaction. The caller validates the
/// signed logical graph, physical frames and all retention links first.
/// This reader has no write or scheduling authority.
pub struct Reviewed<'a>(&'a Connection);

impl<'a> Reviewed<'a> {
    pub fn open(db: &'a Connection, expected: &str) -> Result<Self> {
        if db.is_autocommit()||!crate::record::valid_hash(expected)||
            !db.prepare_cached("SELECT 1 FROM zeek_history_transfer WHERE id=1 AND stage='review' AND review_digest=?")?
                .exists([expected])?{
            return Err(Error::Blocked)
        }
        Ok(Self(db))
    }
    fn boundary(&self, session: &str, run: &str) -> Result<Boundary> {
        let (boundary, _, _) = read_run(self.0, session, run)?;
        if self
            .0
            .prepare_cached("SELECT 1 FROM zeek_history_expired WHERE owner=?")?
            .exists([&boundary.checkpoint.thread_id])?
        {
            return Err(Error::Blocked);
        }
        Ok(boundary)
    }
    pub fn answer(&self, session: &str, run: &str) -> Result<AnswerStep> {
        answer(self.0, &self.boundary(session, run)?)
    }
    pub fn recoverable(&self, session: &str, run: &str) -> Result<Recovery> {
        self.boundary(session, run)?;
        recovery::inspect(self.0, session, run)
    }
}
pub use recovery::{Pending, Recovery};

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Boundary {
    pub session_id: String,
    pub run_id: String,
    pub version: u64,
    pub generation: u64,
    pub checkpoint: CheckpointKey,
    pub graph_version: String,
    pub config_digest: String,
}

#[derive(Clone, Deserialize, Eq, PartialEq, Serialize)]
pub struct ToolResult {
    pub interrupt_id: String,
    pub question_id: String,
    pub tool_call_id: String,
    pub input_id: String,
    pub answer: String,
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
pub struct RetainedEffect {
    pub operation_id: String,
    pub logical_key: String,
    pub action_digest: String,
}

#[derive(Clone, Deserialize, Eq, PartialEq, Serialize)]
pub struct AnswerStep {
    pub source: Boundary,
    pub dispatch_id: String,
    pub invocation_id: String,
    pub result: ToolResult,
    pub completed: Vec<RetainedEffect>,
}

fn exactly_one(value: &Value) -> Result<&Value> {
    match value.as_array().map(Vec::as_slice) {
        Some([item]) => Ok(item),
        _ => Err(Error::Blocked),
    }
}

fn list(value: &Value) -> Result<&[Value]> {
    value.as_array().map(Vec::as_slice).ok_or(Error::Identity)
}

fn read_run(db: &Connection, session: &str, run: &str) -> Result<(Boundary, Value, bool)> {
    let row: Vec<u8> = db
        .query_row(
            "SELECT source FROM zeek_history_records WHERE kind='run' AND owner=? AND id=?",
            [session, run],
            |row| row.get(0),
        )
        .optional()?
        .ok_or(Error::Identity)?;
    let Record::Run {
        snapshot,
        requires_review,
        owns_slot,
    } = parse(&row)?
    else {
        return Err(Error::Identity);
    };
    let reference = &snapshot["checkpoint_ref"];
    if reference.is_null() {
        return Err(Error::Blocked);
    }
    if snapshot["session_id"] != session
        || snapshot["id"] != run
        || snapshot["config_digest"] != reference["config_digest"]
        || snapshot["graph_version"] != reference["graph_version"]
        || snapshot["thread_id"] != reference["thread_id"]
        || reference["checkpoint_ns"] != ""
    {
        return Err(Error::Identity);
    }
    let boundary = Boundary {
        session_id: session.into(),
        run_id: run.into(),
        version: snapshot["version"].as_u64().ok_or(Error::Identity)?,
        generation: snapshot["generation"].as_u64().ok_or(Error::Identity)?,
        config_digest: id(reference, "config_digest")?.into(),
        graph_version: id(reference, "graph_version")?.into(),
        checkpoint: CheckpointKey {
            thread_id: id(reference, "thread_id")?.into(),
            checkpoint_ns: String::new(),
            checkpoint_id: id(reference, "checkpoint_id")?.into(),
        },
    };
    Ok((boundary, snapshot, requires_review || !owns_slot))
}

fn fact(db: &Connection, kind: &str, run: &str, identity: &str) -> Result<Value> {
    let raw: Vec<u8> = db
        .query_row(
            "SELECT source FROM zeek_history_records WHERE kind=? AND owner=? AND id=?",
            [kind, run, identity],
            |row| row.get(0),
        )
        .optional()?
        .ok_or(Error::Blocked)?;
    let Record::Fact { category, snapshot } = stored(db, &raw)? else {
        return Err(Error::Identity);
    };
    if category != kind || snapshot["run_id"] != run || snapshot["id"] != identity {
        return Err(Error::Identity);
    }
    Ok(snapshot)
}

fn ledger(
    db: &Connection,
    source: &Boundary,
    pending: Option<(&str, &str)>,
) -> Result<Vec<RetainedEffect>> {
    let mut query = db.prepare(
        "SELECT source FROM zeek_history_records WHERE owner=? AND kind IN ('operation','process','approval','attempt')
         ORDER BY kind,id",
    )?;
    let mut rows = query.query([&source.run_id])?;
    let mut completed = Vec::new();
    let mut seen = BTreeSet::new();
    while let Some(row) = rows.next()? {
        let raw = row.get_ref(0)?.as_blob().map_err(|_| Error::Integrity)?;
        let Record::Fact { category, snapshot } = parse(raw)? else {
            return Err(Error::Identity);
        };
        match (category.as_str(), id(&snapshot, "status")?) {
            ("approval", "pending") if pending.is_some_and(|(a, _)| snapshot["id"] == a) => {}
            ("operation", "not_started") if pending.is_some_and(|(_, o)| snapshot["id"] == o) => {}
            ("operation", "succeeded") => {
                let logical = id(&snapshot, "logical_key")?;
                let action = id(&snapshot, "action_digest")?;
                if !digest(action)
                    || !seen.insert(logical.to_owned())
                    || snapshot["generation"]
                        .as_u64()
                        .is_none_or(|v| v == 0 || v > source.generation)
                    || !snapshot["job_id"].is_null()
                {
                    return Err(Error::Identity);
                }
                completed.push(RetainedEffect {
                    operation_id: id(&snapshot, "id")?.into(),
                    logical_key: logical.into(),
                    action_digest: action.into(),
                });
            }
            ("attempt", "succeeded" | "failed" | "cancelled")
            | ("process", "exited" | "failed" | "stopped")
            | ("approval", "approved" | "rejected" | "expired" | "superseded") => {}
            // An unknown operation, an active process or a pending grant prevents
            // even local continuation. Failed effects need a separate policy decision.
            _ => return Err(Error::Blocked),
        }
    }
    Ok(completed)
}

struct Interrupt {
    key: CheckpointKey,
    channels: Value,
    task: String,
    interrupt: Value,
}

fn waiting_node(db: &Connection, thread: &str, namespace: &str) -> Result<Interrupt> {
    let raw: Vec<u8> = db.query_row(
        "SELECT source FROM zeek_history_records WHERE kind='checkpoint' AND owner=? AND namespace=? ORDER BY id DESC LIMIT 1",
        [thread, namespace],
        |row| row.get(0),
    ).optional()?.ok_or(Error::Identity)?;
    let Record::Checkpoint {
        key,
        metadata,
        mut payload,
        ..
    } = stored(db, &raw)?
    else {
        return Err(Error::Identity);
    };
    if key.thread_id != thread
        || key.checkpoint_ns != namespace
        || payload.value["v"] != 4
        || metadata["step"].as_u64().is_none()
    {
        return Err(Error::Identity);
    }
    let mut query = db.prepare(
        "SELECT source FROM zeek_history_records WHERE kind='write' AND owner=? AND namespace=? AND id=?",
    )?;
    let mut rows = query.query([thread, namespace, &key.checkpoint_id])?;
    let raw = rows.next()?.ok_or(Error::Blocked)?.get::<_, Vec<u8>>(0)?;
    if rows.next()?.is_some() {
        // Multiple pending tools, an old error or a recorded resume needs a different reducer.
        return Err(Error::Blocked);
    }
    let Record::Write {
        key: owner,
        task_id,
        index: -3,
        channel,
        payload: write,
        ..
    } = stored(db, &raw)?
    else {
        return Err(Error::Identity);
    };
    if key != owner || channel != "__interrupt__" {
        return Err(Error::Identity);
    }
    let interrupt = exactly_one(&write.value)?;
    if interrupt["$zeek.legacy"] != "Interrupt"
        || !matches!(
            interrupt["data"]["value"]["kind"].as_str(),
            Some("question" | "approval")
        )
    {
        return Err(Error::Blocked);
    }
    Ok(Interrupt {
        key,
        channels: payload.value["channel_values"].take(),
        task: task_id,
        interrupt: interrupt["data"].clone(),
    })
}

fn waiting_call(child: &Interrupt) -> Result<&Value> {
    // The main checkpoint and its child retain the same interrupt. Link both
    // to the actual suspended call and resolve it once, not once per namespace.
    let send = exactly_one(&child.channels["__pregel_tasks"])?;
    let tool = exactly_one(&send["data"][1])?;
    if send["$zeek.legacy"] != "Send" || send["data"][0] != "tools" || !tool["args"].is_object() {
        return Err(Error::Blocked);
    }
    // Call IDs may legitimately repeat across model attempts. Only the last
    // assistant message can own this pending single-tool batch. A trailing tool
    // result means that batch already settled and is not a valid resumption.
    let latest = list(&child.channels["messages"])?
        .last()
        .ok_or(Error::Identity)?;
    if latest["$zeek.legacy"] != "AIMessage"
        || !list(&latest["data"]["invalid_tool_calls"])?.is_empty()
    {
        return Err(Error::Identity);
    }
    let proposed = exactly_one(&latest["data"]["tool_calls"])?;
    if proposed["id"] != tool["id"]
        || proposed["name"] != tool["name"]
        || proposed["args"] != tool["args"]
        || proposed["type"] != "tool_call"
        || tool["type"] != "tool_call"
    {
        return Err(Error::Identity);
    }
    Ok(tool)
}

fn answer(db: &Connection, request: &Boundary) -> Result<AnswerStep> {
    let run = request.run_id.as_str();
    let (source, snapshot, held) = read_run(db, &request.session_id, run)?;
    if source != *request {
        return Err(Error::Identity);
    }
    if held
        || source.graph_version != "zeek-agent-v2"
        || snapshot["status"] != "waiting_input"
        || snapshot["checkpoint_sync"] != "confirmed"
        || !snapshot["workflow_version_id"].is_null()
        || snapshot["awaiting_children"] == true
        || !list(&snapshot["pending_approval_ids"])?.is_empty()
    {
        return Err(Error::Blocked);
    }
    let completed = ledger(db, &source, None)?;
    let root = waiting_node(db, &source.checkpoint.thread_id, "")?;
    let values = &root.channels;
    if root.key != source.checkpoint
        || values["run_id"] != run
        || values["generation"] != source.generation
        || values["config_digest"] != source.config_digest
        || values.get("branch:to:agent").is_none()
    {
        return Err(Error::Identity);
    }
    let invocation_id = id(values, "invocation_id")?;
    let invocation = fact(db, "invocation", run, invocation_id)?;
    let child = waiting_node(
        db,
        &source.checkpoint.thread_id,
        &format!("agent:{}", root.task),
    )?;
    if invocation["kind"] != "main_agent"
        || invocation["generation"] != source.generation
        || invocation["status"] != "waiting_input"
        || child.channels["zeek_invocation_id"] != invocation_id
        || child.interrupt != root.interrupt
    {
        return Err(Error::Identity);
    }
    let dispatch = fact(db, "continuation", run, run)?;
    let stored = &dispatch["payload"];
    if dispatch["status"] != "queued" {
        return Err(Error::Blocked);
    }
    if stored["generation"] != source.generation
        || stored["invocation_id"] != invocation_id
        || stored["checkpoint_ref"] != snapshot["checkpoint_ref"]
        || stored.get("internal_task_wakeup").is_some()
        || stored.get("terminal_recovery_boundary").is_some()
        || stored.get("workflow_step").is_some()
        || stored.get("approval_job_id").is_some()
    {
        return Err(Error::Identity);
    }

    let interrupt_id = id(&root.interrupt, "id")?;
    let question_id = id(&root.interrupt["value"], "question_id")?;
    let question = fact(db, "question", run, question_id)?;
    let input_id = exactly_one(&snapshot["pending_input_ids"])?
        .as_str()
        .ok_or(Error::Blocked)?;
    let input = fact(db, "input", run, input_id)?;
    if question["generation"] != source.generation
        || question["status"] != "answer_received"
        || question["input_id"] != input_id
        || input["expected_generation"] != source.generation
        || input["kind"] != "answer"
        || input["status"] != "pending"
        || input["question_id"] != question_id
        || !input["applied_generation"].is_null()
    {
        return Err(Error::Identity);
    }
    let submitted = &input["input"];
    let text = exactly_one(&submitted["content_blocks"])?;
    let answer = id(text, "text")?;
    let signals = stored["resume_values"].as_object().ok_or(Error::Identity)?;
    if text["type"] != "text"
        || answer.chars().count() > 16384
        || !["attachments", "mentioned_agents", "selected_skill_ids"]
            .iter()
            .all(|field| {
                submitted
                    .get(field)
                    .is_none_or(|v| v.as_array().is_some_and(Vec::is_empty))
            })
        || signals.len() != 1
        || signals.get(interrupt_id).and_then(Value::as_str) != Some(answer)
    {
        return Err(Error::Identity);
    }

    let tool = waiting_call(&child)?;
    if child.interrupt["value"]["kind"] != "question"
        || tool["name"] != "ask_user"
        || tool["args"]["prompt"] != question["prompt"]
    {
        return Err(Error::Blocked);
    }
    Ok(AnswerStep {
        source,
        invocation_id: invocation_id.into(),
        dispatch_id: id(stored, "dispatch_id")?.into(),
        result: ToolResult {
            interrupt_id: interrupt_id.into(),
            question_id: question_id.into(),
            tool_call_id: id(tool, "id")?.into(),
            input_id: input_id.into(),
            answer: answer.into(),
        },
        completed,
    })
}

impl History {
    /// Return the last confirmed source reference only within its owning session.
    pub fn boundary(&self, session: &str, run: &str) -> Result<Boundary> {
        let tx = self.db.unchecked_transaction()?;
        if data_version(&tx)? != self.verified_version {
            return Err(Error::Integrity);
        }
        read_run(&tx, session, run).map(|(boundary, _, _)| boundary)
    }

    /// Consume an admitted answer in a single write transaction, recording the
    /// deterministic tool result. No program, model or plugin is invoked.
    pub fn apply_answer(&mut self, request: &Boundary) -> Result<AnswerStep> {
        let tx = self
            .db
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        // Only this connection may mutate local transitions. A foreign commit
        // requires a verified reopen. Never scan the whole archive under this lock.
        if data_version(&tx)? != self.verified_version {
            return Err(Error::Integrity);
        }
        if saved(&tx, request)?.is_some() {
            return Err(Error::AlreadyApplied);
        }
        let step = answer(&tx, request)?;
        let raw = serde_json::to_vec(&step).map_err(|_| Error::Format)?;
        tx.execute(
            "INSERT INTO applied(run_id,dispatch_id,checkpoint_id,result) VALUES(?,?,?,?)",
            params![
                request.run_id,
                step.dispatch_id,
                request.checkpoint.checkpoint_id,
                raw
            ],
        )?;
        tx.commit()?;
        Ok(step)
    }

    /// Read an already settled answer after a restart, without applying it again.
    pub fn applied_answer(&self, request: &Boundary) -> Result<Option<AnswerStep>> {
        let tx = self.db.unchecked_transaction()?;
        if data_version(&tx)? != self.verified_version {
            return Err(Error::Integrity);
        }
        saved(&tx, request)
    }
}

fn saved(db: &Connection, request: &Boundary) -> Result<Option<AnswerStep>> {
    let row: Option<(String, Vec<u8>)> = db
        .query_row(
            "SELECT dispatch_id,result FROM applied WHERE run_id=? AND checkpoint_id=?",
            [&request.run_id, &request.checkpoint.checkpoint_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()?;
    let Some((dispatch, raw)) = row else {
        return Ok(None);
    };
    let step: AnswerStep = serde_json::from_slice(&raw).map_err(|_| Error::Integrity)?;
    if step.source != *request || step.dispatch_id != dispatch || step != answer(db, request)? {
        return Err(Error::Integrity);
    }
    Ok(Some(step))
}
