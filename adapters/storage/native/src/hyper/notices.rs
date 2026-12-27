//! Notifications are durable projections of worker facts. Reading an old
//! revision cannot acknowledge a later issue on the same subject.
use super::*;

#[cfg(test)]
mod tests;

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
    let only_counts = query(req, "limit") == Some("0");
    let include_reminders = flag(req, "include_reminder_count")?;
    let (stages, progress): (bool, bool) = if include_reminders {
        db.prepare_cached(
            "SELECT coalesce(json_extract(preferences,'$.stage_badge'),1),
                    coalesce(json_extract(preferences,'$.progress_in_conversation'),1)
               FROM zeek_hyper_config WHERE id=1",
        )?
        .query_row([], |r| Ok((r.get(0)?, r.get(1)?)))?
    } else {
        (true, true)
    };
    let mut stmt=db.prepare_cached(
        "SELECT n.id,n.objective_id,g.title,n.purpose,n.subject_id,n.state,n.semantic_revision,n.read_revision,
         n.published_at,n.sources_json,n.extras_json,g.review_required,
         CASE WHEN NOT ?4 AND n.purpose='stage' THEN
             coalesce(json_extract(n.sources_json,'$[0].kind')='workspace_report',0) ELSE 0 END
         FROM zeek_hyper_notifications n
         JOIN zeek_hyper_objectives g ON g.id=n.objective_id
         JOIN zeek_hyper_conversations c ON c.id=g.conversation_id
         WHERE c.deleted_at IS NULL AND (?1 IS NULL OR n.objective_id=?1) AND (?2 IS NULL OR g.conversation_id=?2)
           AND (?3 OR n.purpose NOT IN ('milestone','execution_summary'))
         ORDER BY n.published_at DESC,n.ordinal DESC")?;
    let mut rows = stmt.query(params![
        query(req, "objective_id"),
        query(req, "conversation_id"),
        results,
        progress
    ])?;
    let (mut unread_count, mut reminders) = (0u64, 0u64);
    let mut items = Vec::new();
    while let Some(row) = rows.next()? {
        let purpose: String = row.get(3)?;
        let state: String = if row.get::<_, bool>(11)?
            && matches!(purpose.as_str(), "execution_summary" | "milestone")
        {
            "review_required".into()
        } else {
            row.get(5)?
        };
        let (version, seen) = (row.get::<_, i64>(6)?, row.get::<_, i64>(7)?);
        let new = version > seen && !matches!(state.as_str(), "resolved" | "unavailable");
        let open = matches!(state.as_str(), "pending" | "review_required");
        unread_count += u64::from(new);
        let muted = !stages && matches!(purpose.as_str(), "stage" | "milestone");
        reminders += u64::from(new && !muted && !row.get::<_, bool>(12)?);
        if only_counts || (unread && !new) || (pending && !open) {
            continue;
        }
        let sources: Vec<Value> = if matches!(state.as_str(), "unavailable" | "review_required") {
            vec![]
        } else {
            serde_json::from_str(&row.get::<_, String>(9)?)?
        };
        let extras: Value = serde_json::from_str(&row.get::<_, String>(10)?)?;
        let mut item = json!({"id":row.get::<_,String>(0)?,"objective_id":row.get::<_,String>(1)?,
            "objective_title":row.get::<_,String>(2)?,"purpose":purpose,
            "subject_id":row.get::<_,String>(4)?,"state":state,"semantic_revision":version,"read_revision":seen,
            "published_at":row.get::<_,String>(8)?,"source_count":sources.len(),"source":sources.first()});
        if previews {
            item["stage_previews"] = json!(sources.iter().take(3).collect::<Vec<_>>());
        }
        if results && state == "recorded" && extras["execution_summary"].is_array() {
            item["source_count"] =
                json!(extras["execution_summary"].as_array().map_or(0, Vec::len));
            item["execution_summary"] = extras["execution_summary"].clone();
            if previews && let Some(replies) = extras["reply_refs"].as_array() {
                item["stage_previews"] = json!(replies.iter().take(3).collect::<Vec<_>>());
            }
        }
        items.push(item);
    }
    let mut data = page(db, req, items)?;
    if results {
        visible_summaries(db, &mut data)?;
    }
    data["unread_count"] = json!(unread_count);
    if include_reminders {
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

pub(super) fn mark_seen(
    db: &Connection,
    req: &Call,
    chat: &str,
    goal: &str,
    upto: i64,
) -> Result<()> {
    // A read receipt may consume many notifications of one objective. Use one
    // changed notification to invalidate the objective and the global badge.
    let changed: Option<(String, i64)> = db
        .prepare_cached(
            "UPDATE zeek_hyper_notifications AS n SET read_revision=semantic_revision
         WHERE objective_id=?1 AND read_revision<semantic_revision
         AND EXISTS(SELECT 1 FROM zeek_hyper_activity a WHERE a.conversation_id=?2
           AND a.objective_id=?1 AND a.seen=1 AND a.ordinal<=?3
           AND a.message_id=n.id AND a.revision=n.semantic_revision)
         RETURNING id,semantic_revision",
        )?
        .query_row(params![goal, chat, upto], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?;
    if let Some((id, revision)) = changed {
        event(
            db,
            req,
            "hyper.notification.changed",
            json!({
                "database_epoch":req.epoch,"objective_id":goal,"notification_id":id,"semantic_revision":revision
            }),
        )?;
    }
    Ok(())
}

struct Publication<'a> {
    purpose: &'a str,
    subject: &'a str,
    key: &'a str,
    sources: &'a [Value],
    extra: Value,
    revision: i64,
}

/// Extra conversation facts are immutable within their publication batch.
/// A replay must not create a second message, even after the first was read.
fn once(db: &Connection, req: &Call, goal: &str, publication: Publication<'_>) -> Result<()> {
    let Publication {
        purpose,
        subject,
        key,
        sources,
        extra,
        revision,
    } = publication;
    let chat = visible(db, goal)?;
    let id = new_id("notice");
    let seen = if purpose == "execution_summary" && extra["reply_refs"].is_null() {
        revision
    } else {
        0
    };
    if db.execute(
        "INSERT INTO zeek_hyper_notifications(id,objective_id,purpose,subject_id,state,
          semantic_revision,read_revision,published_at,sources_json,extras_json,publication)
         VALUES(?,?,?,?,'recorded',?,?,?,?,?,?)
         ON CONFLICT(objective_id,purpose,subject_id,publication) DO NOTHING",
        params![
            id,
            goal,
            purpose,
            subject,
            revision,
            seen,
            req.now,
            serde_json::to_string(sources)?,
            extra.to_string(),
            key
        ],
    )? == 1
    {
        if seen == 0 {
            conversations::activity(db, req, &chat, Some(goal), &id, revision)?;
        }
        event(
            db,
            req,
            "hyper.notification.published",
            json!({"notification_id":id,"objective_id":goal,
            "purpose":purpose,"state":"recorded","subject_id":subject,"semantic_revision":revision}),
        )?;
    }
    Ok(())
}

pub(super) fn summary(
    db: &Connection,
    req: &Call,
    goal: &str,
    revision: i64,
    identity: &Value,
    results: &[Value],
    replies: &[Value],
) -> Result<()> {
    let mut extra = json!({"execution_summary":results});
    if !replies.is_empty() {
        extra["reply_refs"] = json!(replies);
    }
    let key = crate::conversations::digest(&json!([req.epoch, goal, revision, identity]))?;
    once(
        db,
        req,
        goal,
        Publication {
            purpose: "execution_summary",
            subject: goal,
            key: &key,
            sources: &[],
            extra,
            revision,
        },
    )
}

pub(crate) fn milestone(
    db: &Connection,
    req: &Call,
    lease: &execution::Lease,
    stage: &str,
    count: usize,
) -> Result<()> {
    let Some(task) = lease.run["execution_limit"]["work_item_id"]
        .as_str()
        .filter(|_| count > 0)
    else {
        return Ok(());
    };
    let Some((goal,source))=db.prepare_cached(
        "SELECT g.id,json_object('kind','run','id',r.id,'version',r.version,'run_id',r.id,
         'generation',r.generation,'task_id',t.id,'workspace_id',w.id,'workspace_name',w.display_name,
         'session_id',s.id,'milestone',?5,'count',?6)
         FROM zeek_hyper_work_items t JOIN zeek_hyper_objectives g ON g.id=t.objective_id
         JOIN zeek_hyper_conversations c ON c.id=g.conversation_id AND c.deleted_at IS NULL
         JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.archived_at IS NULL AND w.deleted_at IS NULL
           AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
         JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=w.id AND s.archived_at IS NULL AND s.deleted_at IS NULL
         JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=s.id AND r.status='running'
         WHERE t.id=?1 AND r.id=?2 AND r.generation=?3 AND r.worker_owner=?4
           AND g.intent='active' AND g.review_required=0 AND t.management_state='managed' AND t.intent='active'
           AND json_extract(r.snapshot_json,'$.execution_limit.work_item_id')=t.id"
    )?.query_row(params![task,lease.run_id,lease.generation,lease.token,stage,count],
       |r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?))).optional()?else{return Ok(())};
    let subject = format!("{}:{stage}", lease.run_id);
    let key = crate::conversations::digest(&json!([task, lease.run_id, lease.generation, stage]))?;
    once(
        db,
        req,
        &goal,
        Publication {
            purpose: "milestone",
            subject: &subject,
            key: &key,
            sources: &[serde_json::from_str(&source)?],
            extra: json!({}),
            revision: 1,
        },
    )
}

/// Preserve the recorded result when a workspace is archived, but drop the
/// navigation target and any diagnosis that can no longer be inspected.
fn visible_summaries(db: &Connection, page: &mut Value) -> Result<()> {
    let Some(rows) = page["items"].as_array_mut() else {
        return Ok(());
    };
    if !rows.iter().any(|r| r["execution_summary"].is_array()) {
        return Ok(());
    }
    let links = rows
        .iter()
        .flat_map(|r| r["execution_summary"].as_array().into_iter().flatten())
        .filter_map(|r| Some((r["workspace_id"].as_str()?, r["session_id"].as_str()?)))
        .collect::<Vec<_>>();
    let valid=db.prepare_cached(
        "SELECT s.id,w.id FROM json_each(?) x
         JOIN zeek_sessions s ON s.id=json_extract(x.value,'$[1]') AND s.archived_at IS NULL AND s.deleted_at IS NULL
         JOIN zeek_workspaces w ON s.workspace_id=w.id AND w.id=json_extract(x.value,'$[0]')
          AND w.archived_at IS NULL AND w.deleted_at IS NULL"
    )?.query_map([serde_json::to_string(&links)?],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?)))?
        .collect::<rusqlite::Result<std::collections::BTreeMap<_,_>>>()?;
    // One lookup for the visible page. Retain only references in storage
    // and never project an answer after its session is archived or replaced.
    let refs = rows
        .iter()
        .filter(|r| r["purpose"] == "execution_summary")
        .flat_map(|r| r["stage_previews"].as_array().into_iter().flatten())
        .filter(|r| {
            r["session_id"]
                .as_str()
                .and_then(|s| valid.get(s))
                .is_some_and(|w| r["workspace_id"] == *w)
        })
        .collect::<Vec<_>>();
    let mut excerpts = std::collections::BTreeMap::new();
    if !refs.is_empty() {
        let mut query = db.prepare_cached(
            "SELECT x.key,m.content_json FROM json_each(?) x
             JOIN zeek_runs r ON r.id=json_extract(x.value,'$.run_id')
               AND r.session_id=json_extract(x.value,'$.session_id')
               AND r.generation=json_extract(x.value,'$.generation') AND r.status='succeeded'
               AND json_extract(r.snapshot_json,'$.execution_limit.work_item_id')=json_extract(x.value,'$.task_id')
             JOIN zeek_run_dispositions d ON d.run_id=r.id AND d.generation=r.generation
               AND d.decision='not_required' AND d.config_digest=json_extract(r.snapshot_json,'$.config_digest')
             JOIN zeek_messages m ON m.id=json_extract(x.value,'$.id')
               AND m.id=json_extract(d.details_json,'$.final_message_id') AND m.owner_session_id=r.session_id
               AND m.turn_id=r.turn_id AND m.role='assistant' AND m.status='completed'
               AND m.version=json_extract(x.value,'$.version') AND m.content_digest=json_extract(x.value,'$.digest')"
        )?;
        let mut matching = query.query([serde_json::to_string(&refs)?])?;
        while let Some(row) = matching.next()? {
            let source = refs[row.get::<_, usize>(0)?];
            let content: String = row.get(1)?;
            if crate::conversations::digest(&serde_json::from_str(&content)?)? == source["digest"] {
                excerpts.insert(source.to_string(), compact(&tasks::text(&content)?, 180));
            }
        }
    }
    for notice in rows {
        if notice["purpose"] == "execution_summary"
            && let Some(previews) = notice
                .get_mut("stage_previews")
                .and_then(Value::as_array_mut)
        {
            previews.retain_mut(|source| {
                let Some(label) = excerpts.get(&source.to_string()) else {
                    return false;
                };
                source["label"] = json!(label);
                true
            });
        }
        if let Some(results) = notice
            .get_mut("execution_summary")
            .and_then(Value::as_array_mut)
        {
            for result in results {
                if !result["session_id"]
                    .as_str()
                    .and_then(|s| valid.get(s))
                    .is_some_and(|w| result["workspace_id"] == *w)
                {
                    result["session_id"] = Value::Null;
                    result
                        .as_object_mut()
                        .ok_or_else(Error::unavailable)?
                        .remove("verification_issue");
                }
            }
        }
    }
    Ok(())
}
