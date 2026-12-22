//! Notifications are durable projections of worker facts. Reading an old
//! revision cannot acknowledge a later issue on the same subject.
use super::*;

pub(super) fn publish(
    db: &Connection,
    req: &Call,
    goal: &str,
    purpose: &str,
    subject: &str,
    state: &str,
    sources: &[Value],
) -> Result<()> {
    let chat = visible(db, goal)?;
    let row:Option<(String,i64)>=db.prepare_cached(
        "INSERT INTO zeek_hyper_notifications(id,objective_id,purpose,subject_id,state,semantic_revision,
           published_at,sources_json,extras_json) VALUES(?,?,?,?,?,1,?,?,?)
         ON CONFLICT(objective_id,purpose,subject_id,publication) DO UPDATE SET semantic_revision=semantic_revision+1,
           state=excluded.state,published_at=excluded.published_at,sources_json=excluded.sources_json,
           extras_json=excluded.extras_json
         WHERE state<>excluded.state OR sources_json<>excluded.sources_json OR extras_json<>excluded.extras_json
         RETURNING id,semantic_revision")?
        .query_row(params![new_id("notice"),goal,purpose,subject,state,req.now,serde_json::to_string(sources)?,
            "{}"],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    if let Some((id, v)) = row {
        if !matches!(state, "resolved" | "unavailable") {
            conversations::activity(db, req, &chat, Some(goal), &id, v)?;
        }
        event(
            db,
            req,
            if v == 1 {
                "hyper.notification.published"
            } else {
                "hyper.notification.changed"
            },
            json!({"notification_id":id,"objective_id":goal,"purpose":purpose,"state":state,
                "subject_id":subject,"semantic_revision":v}),
        )?;
    }
    Ok(())
}

fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let unread = flag(req, "unread_only")?;
    let pending = flag(req, "pending_only")?;
    let previews = flag(req, "include_stage_previews")?;
    let results = flag(req, "include_execution_summaries")?;
    let mut stmt=db.prepare_cached(
        "SELECT n.id,n.objective_id,g.title,n.purpose,n.subject_id,n.state,n.semantic_revision,n.read_revision,
         n.published_at,n.sources_json,n.extras_json FROM zeek_hyper_notifications n
         JOIN zeek_hyper_objectives g ON g.id=n.objective_id
         JOIN zeek_hyper_conversations c ON c.id=g.conversation_id
         WHERE c.deleted_at IS NULL AND (?1 IS NULL OR n.objective_id=?1) AND (?2 IS NULL OR g.conversation_id=?2)
         ORDER BY n.published_at DESC,n.ordinal DESC")?;
    let mut rows = stmt.query([query(req, "objective_id"), query(req, "conversation_id")])?;
    let (mut unread_count, mut reminders) = (0u64, 0u64);
    let mut items = Vec::new();
    while let Some(row) = rows.next()? {
        let state: String = row.get(5)?;
        let (version, seen) = (row.get::<_, i64>(6)?, row.get::<_, i64>(7)?);
        let new = version > seen && !matches!(state.as_str(), "resolved" | "unavailable");
        let open = matches!(state.as_str(), "pending" | "review_required");
        unread_count += u64::from(new);
        reminders += u64::from(open || new);
        if (unread && !new) || (pending && !open) {
            continue;
        }
        let sources: Vec<Value> = if state == "unavailable" {
            vec![]
        } else {
            serde_json::from_str(&row.get::<_, String>(9)?)?
        };
        let extras: Value = serde_json::from_str(&row.get::<_, String>(10)?)?;
        let mut item = json!({"id":row.get::<_,String>(0)?,"objective_id":row.get::<_,String>(1)?,
            "objective_title":row.get::<_,String>(2)?,"purpose":row.get::<_,String>(3)?,
            "subject_id":row.get::<_,String>(4)?,"state":state,"semantic_revision":version,"read_revision":seen,
            "published_at":row.get::<_,String>(8)?,"source_count":sources.len(),"source":sources.first()});
        if previews {
            item["stage_previews"] = json!(sources.iter().take(3).collect::<Vec<_>>());
        }
        if results && extras["execution_summary"].is_array() {
            item["execution_summary"] = extras["execution_summary"].clone();
        }
        items.push(item);
    }
    let mut data = page(db, req, items)?;
    data["unread_count"] = json!(unread_count);
    if flag(req, "include_reminder_count")? {
        data["reminder_count"] = json!(reminders);
    }
    if flag(req, "include_event_position")? {
        let seq: i64 = db.query_row(
            "SELECT coalesce(max(sequence),0) FROM zeek_events",
            [],
            |r| r.get(0),
        )?;
        data["event_position"] = json!({"database_epoch":req.epoch,"sequence":seq});
    }
    Ok(ok(data))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    if req.operation == "listHyperNotifications" {
        return list(db, req);
    }
    let id = path(req, "notification_id")?;
    let (goal,version,state,raw):(String,i64,String,String)=db.query_row(
        "SELECT objective_id,semantic_revision,state,sources_json FROM zeek_hyper_notifications WHERE id=?",
        [id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional()?.ok_or_else(Error::missing)?;
    let chat = visible(db, &goal)?;
    if req.operation == "markHyperNotificationRead" {
        if req.body["semantic_revision"] != version {
            return Err(conflict("notification_changed"));
        }
        let n = db.execute(
            "UPDATE zeek_hyper_notifications SET read_revision=semantic_revision
            WHERE id=? AND read_revision<semantic_revision",
            [id],
        )?;
        if n > 0 {
            db.execute(
                "UPDATE zeek_hyper_activity SET seen=1 WHERE conversation_id=? AND objective_id=?
                AND message_id=? AND revision<=?",
                params![chat, goal, id, version],
            )?;
            event(
                db,
                req,
                "hyper.notification.changed",
                json!({"notification_id":id,"objective_id":goal,
                "semantic_revision":version,"read_revision":version}),
            )?;
        }
        return Ok(ok(
            json!({"notification_id":id,"objective_id":goal,"read_revision":version}),
        ));
    }
    let sources: Vec<Value> = if state == "unavailable" {
        vec![]
    } else {
        serde_json::from_str(&raw)?
    };
    let members = sources
        .into_iter()
        .enumerate()
        .map(|(index, source)| {
            json!({
                "id":format!("{id}-{version}-{index}"),"state":state,"source":source
            })
        })
        .collect();
    Ok(ok(page(db, req, members)?))
}

pub(super) fn mark_seen(db: &Connection, chat: &str, goal: Option<&str>, upto: i64) -> Result<()> {
    db.execute(
        "UPDATE zeek_hyper_notifications AS n SET read_revision=semantic_revision
         WHERE objective_id IS ?1 AND read_revision<semantic_revision
         AND EXISTS(SELECT 1 FROM zeek_hyper_activity a WHERE a.conversation_id=?2
           AND a.objective_id IS ?1 AND a.ordinal<=?3 AND a.message_id=n.id AND a.revision=n.semantic_revision)",
        params![goal,chat,upto])?;
    Ok(())
}
