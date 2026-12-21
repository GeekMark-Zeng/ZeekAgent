//! One authorization-bound model view per execution. History is never
//! reconstructed from a global text search or from another caller's transcript.
use super::*;
use rusqlite::OptionalExtension;
use zeekagent_context::{Owner as ContextOwner, Source, State, View};
use zeekagent_models::{Message, ToolCall, client::Continuation};
use zeroize::Zeroizing;

pub(super) fn profile_key(db: &Connection) -> Result<Zeroizing<[u8; 32]>> {
    let key = db.query_row(
        "SELECT signing_key FROM native_profile WHERE id=1",
        [],
        |r| r.get::<_, [u8; 32]>(0),
    )?;
    Ok(Zeroizing::new(key))
}

pub struct WorkingView {
    pub view: View,
    pub continuations: Vec<Continuation>,
    pub pending: Vec<ToolCall>,
    pub input: Vec<String>,
    pub latest_user: Option<Value>,
}

fn resume(
    db: &Connection,
    lease: &Lease,
    binding: &Binding,
    attempt: &str,
    calls: &[ToolCall],
) -> Result<Option<Continuation>> {
    let record=db.prepare_cached(
        "SELECT c.operation_id,c.generation,c.sealed FROM zeek_provider_continuations c
         JOIN zeek_operations o ON o.id=c.operation_id AND o.run_id=c.run_id
         JOIN zeek_attempts a ON a.id=c.attempt_id AND a.invocation_id=json_extract(o.snapshot_json,'$.invocation_id')
         WHERE c.attempt_id=? AND c.run_id=? AND c.generation=o.generation AND o.status='succeeded'
           AND a.run_id=c.run_id AND a.status='succeeded'"
    )?.query_row([attempt,&lease.run_id],|r|Ok((r.get::<_,String>(0)?,r.get::<_,u64>(1)?,r.get::<_,Vec<u8>>(2)?)))
        .optional()?;
    let Some((id, generation, ciphertext)) = record else {
        return Ok(None);
    };
    let issued = Invocation {
        operation_id: id,
        generation,
        session_id: Some(lease.session_id.clone()),
        workspace_id: lease.workspace_id.clone(),
    };
    let key = profile_key(db)?;
    Ok(Some(
        Continuation::unseal_from_checkpoint(binding, &issued, calls, &key, &ciphertext)
            .map_err(|_| conflict())?,
    ))
}

fn editable(name: &str) -> bool {
    matches!(
        name,
        "read"
            | "list_directory"
            | "read_file"
            | "read_artifact"
            | "search_files"
            | "search_content"
            | "git_status"
            | "git_diff"
            | "git_log"
            | "run_validation"
            | "run_browser"
            | "get_process"
            | "search_tools"
    )
}

pub fn calls(blocks: &[Value]) -> Result<Vec<ToolCall>> {
    let mut calls = Vec::new();
    for block in blocks.iter().filter(|b| b["type"] == "tool_call") {
        let string = |key: &str| {
            block[key]
                .as_str()
                .filter(|v| !v.is_empty())
                .ok_or_else(conflict)
        };
        let args = zeekagent_domain::strict_json(string("text")?).map_err(|_| conflict())?;
        calls.push(ToolCall {
            call_id: string("tool_call_id")?.into(),
            name: string("tool_name")?.into(),
            arguments: args.as_object().ok_or_else(conflict)?.clone(),
        });
    }
    Ok(calls)
}

/// Selection is based on turn order, not append order. If a second turn is
/// queued while the first is running, its input must not reach the first model.
const HISTORY:&str="
    SELECT v.snapshot_json,m.turn_id=?3,m.role,m.invocation_id,m.attempt_id,m.id,v.version
    FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
    JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(l.frozen_version,m.version)
    JOIN zeek_turns t ON t.id=m.turn_id JOIN zeek_turns active ON active.id=?3 AND active.session_id=?1
    WHERE l.session_id=?1 AND l.context_epoch=?2 AND m.status='completed'
      AND ((l.inherited_from IS NOT NULL AND l.frozen_version IS NOT NULL)
           OR (m.owner_session_id=?1 AND (m.turn_id=?3 OR (t.ordinal<active.ordinal AND t.status='completed'))))
      AND (m.role='user' OR (m.turn_id=?3 AND m.invocation_id=?4)
        OR (m.turn_id<>?3 AND m.role='assistant'
          AND NOT EXISTS(SELECT 1 FROM zeek_invocations i WHERE i.id=m.invocation_id AND i.parent_id IS NOT NULL)))
    ORDER BY l.ordinal";

pub fn working_view(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    invocation: &str,
    state: State,
) -> Result<WorkingView> {
    execution::validate_lease(db, req, lease)?;
    let binding = run::run_binding(db, lease)?;
    let epoch = lease.configuration["context_epoch"]
        .as_u64()
        .ok_or_else(conflict)?;
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_invocations WHERE run_id=? AND id=? AND generation=? AND parent_id IS NULL
           AND status='running'"
    )?.exists(params![lease.run_id,invocation,lease.generation])?{return Err(conflict());}
    let access_revision = effects::digest(&json!([
        lease.run["config_digest"],
        lease.workspace_id,
        lease.working_copy_id,
        execution::effective_permission(db, req, lease)?,
        lease.run["execution_limit"]
    ]))?;
    let owner = ContextOwner {
        session_id: lease.session_id.clone(),
        turn_id: lease.turn_id.clone(),
        run_id: lease.run_id.clone(),
        generation: lease.generation.try_into().map_err(|_| conflict())?,
        invocation_id: invocation.into(),
        context_epoch: epoch,
        access_revision,
    };
    let mut view = View::new(owner, state).map_err(|_| conflict())?;
    let mut q = db.prepare_cached(HISTORY)?;
    let mut rows = q.query(params![lease.session_id, epoch, lease.turn_id, invocation])?;
    let mut pending: Vec<ToolCall> = Vec::new();
    let mut batch = Vec::new();
    let mut removable = false;
    let mut input = Vec::new();
    let mut latest_user = None;
    let mut continuations = Vec::new();
    while let Some(row) = rows.next()? {
        let raw: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        let active: bool = row.get(1)?;
        let role: String = row.get(2)?;
        let id: String = row.get(5)?;
        let version: u64 = row.get(6)?;
        if raw["id"] != id
            || raw["version"] != version
            || raw["role"] != role
            || raw["status"] != "completed"
        {
            return Err(conflict());
        }
        let blocks = raw["content_blocks"].as_array().ok_or_else(conflict)?;
        let text = blocks
            .iter()
            .filter(|b| b["type"] == "text")
            .filter_map(|b| b["text"].as_str())
            .collect::<Vec<_>>()
            .join("\n");
        let original = |message| Source {
            session_id: lease.session_id.clone(),
            context_epoch: epoch,
            message_id: id.clone(),
            version,
            digest: raw["content_digest"].as_str().unwrap_or_default().into(),
            message,
        };
        match role.as_str() {
            "user" => {
                if active {
                    input.push(text.clone());
                    latest_user = Some(raw.clone());
                }
                let mut content = vec![];
                for block in blocks {
                    match block["type"].as_str() {
                        Some("text") => content.push(zeekagent_models::Content::Text(
                            block["text"].as_str().ok_or_else(conflict)?.to_string(),
                        )),
                        Some("artifact" | "image") => {
                            let ref_id = block["artifact_id"].as_str().ok_or_else(conflict)?;
                            let meta = crate::artifacts::get(db, ref_id)?;
                            if meta["origin"]["session_id"]
                                .as_str()
                                .is_some_and(|v| v != lease.session_id)
                                || meta["status"] != "ready"
                            {
                                return Err(conflict());
                            }
                            content.push(zeekagent_models::Content::Text(
                                json!({"kind":"attachment","id":ref_id,
                                "name":meta["filename"],"media_type":meta["media_type"]})
                                .to_string(),
                            ));
                        }
                        _ => return Err(conflict()),
                    }
                }
                if !content.is_empty() {
                    view.add(vec![original(Message::User(content))], false)
                        .map_err(|_| conflict())?;
                }
            }
            "assistant" => {
                if !pending.is_empty() {
                    return Err(conflict());
                }
                if !active && text.trim().is_empty() {
                    continue;
                }
                let tool_calls = if active { calls(blocks)? } else { Vec::new() };
                if !tool_calls.is_empty() {
                    let attempt: String = row.get(4)?;
                    if let Some(saved) = resume(db, lease, &binding, &attempt, &tool_calls)? {
                        continuations.push(saved);
                    }
                    removable = tool_calls.iter().all(|call| {
                        editable(&call.name)
                            || call.name == "run"
                                && call
                                    .arguments
                                    .get("target")
                                    .is_none_or(|v| v == "validation")
                    });
                    pending = tool_calls.clone();
                }
                let assistant = original(Message::Assistant {
                    text,
                    calls: tool_calls,
                });
                if pending.is_empty() {
                    view.add(vec![assistant], !active).map_err(|_| conflict())?;
                } else {
                    batch.push(assistant);
                }
            }
            "tool" if active => {
                let [item] = blocks.as_slice() else {
                    return Err(conflict());
                };
                let expected = pending.first().ok_or_else(conflict)?;
                if item["type"] != "tool_result"
                    || item["tool_call_id"] != expected.call_id
                    || item["tool_name"] != expected.name
                {
                    return Err(conflict());
                }
                let tool = pending.remove(0);
                batch.push(original(Message::Tool {
                    call_id: tool.call_id,
                    content: vec![item["text"].as_str().ok_or_else(conflict)?.into()],
                    failed: item["data"]["failed"] == true,
                }));
                if pending.is_empty() {
                    view.add(std::mem::take(&mut batch), removable)
                        .map_err(|_| conflict())?;
                }
            }
            _ => return Err(conflict()),
        }
    }
    if latest_user.is_none() {
        return Err(conflict());
    }
    Ok(WorkingView {
        view,
        continuations,
        pending,
        input,
        latest_user,
    })
}
