//! Messages become delivered only when the child checkpoint commits the
//! corresponding cursor. Reading the conversation never acknowledges it.
use super::*;

fn number(req: &Call, key: &str, default: u64) -> Result<u64> {
    let Some(value) = req.query.get(key) else {
        return Ok(default);
    };
    value
        .parse::<u64>()
        .ok()
        .filter(|&n| n <= i64::MAX as u64)
        .ok_or_else(|| Error::invalid("Invalid message cursor."))
}

fn cursor(db: &Connection, task: &str) -> Result<u64> {
    Ok(db
        .prepare_cached("SELECT cursor FROM zeek_delegation_receipts WHERE task_id=?")?
        .query_row([task], |r| r.get(0))
        .optional()?
        .unwrap_or(0))
}

pub(super) fn page(db: &Connection, id: &str, after: u64, limit: u64) -> Result<Value> {
    if !(1..=200).contains(&limit) {
        return Err(Error::invalid(
            "The page limit must be from one through 200.",
        ));
    }
    let confirmed = cursor(db, id)?;
    let mut query = db.prepare_cached(
        "SELECT sequence,payload_json FROM zeek_delegation_messages WHERE task_id=? AND sequence>?
         ORDER BY sequence LIMIT ?",
    )?;
    let mut rows = query.query(params![id, after, limit + 1])?;
    let mut items = vec![];
    let mut position = after;
    let mut next = None;
    while let Some(row) = rows.next()? {
        if items.len() as u64 == limit {
            next = Some(position);
            break;
        }
        let data: String = row.get(1)?;
        let mut item: Value = serde_json::from_str(&data)?;
        if item["task_id"] != id {
            return Err(conflict());
        }
        position = row.get(0)?;
        item["sequence"] = json!(position);
        item["delivered"] = json!(position <= confirmed);
        items.push(item)
    }
    Ok(json!({"items":items,"cursor":position,"next_cursor":next}))
}

fn summaries(db: &Connection, development: &str) -> Result<Value> {
    let session: String = db
        .prepare_cached("SELECT session_id FROM zeek_developments WHERE id=?")?
        .query_row([development], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    crate::conversations::require_session(db, &session, false)?;
    let mut query=db.prepare_cached(
        "SELECT d.id,coalesce(r.cursor,0),
             (SELECT count(*) FROM zeek_delegation_messages m WHERE m.task_id=d.id AND m.sequence>coalesce(r.cursor,0))
         FROM zeek_delegations d LEFT JOIN zeek_delegation_receipts r ON r.task_id=d.id
         WHERE d.development_id=? AND d.session_id=? ORDER BY d.ordinal")?;
    let mut rows = query.query([development, &session])?;
    let mut items = vec![];
    while let Some(row) = rows.next()? {
        let mut item = display(db, row.get_ref(0)?.as_str().map_err(|_| conflict())?)?;
        item["message_cursor"] = json!(row.get::<_, u64>(1)?);
        item["pending_message_count"] = json!(row.get::<_, u64>(2)?);
        items.push(item)
    }
    Ok(json!({"items":items}))
}

pub(super) fn send(
    db: &Connection,
    req: &Call,
    task: &Value,
    key: &str,
    body: &Value,
    user: bool,
) -> Result<Value> {
    let id = field(task, "id")?;
    let text = field(body, "content")?;
    let kind = body
        .get("kind")
        .map_or(Some("context"), Value::as_str)
        .ok_or_else(conflict)?;
    let sender = if user { "user" } else { "coordinator" };
    if !matches!(kind, "clarification" | "context" | "guidance")
        || text.chars().count() > 32_768
        || key.trim().is_empty()
        || key.chars().count() > 1024
    {
        return Err(Error::invalid("Invalid task message."));
    }
    let logical = format!("{sender}:{key}");
    let prior:Option<(i64,String)>=db.prepare_cached(
        "SELECT sequence,payload_json FROM zeek_delegation_messages WHERE task_id=? AND logical_key=?"
    )?.query_row([id,&logical],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    if let Some((seq, raw)) = prior {
        let mut old: Value = serde_json::from_str(&raw)?;
        if old["sender"] != sender || old["content"] != text || old["kind"] != kind {
            return Err(Error::new(
                409,
                "idempotency_conflict",
                "This message identifier has different content.",
            ));
        }
        old["sequence"] = json!(seq);
        return Ok(old);
    }
    if !serde_json::from_value::<Status>(task["status"].clone())?.can_receive() {
        return Err(conflict());
    }
    let message = new_id("task_message");
    let mut item = json!({"id":message,"task_id":id,"sequence":0,"sender":sender,
        "content":text,"kind":kind,"created_at":req.now,"delivered":false});
    let sequence:i64=db.query_row(
        "INSERT INTO zeek_delegation_messages(id,task_id,logical_key,payload_json) VALUES(?,?,?,?) RETURNING sequence",
        params![message,id,logical,item.to_string()],|r|r.get(0))?;
    item["sequence"] = json!(sequence);
    emit(
        db,
        req,
        "subagent.event",
        json!({"kind":"message","action":"message_queued","task_id":id,
        "development_id":task["development_id"],"message_id":message,"message_cursor":sequence}),
        scope(db, task)?,
    )?;
    Ok(item)
}

pub(super) fn confirm(db: &Connection, req: &Call, task: &Value, through: u64) -> Result<()> {
    let id = field(task, "id")?;
    if through <= cursor(db, id)? {
        return Ok(());
    }
    if !db
        .prepare_cached("SELECT 1 FROM zeek_delegation_messages WHERE task_id=? AND sequence=?")?
        .exists(params![id, through])?
    {
        return Err(conflict());
    }
    db.execute(
        "INSERT INTO zeek_delegation_receipts(task_id,cursor)VALUES(?,?)
         ON CONFLICT(task_id) DO UPDATE SET cursor=excluded.cursor",
        params![id, through],
    )?;
    emit(
        db,
        req,
        "subagent.event",
        json!({"kind":"message","action":"message_delivered","task_id":id,
        "development_id":task["development_id"],"message_id":null,"message_cursor":through}),
        scope(db, task)?,
    )?;
    Ok(())
}

pub(super) fn cancel(db: &Connection, req: &Call, task: &mut Value) -> Result<()> {
    match task["status"].as_str() {
        Some("queued" | "running" | "blocked") => save(db, task, Transition::Cancel)?,
        Some("cancelled" | "cancelling") => return Ok(()),
        _ => return Err(conflict()),
    }
    if task["status"] == "cancelling" && task["invocation_id"].is_null() {
        save(db, task, Transition::StopConfirmed)?;
    }
    emit(
        db,
        req,
        "subagent.event",
        json!({"kind":"task","action":"cancel_requested","task_id":task["id"],
        "development_id":task["development_id"],"status":task["status"],"revision":task["revision"]}),
        scope(db, task)?,
    )?;
    Ok(())
}

pub fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    if req.operation == "listAgentTasks" {
        return Ok(Reply::json(
            200,
            summaries(
                db,
                req.parameter("development_id").ok_or_else(Error::missing)?,
            )?,
        ));
    }
    let id = req.parameter("task_id").ok_or_else(Error::missing)?;
    if req.operation == "listAgentTaskMessages" {
        display(db, id)?;
        let page = page(
            db,
            id,
            number(req, "cursor", 0)?,
            number(req, "limit", 100)?,
        )?;
        return Ok(Reply::json(200, page));
    }
    let mut task = get(db, id)?;
    transaction(db, req)?;
    let revision = req.body["expected_revision"]
        .as_u64()
        .filter(|&n| n > 0)
        .ok_or_else(stale)?;
    if req.version.and_then(|v| u64::try_from(v).ok()) != Some(revision) {
        return Err(Error::invalid(
            "If-Match must match the expected task revision.",
        ));
    }
    current(
        db,
        &task,
        revision,
        req.body["expected_generation"]
            .as_u64()
            .ok_or_else(conflict)?,
    )?;
    let content = match req.operation.as_str() {
        "sendAgentTaskMessage" => {
            let key = field(&req.body, "client_message_id")?;
            if key.chars().count() > 200 {
                return Err(Error::invalid("Invalid client message id."));
            }
            send(db, req, &task, key, &req.body, true)?
        }
        "cancelAgentTask" => {
            cancel(db, req, &mut task)?;
            task.clone()
        }
        _ => return Err(Error::missing()),
    };
    Ok(Reply::json(200, content).version(task["revision"].as_i64().ok_or_else(conflict)?))
}
