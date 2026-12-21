//! Remember only a verbatim request from the current user turn, under the
//! original actor and logical call identity. Never revive a deleted receipt.
use super::*;
use crate::{configuration, execution};
use zeekagent_kernel::Lease;
use zeekagent_security::PermissionLevel;

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    content: String,
    source_quote: String,
    category: zeekagent_memory::Category,
    scope: Option<String>,
    #[serde(default)]
    never_forget: bool,
}

pub fn remember(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    invocation: &str,
    key: &str,
    args: &Value,
) -> Result<Value> {
    checked(db, req)?;
    if db.is_autocommit() || key.trim().is_empty() || key.len() > 1024 {
        return Err(denied());
    }
    let request: Request =
        serde_json::from_value(args.clone()).map_err(|_| invalid("Invalid memory arguments."))?;
    if request.content.trim().is_empty()
        || request.content.chars().count() > 16384
        || request.source_quote.trim().is_empty()
        || request.source_quote.chars().count() > 4000
        || args.get("scope").is_some_and(Value::is_null)
    {
        return Err(invalid(
            "Provide the content and an exact quote from this turn.",
        ));
    }
    if execution::effective_permission(db, req, lease)? == PermissionLevel::WorkspaceReadonly
        || lease.configuration["permission_level"] == "workspace_readonly"
        || !configuration::allowed_tools(db, &lease.configuration)?.contains("remember_memory")
    {
        return Err(denied());
    }
    let actor = execution::get_invocation(db, invocation)?;
    if actor["run_id"] != lease.run_id
        || actor["generation"] != lease.generation
        || actor["status"] != "running"
        || actor["kind"] != "main_agent"
        || !actor["parent_id"].is_null()
    {
        return Err(denied());
    }
    let mut query = db.prepare_cached(
        "SELECT m.id,m.version,m.content_json FROM zeek_messages m
        JOIN zeek_session_messages s ON s.message_id=m.id AND s.session_id=m.owner_session_id
        WHERE m.owner_session_id=? AND m.turn_id=? AND m.role='user' AND m.status='completed'
        AND s.inherited_from IS NULL ORDER BY s.ordinal",
    )?;
    let mut rows = query.query(params![lease.session_id, lease.turn_id])?;
    let mut found = None;
    while let Some(row) = rows.next()? {
        let blocks: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        if blocks.as_array().is_some_and(|all| {
            all.iter().any(|b| {
                b["type"] == "text"
                    && b["text"]
                        .as_str()
                        .is_some_and(|s| s.contains(&request.source_quote))
            })
        }) {
            found = Some((row.get::<_, String>(0)?, row.get::<_, i64>(1)?));
            break;
        }
    }
    let (message, version) =
        found.ok_or_else(|| invalid("The quote must occur in a user message from this turn."))?;
    let level = match request.scope.as_deref() {
        Some("current") | None => None,
        Some(k @ ("workspace" | "user")) => Some(k),
        _ => return Err(invalid("Invalid memory namespace.")),
    };
    let scope = Scope::load(
        db,
        level,
        lease.workspace_id.as_deref(),
        Some(&lease.session_id),
        true,
    )?;
    let action = digest(&json!({"run_id":lease.run_id,"tool_call":key}))?;
    let request_digest = digest(
        &json!({"actor":invocation,"args":args,"session_id":lease.session_id,
        "turn_id":lease.turn_id,"scope":scope.kind,"scope_id":scope.id}),
    )?;
    let previous: Option<(String, String)> = db
        .query_row(
            "SELECT request_digest,memory_id FROM zeek_memory_receipts WHERE action_digest=?",
            [&action],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?;
    let id = if let Some((saved, id)) = previous {
        if saved != request_digest {
            return Err(conflict());
        }
        id
    } else {
        let source = digest(
            &json!({"tool_call":action,"message_id":message,"message_version":version,
            "quote":request.source_quote}),
        )?;
        let body = json!({"content":request.content,"category":request.category,"never_forget":request.never_forget});
        let item = facts::initial(
            req,
            &scope,
            &body,
            json!([lease.session_id, lease.run_id, message]),
            source,
        );
        facts::publish(db, req, &scope, &item, facts::Intent::Manual)?;
        let id = field(&item, "id")?;
        db.execute("INSERT INTO zeek_memory_receipts(action_digest,request_digest,memory_id) VALUES(?,?,?)",
            params![action,request_digest,id])?;
        id.into()
    };
    let current = match facts::current(db, &id, false, false) {
        Ok((owner, value)) if owner == scope => value,
        Err(error) if error.status == 404 => Value::Null,
        Err(error) => return Err(error),
        _ => return Err(conflict()),
    };
    Ok(
        json!({"memory_id":id,"saved_version":1,"current_status":current["status"].as_str()
        .unwrap_or("deleted_or_suppressed"),"current_memory":current}),
    )
}
