//! A batch publishes one immutable message version and ordered delta events.
//! Replayed keys do not append text and conflicting keys abort the transaction.
use std::collections::{BTreeMap, BTreeSet};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{Lease, Status, conflict, field, journal::attempt, runs::Run};
use crate::{
    Call, Error, Result,
    conversations::{NewMessage, append_message, digest, messages::save_version},
    emit,
};

#[derive(Clone)]
pub struct Delta {
    pub attempt_id: String,
    pub event_key: String,
    pub block_id: String,
    pub kind: String,
    pub text: String,
}

struct Stream {
    message: Value,
    next: BTreeMap<String, u64>,
}

fn changed() -> Error {
    conflict("The message stream no longer matches this attempt.")
}

fn load(db: &Connection, run: &Run, attempt: &Value) -> Result<Option<Stream>> {
    let raw:Option<(String,String)>=db.query_row(
        "SELECT v.snapshot_json,s.blocks_json FROM zeek_message_streams s
         JOIN zeek_messages m ON m.id=s.message_id AND m.attempt_id=s.attempt_id
         JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=m.version
         JOIN zeek_session_messages own ON own.message_id=m.id AND own.session_id=m.owner_session_id
         WHERE s.attempt_id=? AND m.owner_session_id=? AND m.turn_id=? AND m.invocation_id=?
          AND m.status=json_extract(v.snapshot_json,'$.status') AND m.id=json_extract(v.snapshot_json,'$.id')
          AND m.content_digest=json_extract(v.snapshot_json,'$.content_digest')",
        params![field(attempt,"id")?,run.session,run.turn,field(attempt,"invocation_id")?],
        |row|Ok((row.get(0)?,row.get(1)?))
    ).optional()?;
    let Some((raw, positions)) = raw else {
        return Ok(None);
    };
    let message: Value = serde_json::from_str(&raw)?;
    if message["session_id"] != run.session
        || message["turn_id"] != run.turn
        || message["invocation_id"] != attempt["invocation_id"]
        || message["attempt_id"] != attempt["id"]
        || message["content_digest"] != digest(&message["content_blocks"])?
    {
        return Err(changed());
    }
    Ok(Some(Stream {
        message,
        next: serde_json::from_str(&positions)?,
    }))
}

fn create(
    db: &Connection,
    req: &Call,
    run: &Run,
    attempt: &Value,
    role: &str,
    status: &str,
    blocks: Vec<Value>,
) -> Result<Value> {
    let id = field(attempt, "id")?;
    let owner = field(attempt, "invocation_id")?;
    let agent: Option<String> = db.query_row(
        "SELECT json_extract(snapshot_json,'$.agent_ref') FROM zeek_invocations
         WHERE id=? AND run_id=? AND generation=?",
        params![owner, run.id, run.generation],
        |row| row.get(0),
    )?;
    let saved = append_message(
        db,
        req,
        NewMessage {
            session_id: &run.session,
            turn_id: Some(&run.turn),
            invocation_id: Some(owner),
            attempt_id: Some(id),
            role,
            agent_name: agent.as_deref(),
            status,
            blocks,
            source_ids: vec![],
        },
    )?;
    db.execute(
        "INSERT INTO zeek_message_streams(attempt_id,message_id,blocks_json) VALUES(?,?,'{}')",
        [id, field(&saved, "id")?],
    )?;
    Ok(saved)
}

fn update(db: &Connection, req: &Call, message: &mut Value, status: &str) -> Result<()> {
    let old = message["version"].as_i64().ok_or_else(changed)?;
    let new = old.checked_add(1).ok_or_else(changed)?;
    message["version"] = json!(new);
    message["updated_at"] = json!(req.now);
    message["status"] = json!(status);
    message["content_digest"] = json!(digest(&message["content_blocks"])?);
    if db.execute(
        "UPDATE zeek_messages SET version=?,updated_at=?,status=?,content_json=?,content_digest=?
         WHERE id=? AND version=? AND status='streaming'",
        params![
            new,
            req.now,
            status,
            message["content_blocks"].to_string(),
            field(message, "content_digest")?,
            field(message, "id")?,
            old
        ],
    )? != 1
    {
        return Err(changed());
    }
    save_version(db, message)?;
    Ok(())
}

fn post(
    db: &Connection,
    req: &Call,
    run: &Run,
    attempt: &Value,
    kind: &str,
    payload: Value,
) -> Result<()> {
    let mut scope = run.scope();
    scope["invocation_id"] = attempt["invocation_id"].clone();
    scope["attempt_id"] = attempt["id"].clone();
    emit(db, req, kind, payload, scope)?;
    Ok(())
}

fn finished(
    db: &Connection,
    req: &Call,
    run: &Run,
    attempt: &Value,
    message: &Value,
) -> Result<()> {
    let kind = if message["status"] == "completed" {
        "message.completed"
    } else {
        "message.failed"
    };
    post(
        db,
        req,
        run,
        attempt,
        kind,
        json!({
            "message_id":message["id"],"content_digest":message["content_digest"],
            "message_url":format!("/api/v1/messages/{}",field(message,"id")?)
        }),
    )
}

pub fn append_delta(db: &Connection, req: &Call, lease: &Lease, delta: &Delta) -> Result<Value> {
    append_deltas(db, req, lease, std::slice::from_ref(delta))
}

pub fn append_deltas(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    fragments: &[Delta],
) -> Result<Value> {
    let Some(first) = fragments.first() else {
        return Err(Error::invalid("A stream batch cannot be empty."));
    };
    let id = &first.attempt_id;
    let run = Run::leased(db, req, lease)?;
    let attempt = attempt(db, &run, id)?;
    if attempt["kind"] != "model"
        || run.config["historical_boundary"].is_object()
            && db
                .prepare_cached("SELECT 1 FROM zeek_history_stream_chunks WHERE attempt_id=?")?
                .exists([id])?
    {
        return Err(changed());
    }
    let mut stream = load(db, &run, &attempt)?.unwrap_or_else(|| Stream {
        message: json!({"content_blocks":[],"status":"streaming"}),
        next: BTreeMap::new(),
    });
    let mut events = Vec::new();
    for part in fragments {
        if part.attempt_id != *id
            || part.event_key.is_empty()
            || part.block_id.is_empty()
            || !matches!(part.kind.as_str(), "text" | "reasoning")
            || part.text.is_empty()
        {
            return Err(Error::invalid("Invalid message delta."));
        }
        let hash = digest(&json!([part.block_id, part.kind, part.text]))?;
        if db.execute(
            "INSERT INTO zeek_stream_fragments(attempt_id,event_key,digest) VALUES(?,?,?)
             ON CONFLICT DO NOTHING",
            params![id, part.event_key, hash],
        )? == 0
        {
            if !db.prepare_cached(
                "SELECT 1 FROM zeek_stream_fragments WHERE attempt_id=? AND event_key=? AND digest=?"
            )?.exists(params![id,part.event_key,hash])? {return Err(changed());}
            continue;
        }
        if stream.message["status"] != "streaming"
            || run.status != Status::Running
            || attempt["status"] != "running"
        {
            return Err(changed());
        }
        let blocks = stream.message["content_blocks"]
            .as_array_mut()
            .ok_or_else(changed)?;
        let next = stream.next.entry(part.block_id.clone()).or_default();
        if let Some(block) = blocks.iter_mut().find(|v| v["block_id"] == part.block_id) {
            if block["type"] != part.kind || *next == 0 {
                return Err(changed());
            }
            let Value::String(text) = &mut block["text"] else {
                return Err(changed());
            };
            text.push_str(&part.text);
        } else {
            if *next != 0 {
                return Err(changed());
            }
            blocks.push(
                json!({"type":part.kind,"block_id":part.block_id,"text":part.text,
                "artifact_id":null,"tool_call_id":null,"tool_name":null,"data":null}),
            );
        }
        events.push((part, *next));
        *next = next.checked_add(1).ok_or_else(changed)?;
    }
    if events.is_empty() {
        if stream.message["id"].is_null() {
            return Err(changed());
        }
        return Ok(stream.message);
    }
    if stream.message["id"].is_null() {
        let blocks = std::mem::take(
            stream.message["content_blocks"]
                .as_array_mut()
                .ok_or_else(changed)?,
        );
        stream.message = create(db, req, &run, &attempt, "assistant", "streaming", blocks)?;
    } else {
        update(db, req, &mut stream.message, "streaming")?;
    }
    db.execute(
        "UPDATE zeek_message_streams SET blocks_json=? WHERE attempt_id=?",
        params![serde_json::to_string(&stream.next)?, id],
    )?;
    for (part, index) in events {
        post(
            db,
            req,
            &run,
            &attempt,
            if part.kind == "text" {
                "message.delta"
            } else {
                "reasoning.delta"
            },
            json!({"message_id":stream.message["id"],"block_id":part.block_id,"delta_index":index,"text":part.text}),
        )?;
    }
    Ok(stream.message)
}

pub fn finish_message(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    id: &str,
    status: &str,
) -> Result<Value> {
    let run = Run::leased(db, req, lease)?;
    let attempt = attempt(db, &run, id)?;
    let mut stream = load(db, &run, &attempt)?.ok_or_else(changed)?;
    if stream.message["status"] == status && matches!(status, "completed" | "failed" | "superseded")
    {
        return Ok(stream.message);
    }
    if stream.message["status"] != "streaming"
        || !matches!(status, "completed" | "failed" | "superseded")
        || status == "completed"
            && (run.status != Status::Running
                || matches!(attempt["status"].as_str(), Some("failed" | "cancelled")))
    {
        return Err(changed());
    }
    update(db, req, &mut stream.message, status)?;
    finished(db, req, &run, &attempt, &stream.message)?;
    Ok(stream.message)
}

pub fn publish_message(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    id: &str,
    role: &str,
    mut blocks: Vec<Value>,
) -> Result<Value> {
    let run = Run::leased(db, req, lease)?;
    let attempt = attempt(db, &run, id)?;
    if !matches!(
        (role, attempt["kind"].as_str()),
        ("assistant", Some("model")) | ("tool", Some("tool"))
    ) || blocks.is_empty()
        || run.status != Status::Running
    {
        return Err(changed());
    }
    let mut seen = BTreeSet::new();
    for (index, block) in blocks.iter_mut().enumerate() {
        let kind = field(block, "type")?;
        match kind {
            "text" | "reasoning" if block["text"].is_string() => {}
            "tool_call" | "tool_result"
                if block["tool_call_id"].is_string() && block["tool_name"].is_string() => {}
            "image" | "artifact" if block["artifact_id"].is_string() => {
                let artifact = crate::artifacts::get(db, field(block, "artifact_id")?)?;
                if artifact["status"] != "ready" || artifact["origin"]["session_id"] != run.session
                {
                    return Err(Error::missing());
                }
            }
            _ => return Err(Error::invalid("Invalid output block.")),
        }
        if block.get("block_id").is_none() {
            block["block_id"] = json!(format!("{id}_{index}"));
        }
        if !seen.insert(field(block, "block_id")?.to_owned()) {
            return Err(changed());
        }
        for optional in ["text", "artifact_id", "tool_call_id", "tool_name", "data"] {
            if block.get(optional).is_none() {
                block[optional] = Value::Null;
            }
        }
    }
    if let Some(stream) = load(db, &run, &attempt)? {
        if stream.message["role"] != role
            || stream.message["content_blocks"] != Value::Array(blocks)
        {
            return Err(changed());
        }
        return finish_message(db, req, lease, id, "completed");
    }
    if attempt["status"] == "cancelled" || role == "assistant" && attempt["status"] == "failed" {
        return Err(changed());
    }
    let saved = create(db, req, &run, &attempt, role, "completed", blocks)?;
    tool_events(db, req, &run, &attempt, &saved)?;
    finished(db, req, &run, &attempt, &saved)?;
    Ok(saved)
}

fn tool_events(
    db: &Connection,
    req: &Call,
    run: &Run,
    attempt: &Value,
    message: &Value,
) -> Result<()> {
    for block in message["content_blocks"].as_array().ok_or_else(changed)? {
        if block["type"] == "tool_call" {
            post(
                db,
                req,
                run,
                attempt,
                "tool_call.delta",
                json!({
                    "message_id":message["id"],"block_id":block["block_id"],"delta_index":0,
                    "tool_call_id":block["tool_call_id"],"tool_name":block["tool_name"],
                    "operation_id":null,"arguments_delta":block["text"],"arguments_reset":false,"source":"final"
                }),
            )?;
        }
    }
    Ok(())
}

fn complete_text(
    blocks: &mut Vec<Value>,
    id: &str,
    kind: &str,
    full: &str,
    sealed: bool,
) -> Result<()> {
    let mut remainder = full;
    let mut last = None;
    for (index, block) in blocks.iter().enumerate() {
        if block["type"] == kind {
            let prior = block["text"].as_str().ok_or_else(changed)?;
            remainder = remainder.strip_prefix(prior).ok_or_else(changed)?;
            last = Some(index);
        }
    }
    if !remainder.is_empty() {
        if sealed {
            return Err(changed());
        }
        if let Some(index) = last {
            let Value::String(text) = &mut blocks[index]["text"] else {
                return Err(changed());
            };
            text.push_str(remainder);
        } else {
            blocks.push(json!({
                "type":kind,"text":remainder,"block_id":format!("{id}_{kind}"),
                "artifact_id":null,"tool_call_id":null,"tool_name":null,"data":null
            }));
        }
    }
    Ok(())
}

/// Compare every published prefix against the provider's completed output.
/// Only the optional public reasoning summary crosses this boundary. Tool
/// proposals are recorded once as data; no execution permits are created.
pub fn complete_assistant(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    id: &str,
    text: &str,
    summary: &str,
    proposals: &[zeekagent_model_api::ToolCall],
) -> Result<Value> {
    let run = Run::leased(db, req, lease)?;
    let attempt = attempt(db, &run, id)?;
    if run.status != Status::Running
        || attempt["kind"] != "model"
        || !matches!(attempt["status"].as_str(), Some("running" | "succeeded"))
    {
        return Err(changed());
    }
    let mut stream = load(db, &run, &attempt)?;
    let sealed = stream
        .as_ref()
        .is_some_and(|s| s.message["status"] == "completed");
    let mut blocks = Vec::new();
    if let Some(existing) = &stream {
        if existing.message["role"] != "assistant"
            || !sealed && existing.message["status"] != "streaming"
        {
            return Err(changed());
        }
        for block in existing.message["content_blocks"]
            .as_array()
            .ok_or_else(changed)?
        {
            match block["type"].as_str() {
                Some("reasoning" | "text") => blocks.push(block.clone()),
                Some("tool_call") if sealed => {}
                _ => return Err(changed()),
            }
        }
    }
    complete_text(&mut blocks, id, "reasoning", summary, sealed)?;
    complete_text(&mut blocks, id, "text", text, sealed)?;
    let mut calls = BTreeSet::new();
    for (index, call) in proposals.iter().enumerate() {
        if call.call_id.is_empty() || call.name.trim().is_empty() || !calls.insert(&call.call_id) {
            return Err(Error::invalid(
                "The completed tool call has no unique identity.",
            ));
        }
        blocks.push(json!({
            "type":"tool_call","block_id":format!("{id}_tool_{index}"),
            "text":serde_json::to_string(&call.arguments)?,"artifact_id":null,
            "tool_call_id":call.call_id,"tool_name":call.name,"data":null
        }));
    }
    let ids = blocks
        .iter()
        .map(|b| b["block_id"].as_str())
        .collect::<BTreeSet<_>>();
    if blocks.is_empty() || ids.len() != blocks.len() || ids.contains(&None) {
        return Err(changed());
    }
    let Some(existing) = &mut stream else {
        return publish_message(db, req, lease, id, "assistant", blocks);
    };
    if sealed {
        if existing.message["content_blocks"] != Value::Array(blocks) {
            return Err(changed());
        }
        return Ok(existing.message.take());
    }
    existing.message["content_blocks"] = Value::Array(blocks);
    update(db, req, &mut existing.message, "completed")?;
    tool_events(db, req, &run, &attempt, &existing.message)?;
    finished(db, req, &run, &attempt, &existing.message)?;
    Ok(existing.message.take())
}

pub(super) fn orphan(db: &Connection, req: &Call, run: &Run, attempt: &Value) -> Result<()> {
    if let Some(mut stream) = load(db, run, attempt)?
        && stream.message["status"] == "streaming"
    {
        update(db, req, &mut stream.message, "failed")?;
        finished(db, req, run, attempt, &stream.message)?;
    }
    Ok(())
}
