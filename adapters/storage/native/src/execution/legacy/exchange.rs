use super::{Run, digest, field, invalid};
use crate::{
    Call, Result,
    execution::{self, Lease},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::VecDeque;
use zeekagent_models::ToolCall;

fn calls(blocks: &[Value]) -> Result<Vec<ToolCall>> {
    let mut output = vec![];
    for part in blocks.iter().filter(|v| v["type"] == "tool_call") {
        if !part["text"].is_null() {
            return Err(invalid());
        }
        output.push(ToolCall {
            call_id: field(part, "tool_call_id")?.to_owned(),
            name: field(part, "tool_name")?.to_owned(),
            arguments: part["data"].as_object().ok_or_else(invalid)?.clone(),
        });
    }
    Ok(output)
}

pub(super) fn inspect(
    db: &Connection,
    run: &Run,
    actor: &str,
    proposal: Option<&Value>,
) -> Result<(Value, Option<ToolCall>)> {
    let mut query = db.prepare_cached(
        "SELECT m.id,v.snapshot_json,a.kind,a.status FROM zeek_messages m
          JOIN zeek_session_messages l ON l.message_id=m.id AND l.session_id=m.owner_session_id
          JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=m.version
          LEFT JOIN zeek_attempts a ON a.id=m.attempt_id AND a.invocation_id=m.invocation_id
           WHERE m.owner_session_id=? AND m.turn_id=? AND m.invocation_id=? AND m.status='completed'
            AND l.frozen_version IS NULL AND l.inherited_from IS NULL AND l.context_visible
           ORDER BY l.ordinal",
    )?;
    let mut rows = query.query(params![run.session, run.turn, actor])?;
    let mut authorized = json!({});
    let mut pending = VecDeque::new();
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let item: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        if item["id"] != id
            || item["session_id"] != run.session
            || item["turn_id"] != run.turn
            || item["invocation_id"] != actor
            || digest(&item["content_blocks"])? != item["content_digest"]
        {
            return Err(invalid());
        }
        let blocks = item["content_blocks"].as_array().ok_or_else(invalid)?;
        match field(&item, "role")? {
            "assistant" => {
                if !pending.is_empty()
                    || row.get::<_, String>(2)? != "model"
                    || row.get::<_, String>(3)? != "succeeded"
                {
                    return Err(invalid());
                }
                let group = calls(blocks)?;
                if !group.is_empty() {
                    authorized[&id] = item["content_digest"].clone();
                    pending.extend(group);
                }
            }
            "tool" => {
                let Some(call) = pending.pop_front() else {
                    return Err(invalid());
                };
                let [receipt] = blocks.as_slice() else {
                    return Err(invalid());
                };
                if receipt["type"] != "tool_result"
                    || receipt["tool_call_id"] != call.call_id
                    || receipt["tool_name"] != call.name
                    || !receipt["text"].is_string()
                {
                    return Err(invalid());
                }
            }
            _ => return Err(invalid()),
        }
    }
    let waiting = match (proposal, pending.pop_front()) {
        (Some(expected), Some(call))
            if pending.is_empty()
                && expected["name"] == call.name
                && expected["id"] == call.call_id
                && expected["args"].as_object() == Some(&call.arguments) =>
        {
            Some(call)
        }
        (None, None) => None,
        _ => return Err(invalid()),
    };
    Ok((authorized, waiting))
}

/// Legacy messages encoded arguments in data. Native messages require
/// strict JSON text. Only the exact old assistant message is eligible.
pub(crate) fn restored_calls(
    db: &Connection,
    lease: &Lease,
    id: &str,
    raw: &Value,
    blocks: &[Value],
) -> Result<Option<Vec<ToolCall>>> {
    let binding = &lease.configuration["historical_boundary"];
    if binding.is_null()
        || raw["invocation_id"] != binding["actor"]
        || !blocks.iter().any(|v| v["type"] == "tool_call")
    {
        return Ok(None);
    }
    let stored:Option<String>=db.prepare_cached(
       "SELECT source_messages FROM zeek_history_handoffs h JOIN zeek_runs r ON r.id=h.run_id
         WHERE h.run_id=? AND h.invocation_id=? AND r.session_id=? AND r.turn_id=? AND h.config_digest=?"
    )?.query_row(params![lease.run_id,binding["actor"].as_str(),lease.session_id,lease.turn_id,
        lease.run["config_digest"].as_str()],|r|r.get(0)).optional()?;
    let set: Value = serde_json::from_str(&stored.ok_or_else(invalid)?)?;
    if digest(&set)? != binding["messages_digest"] {
        return Err(invalid());
    }
    let Some(hash) = set.get(id) else {
        return Ok(None);
    };
    if raw["content_digest"] != *hash {
        return Err(invalid());
    }
    calls(blocks).map(Some)
}

/// An approve decision only permits the proposal to re-enter current tool
/// policy. No old effect permit crosses the migration. A rejection remains
/// authoritative even when the new engine would allow the tool automatically.
pub fn denied_by_history(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    key: &str,
    call: &ToolCall,
) -> Result<bool> {
    execution::validate_lease(db, req, lease)?;
    let source = &lease.configuration["historical_boundary"];
    if source["approval_key"] != key || source["generation"] != lease.generation {
        return Ok(false);
    }
    let (state,request,raw,op):(String,String,String,String)=db.prepare_cached(
        "SELECT a.status,a.decision_json,a.snapshot_json,o.snapshot_json FROM zeek_history_handoffs h
           JOIN zeek_approvals a ON a.id=h.approval_id AND a.run_id=h.run_id
           JOIN zeek_operations o ON o.id=a.operation_id AND o.run_id=h.run_id AND o.generation=?
           WHERE h.run_id=? AND h.action_key=? AND o.status='not_started' AND a.request_version=o.version
             AND a.job_id IS NULL AND o.job_id IS NULL AND h.config_digest=?"
    )?.query_row(params![lease.generation,lease.run_id,key,lease.run["config_digest"].as_str()],
       |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional()?.ok_or_else(invalid)?;
    let decision: Value = serde_json::from_str(&request)?;
    let approval: Value = serde_json::from_str(&raw)?;
    let operation: Value = serde_json::from_str(&op)?;
    if source["approval_id"] != approval["id"]
        || source["action_digest"] != approval["action_digest"]
        || source["call_id"] != call.call_id
        || source["call_digest"] != digest(&json!([call.name, call.arguments]))?
        || decision["action_digest"] != source["action_digest"]
        || decision["grant_scope"].as_str().unwrap_or("none") != "none"
        || ["target", "normalized_action", "action_digest"]
            .iter()
            .any(|k| approval[*k] != operation[*k])
    {
        return Err(invalid());
    }
    match (state.as_str(), decision["decision"].as_str()) {
        ("approved", Some("approve")) => Ok(false),
        ("rejected", Some("reject")) => Ok(true),
        _ => Err(invalid()),
    }
}
