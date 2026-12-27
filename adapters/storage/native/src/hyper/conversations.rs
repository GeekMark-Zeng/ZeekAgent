use super::*;

pub(super) fn changed(db: &Connection, req: &Call, chat: &str) -> Result<()> {
    if db.execute(
        "UPDATE zeek_hyper_conversations SET updated_at=max(?,updated_at),revision=revision+1
      WHERE id=? AND deleted_at IS NULL",
        params![req.now, chat],
    )? != 1
    {
        return Err(Error::missing());
    }
    event(
        db,
        req,
        "hyper.conversation.changed",
        json!({"conversation_id":chat}),
    )
}
pub(super) fn activity(
    db: &Connection,
    req: &Call,
    chat: &str,
    goal: Option<&str>,
    message: &str,
    revision: i64,
) -> Result<()> {
    let added=db.execute("INSERT INTO zeek_hyper_activity(token,conversation_id,objective_id,message_id,revision,changed_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(conversation_id,message_id,revision) DO NOTHING",
        params![new_id("read"),chat,goal,message,revision,req.now])?;
    if added > 0 {
        changed(db, req, chat)?;
    }
    Ok(())
}

// Use one predicate for the visible marker, its acknowledgement boundary and
// the rows it consumes. A hidden progress update remains a durable unread fact.
macro_rules! visible_activity {
    () => {
        "(coalesce((SELECT json_extract(preferences,'$.progress_in_conversation')
                    FROM zeek_hyper_config WHERE id=1),1)
         OR NOT EXISTS(SELECT 1 FROM zeek_hyper_notifications n
              WHERE n.id=a.message_id AND n.objective_id=a.objective_id
                AND n.purpose='stage' AND json_extract(n.sources_json,'$[0].kind')='workspace_report'))"
    };
}

pub(super) fn current(db: &Connection, id: &str, active: bool) -> Result<Value> {
    let mut doc = db
        .prepare_cached(
            "SELECT title,topic,created_at,updated_at,(SELECT id FROM zeek_hyper_objectives
           WHERE conversation_id=c.id ORDER BY updated_at DESC,ordinal DESC LIMIT 1),
          (SELECT count(*) FROM zeek_hyper_objectives WHERE conversation_id=c.id)
          FROM zeek_hyper_conversations c WHERE id=? AND deleted_at IS NULL",
        )?
        .query_row([id], |r| {
            Ok(
                json!({"id":id,"title":r.get::<_,String>(0)?,"topic":r.get::<_,Option<String>>(1)?,
        "created_at":r.get::<_,String>(2)?,"updated_at":r.get::<_,String>(3)?,
        "latest_objective_id":r.get::<_,Option<String>>(4)?,"objective_count":r.get::<_,i64>(5)?}),
            )
        })
        .optional()?
        .ok_or_else(Error::missing)?;
    if active {
        let list=db.prepare_cached(concat!(
            "SELECT token,objective_id,message_id,revision,changed_at FROM zeek_hyper_activity WHERE ordinal IN
                (SELECT max(ordinal) FROM zeek_hyper_activity a WHERE conversation_id=? AND seen=0 AND ",
             visible_activity!(), " GROUP BY objective_id) ORDER BY ordinal DESC"
        ))?.query_map([id],|r|Ok(json!({"token":r.get::<_,String>(0)?,"objective_id":r.get::<_,Option<String>>(1)?,
            "message_id":r.get::<_,String>(2)?,"revision":r.get::<_,i64>(3)?,"changed_at":r.get::<_,String>(4)?})))?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        doc["unread"] = Value::Array(list);
    }
    Ok(doc)
}

pub(super) fn connect(
    db: &Connection,
    req: &Call,
    goal: Option<&str>,
    text: &str,
) -> Result<String> {
    let chosen = query(req, "conversation_id");
    let new = flag(req, "new_conversation")?;
    if chosen.is_some() && new {
        return Err(invalid("multiple_conversations"));
    }
    if let Some(goal) = goal {
        return visible(db, goal);
    }
    if let Some(chat) = chosen {
        current(db, chat, false)?;
        return Ok(chat.into());
    }
    let id = new_id("conversation");
    db.execute(
        "INSERT INTO zeek_hyper_conversations(id,title,created_at,updated_at) VALUES(?1,?2,?3,?3)",
        params![id, compact(text, 256), req.now],
    )?;
    Ok(id)
}

/// A quoted excerpt is display data. Only the original record identifies
/// its goal and work item; client-supplied ownership is never trusted.
pub(super) fn quote(db: &Connection, chat: &str, quote: &Value) -> Result<Value> {
    let message = field(quote, "message_id")?;
    let excerpt = field(quote, "excerpt")?;
    let raw = message.strip_prefix("reply-").unwrap_or(message);
    let reply = raw != message;
    let turn: Option<(Option<String>, Option<String>)> = db
        .prepare_cached(
            "SELECT objective_id,json_extract(response_json,'$.input_id') FROM zeek_hyper_turns
         WHERE conversation_id=? AND id=? AND (?=0 OR status<>'pending')",
        )?
        .query_row(params![chat, raw, reply], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?;
    if let Some((goal, input)) = turn {
        let id = input
            .map(|s| if reply { format!("reply-{s}") } else { s })
            .unwrap_or_else(|| message.into());
        return Ok(
            json!({"message_id":id,"excerpt":excerpt,"objective_id":goal,"source_task_id":null}),
        );
    }
    let (sql, key) = match message.split_once('-') {
        Some(("notice", id)) => (
            "SELECT objective_id,NULL FROM zeek_hyper_notifications WHERE id=?",
            id,
        ),
        Some(("delivery", id)) => (
            "SELECT objective_id,NULL FROM zeek_hyper_notifications WHERE id=? AND purpose='final'",
            id,
        ),
        Some(("progress", id)) => (
            "SELECT objective_id,work_item_id FROM zeek_hyper_workspace_reports
            WHERE id=? AND kind='progress'",
            id,
        ),
        Some(("unaccepted", id)) => ("SELECT id,NULL FROM zeek_hyper_objectives WHERE id=?", id),
        _ => (
            "SELECT objective_id,NULL FROM zeek_hyper_inputs WHERE id=?",
            raw,
        ),
    };
    let (goal, task): (String, Option<String>) = db
        .prepare_cached(sql)?
        .query_row([key], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?
        .ok_or_else(Error::missing)?;
    if visible(db, &goal)? != chat {
        return Err(Error::missing());
    }
    Ok(json!({"message_id":message,"excerpt":excerpt,"objective_id":goal,"source_task_id":task}))
}

pub(super) fn enqueue(
    db: &Connection,
    req: &Call,
    chat: &str,
    goal: Option<&str>,
    input: Value,
) -> Result<Reply> {
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_hyper_turns WHERE conversation_id=? AND status='pending'",
        )?
        .exists([chat])?
    {
        return Err(conflict("conversation_busy"));
    }
    let turn = new_id("chat");
    adoption::capture(db, &turn, field(&input, "text")?)?;
    let payload = turn_job(db, chat, &turn, goal, field(&input, "text")?)?;
    let job = execution::enqueue_job(db, req, "hyper_conversation", payload, "reconcile", None)?;
    db.execute(
        "INSERT INTO zeek_hyper_turns(id,conversation_id,objective_id,job_id,status,requested_at,
      request_json,revision) VALUES(?,?,?,?,'pending',?,?,1)",
        params![
            turn,
            chat,
            goal,
            job["job_id"].as_str(),
            req.now,
            input.to_string()
        ],
    )?;
    changed(db, req, chat)?;
    Ok(Reply::json(
        202,
        json!({"turn_id":turn,"conversation_id":chat}),
    ))
}

fn turn_job(
    db: &Connection,
    chat: &str,
    turn: &str,
    goal: Option<&str>,
    text: &str,
) -> Result<Value> {
    let mut facts = json!({"conversation_id":chat,"turn_id":turn,"objective_id":goal});
    if let Some(id) = goal {
        let item = objectives::get(db, id)?;
        if item["conversation_id"] != chat {
            return Err(Error::missing());
        }
        for key in ["context_epoch", "control_epoch", "input_revision"] {
            facts[key] = item[key].clone();
        }
    }
    jobs::payload(db, facts, text)
}

fn retry(db: &Connection, req: &Call, chat: &str) -> Result<Reply> {
    if !config::enabled(db)? {
        return Err(conflict("coordination_disabled"));
    }
    let turn = path(req, "turn_id")?;
    let (job,goal):(String,Option<String>)=db.prepare_cached(
        "SELECT job_id,objective_id FROM zeek_hyper_turns WHERE id=? AND conversation_id=? AND status='failed'
         AND ordinal=(SELECT max(ordinal) FROM zeek_hyper_turns WHERE conversation_id=?2)"
    )?.query_row([turn,chat],|r|Ok((r.get(0)?,r.get(1)?))).optional()?
      .ok_or_else(||conflict("turn_not_retryable"))?;
    crate::effects::ensure_settled(db, None, Some(&job))?;
    let text: String = db.query_row(
        "SELECT json_extract(request_json,'$.text') FROM zeek_hyper_turns WHERE id=?",
        [turn],
        |r| r.get(0),
    )?;
    let payload = turn_job(db, chat, turn, goal.as_deref(), &text)?;
    let fresh = execution::enqueue_job(db, req, "hyper_conversation", payload, "reconcile", None)?;
    db.execute(
        "UPDATE zeek_hyper_turns SET job_id=?,status='pending',response_json=NULL,
       responded_at=NULL,revision=revision+1 WHERE id=?",
        params![fresh["job_id"].as_str(), turn],
    )?;
    changed(db, req, chat)?;
    Ok(Reply::json(
        202,
        json!({"turn_id":turn,"conversation_id":chat}),
    ))
}

/// Model history is narrower than the public conversation transcript. A
/// missing task selects only unscoped chat, never another task's messages.
pub(super) fn recent_turns(
    db: &Connection,
    job: &zeekagent_kernel::JobLease,
    first: i64,
) -> Result<Vec<Value>> {
    let p = &job.payload;
    let mut stmt = db.prepare_cached(
        "SELECT json_extract(t.request_json,'$.text'),json_extract(t.response_json,'$.reply')
         FROM zeek_hyper_turns t
         JOIN zeek_jobs j ON t.job_id=j.id AND j.kind='hyper_conversation' AND j.status='succeeded'
         WHERE t.conversation_id=?1 AND t.objective_id IS ?2 AND t.ordinal>=?3
           AND t.status IN('reply','clarify') AND json_extract(t.request_json,'$.database_epoch')=?4
           AND json_extract(j.payload_json,'$.turn_id')=t.id
           AND json_extract(j.payload_json,'$.conversation_id')=?1
           AND json_extract(j.payload_json,'$.objective_id') IS ?2
           AND json_extract(j.payload_json,'$.context_epoch') IS ?5
           AND json_extract(j.payload_json,'$.model_ref')=?6 AND json_extract(j.payload_json,'$.fingerprint')=?7
         ORDER BY t.ordinal DESC LIMIT 12",
    )?;
    let mut rows = stmt.query(params![
        field(p, "conversation_id")?,
        p["objective_id"].as_str(),
        first,
        job.epoch,
        p["context_epoch"].as_i64(),
        field(p, "model_ref")?,
        field(p, "fingerprint")?
    ])?;
    let mut history = Vec::new();
    while let Some(row) = rows.next()? {
        history.push(json!({
            "user":compact(&row.get::<_,String>(0)?,2000),
            "reply":compact(&row.get::<_,String>(1)?,3000)
        }));
    }
    history.reverse();
    Ok(history)
}

pub(super) fn turns(db: &Connection, chat: &str, objective: Option<&str>) -> Result<Vec<Value>> {
    let mut stmt=db.prepare_cached(
        "SELECT id,objective_id,requested_at,status,request_json,response_json,responded_at,
                (SELECT status FROM zeek_jobs WHERE id=t.job_id)
         FROM zeek_hyper_turns t WHERE conversation_id=? AND (?2 IS NULL OR objective_id IS NULL OR objective_id=?2)
         ORDER BY ordinal DESC")?;
    let mut rows = stmt.query(params![chat, objective])?;
    let mut results = vec![];
    while let Some(r) = rows.next()? {
        let input: Value = serde_json::from_str(&r.get::<_, String>(4)?)?;
        let mut result: Value = r
            .get::<_, Option<String>>(5)?
            .map(|s| serde_json::from_str(&s))
            .transpose()?
            .unwrap_or_else(|| json!({}));
        result["id"] = json!(r.get::<_, String>(0)?);
        result["objective_id"] = json!(r.get::<_, Option<String>>(1)?);
        result["conversation_id"] = json!(chat);
        result["text"] = input["text"].clone();
        result["status"] = json!(r.get::<_, String>(3)?);
        result["created_at"] = json!(r.get::<_, String>(2)?);
        if result["status"] == "pending" {
            result["activity"] = json!(r.get::<_, Option<String>>(7)?);
        }
        result["responded_at"] = json!(r.get::<_, Option<String>>(6)?);
        if !input["reply_to"].is_null() {
            result["reply_to"] = input["reply_to"].clone();
        }
        results.push(result);
    }
    Ok(results)
}

fn retire(db: &Connection, req: &Call, chat: &str, item: &Value) -> Result<Reply> {
    if query(req, "updated_at") != item["updated_at"].as_str() {
        return Err(conflict("conversation_changed"));
    }
    let busy=db.prepare_cached("SELECT 1 FROM zeek_hyper_turns WHERE conversation_id=?1 AND status='pending'
       UNION ALL SELECT 1 FROM zeek_hyper_objectives g JOIN zeek_hyper_work_items w ON g.id=w.objective_id
          LEFT JOIN zeek_runs r ON r.id=w.run_id WHERE g.conversation_id=?1 AND w.management_state='managed'
          AND w.intent<>'stopped' AND (w.run_id IS NULL OR r.status NOT IN('succeeded','failed','cancelled'))
       UNION ALL SELECT 1 FROM zeek_hyper_inputs i JOIN zeek_jobs j ON j.id=json_extract(i.planning_json,'$.job_id')
          JOIN zeek_hyper_objectives g ON g.id=i.objective_id
          WHERE g.conversation_id=?1 AND j.status NOT IN('succeeded','failed','cancelled')")?.exists([chat])?;
    if busy {
        return Err(conflict("conversation_active"));
    }
    db.execute(
        "UPDATE zeek_hyper_conversations SET deleted_at=?,revision=revision+1 WHERE id=?",
        params![req.now, chat],
    )?;
    event(
        db,
        req,
        "hyper.conversation.changed",
        json!({"conversation_id":chat}),
    )?;
    Ok(Reply::empty(204))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let active = flag(req, "include_activity")?;
    if req.operation == "listHyperConversations" {
        let mut data = vec![];
        let mut query = db.prepare_cached(
            "SELECT id FROM zeek_hyper_conversations WHERE deleted_at IS NULL
            ORDER BY updated_at DESC,id",
        )?;
        let mut it = query.query([])?;
        while let Some(row) = it.next()? {
            data.push(current(db, &row.get::<_, String>(0)?, active)?);
        }
        return Ok(ok(page(db, req, data)?));
    }
    let chat = path(req, "conversation_id")?;
    let item = current(db, chat, active)?;
    match req.operation.as_str() {
        "getHyperConversation" => Ok(ok(item)),
        "markHyperConversationRead" => {
            let goal = req.body["objective_id"].as_str();
            let token = field(&req.body, "token")?;
            let upto: i64 = db
                .prepare_cached(concat!(
                    "SELECT CASE WHEN a.seen=0 AND ", visible_activity!(), " THEN ordinal ELSE 0 END
                     FROM zeek_hyper_activity a WHERE token=? AND conversation_id=? AND objective_id IS ?"
                ))?
                .query_row(params![token, chat, goal], |r| r.get(0))
                .optional()?
                .ok_or_else(Error::missing)?;
            if upto == 0 {
                // A different client consumed this receipt or muted the progress report.
                return Ok(Reply::empty(204));
            }
            let n = db.execute(
                concat!(
                    "UPDATE zeek_hyper_activity AS a SET seen=1 WHERE conversation_id=?
                    AND objective_id IS ? AND seen=0 AND ordinal<=? AND ",
                    visible_activity!()
                ),
                params![chat, goal, upto],
            )?;
            if n > 0 {
                if let Some(goal) = goal {
                    notices::mark_seen(db, req, chat, goal, upto)?;
                }
                event(
                    db,
                    req,
                    "hyper.conversation.changed",
                    json!({"conversation_id":chat}),
                )?;
            }
            Ok(Reply::empty(204))
        }
        "deleteHyperConversation" => retire(db, req, chat, &item),
        "listHyperConversationTurns" => Ok(ok(page(
            db,
            req,
            turns(db, chat, query(req, "objective_id"))?,
        )?)),
        "retryHyperConversationTurn" => retry(db, req, chat),
        "listHyperConversationInputs" => {
            let mut sql=db.prepare_cached(
                "SELECT i.id,i.objective_id,i.text,i.created_at,i.planning_json FROM zeek_hyper_inputs i
                 JOIN zeek_hyper_objectives g ON g.id=i.objective_id WHERE g.conversation_id=?
                 AND i.issuer_kind='user' ORDER BY i.ordinal DESC")?;
            let mut it = sql.query([chat])?;
            let mut data = vec![];
            while let Some(r) = it.next()? {
                let mut row = json!({"id":r.get::<_,String>(0)?,"objective_id":r.get::<_,String>(1)?,
                    "text":r.get::<_,String>(2)?,"created_at":r.get::<_,String>(3)?});
                if flag(req, "include_receipts")?
                    && let Some(raw) = r.get::<_, Option<String>>(4)?
                {
                    row["planning"] = serde_json::from_str(&raw)?;
                }
                data.push(row);
            }
            Ok(ok(page(db, req, data)?))
        }
        _ => Err(Error::missing()),
    }
}
