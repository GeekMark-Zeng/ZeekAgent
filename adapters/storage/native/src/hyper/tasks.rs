use super::*;

const PROJECT:&str="SELECT json_object('id',t.id,'version',t.version,'workspace_id',t.workspace_id,
 'objective_id',t.objective_id,'source_input_id',t.source_input_id,'input_revision',t.input_revision,
 'state',t.state,'management_state',t.management_state,'intent',t.intent,'priority',t.priority,
 'created_at',t.created_at,'ready_since',t.ready_since,'session_id',t.session_id,
 'development_id',t.development_id,'run_id',t.run_id,'objective_intent',o.intent,'objective_control_epoch',o.control_epoch),
 t.detail_json,r.status,r.generation,d.status,b.status,p.intake,w.archived_at IS NOT NULL OR w.deleted_at IS NOT NULL,
 t.session_id IS NOT NULL AND (s.id IS NULL OR s.deleted_at IS NOT NULL OR s.archived_at IS NOT NULL),
 json_extract(r.snapshot_json,'$.checkpoint_ref.checkpoint_id'),json_extract(f.snapshot_json,'$.model_ref'),
 coalesce(json_extract(r.snapshot_json,'$.execution_limit.permission_level'),
          json_extract(f.snapshot_json,'$.permission_level')),json_extract(f.snapshot_json,'$.verification_policy.strategy'),
 json_extract(f.snapshot_json,'$.harness.mode'),json_extract(f.snapshot_json,'$.reasoning_effort'),s.permission_level
 FROM zeek_hyper_work_items t JOIN zeek_hyper_objectives o ON t.objective_id=o.id
 JOIN zeek_hyper_conversations c ON o.conversation_id=c.id JOIN zeek_workspaces w ON w.id=t.workspace_id
 LEFT JOIN zeek_hyper_intake p ON p.workspace_id=t.workspace_id
 LEFT JOIN zeek_sessions s ON s.id=t.session_id
 LEFT JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=t.session_id
 LEFT JOIN zeek_config_snapshots f ON f.id=r.config_snapshot_id
 LEFT JOIN zeek_developments d ON d.id=t.development_id AND d.session_id=t.session_id
 LEFT JOIN zeek_working_copies b ON b.id=s.working_copy_id AND b.session_id=s.id
 WHERE c.deleted_at IS NULL";

const FIELDS: &[&str] = &[
    "id",
    "version",
    "workspace_id",
    "workspace_name",
    "objective_id",
    "outcome",
    "input_revision",
    "state",
    "activity",
    "priority",
    "created_at",
    "ready_since",
    "dependency_count",
];

fn row(item: &rusqlite::Row<'_>, detail: bool) -> Result<Value> {
    let mut task: Value = serde_json::from_str(&item.get::<_, String>(0)?)?;
    let meta: Value = serde_json::from_str(&item.get::<_, String>(1)?)?;
    for name in [
        "workspace_name",
        "outcome",
        "control_epoch",
        "requested_settings",
        "settings_revision",
        "requirement_id",
        "dependency_count",
        "settings_source",
        "closure",
        "dispatch_reason",
        "permission_ceiling",
        "model_change_status",
    ] {
        if let Some(value) = meta.get(name) {
            task[name] = value.clone();
        }
    }
    let status: Option<String> = item.get(2)?;
    let copy_status: Option<String> = item.get(5)?;
    let state = field(&task, "state")?;
    let activity = if task["management_state"] == "source_retired" || item.get::<_, bool>(8)? {
        "session_unavailable"
    } else if state == "detached" || state == "stopped" {
        state
    } else if item.get::<_, bool>(7)? {
        "workspace_unavailable"
    } else {
        match status.as_deref() {
            Some("cancelling") => "stopping",
            Some("recovery_required") => "review_required",
            Some("paused") => "run_paused",
            Some("succeeded") => "execution_finished",
            Some("failed" | "cancelled") => "execution_failed",
            Some("queued") if copy_status.as_deref() != Some("ready") => "preparing_workspace",
            Some(v) if v != "queued" => v,
            _ if task["intent"] == "paused" || task["objective_intent"] == "paused" => "paused",
            _ if item.get::<_, Option<String>>(6)?.as_deref() == Some("paused") => {
                "workspace_dispatch_paused"
            }
            Some("queued") => "queued",
            _ => state,
        }
    };
    task["activity"] = json!(activity);
    if !detail {
        return Ok(copy(&task, FIELDS));
    }
    if let Some(name) = status {
        let mut running = json!({"generation":item.get::<_,i64>(3)?,"run_status":name,
            "development_status":item.get::<_,Option<String>>(4)?,
            "checkpoint_id":item.get::<_,Option<String>>(9)?,
            "verification_strategy":item.get::<_,Option<String>>(12)?,
            "harness_mode":item.get::<_,Option<String>>(13)?});
        for key in [
            "delivery",
            "checks",
            "reason",
            "verification_snapshot_id",
            "delivery_gap",
        ] {
            if let Some(v) = meta.get(key) {
                running[key] = v.clone();
            }
        }
        task["execution"] = running;
        task["current_model_ref"] = json!(item.get::<_, Option<String>>(10)?);
        task["run_permission"] = json!(item.get::<_, Option<String>>(11)?);
        if !task["run_permission"].is_null()
            && task["permission_ceiling"].is_string()
            && let Some(live) = item.get::<_, Option<String>>(15)?
        {
            task["run_permission"] = json!(
                preferences::level(&task["run_permission"])?
                    .min(preferences::level(&json!(live))?)
                    .min(preferences::limit(&task)?)
            );
        }
        task["current_reasoning_effort"] = json!(item.get::<_, Option<String>>(14)?);
    }
    Ok(task)
}

pub(super) fn get(db: &Connection, id: &str) -> Result<Value> {
    let mut statement = db.prepare_cached(&format!("{PROJECT} AND t.id=?"))?;
    let mut rows = statement.query([id])?;
    let mut task = row(rows.next()?.ok_or_else(Error::missing)?, true)?;
    if let Some(run) = task["run_id"].as_str().map(String::from) {
        if let Some(generation) = task["execution"]["generation"].as_i64()
            && let Some(report) = crate::effects::browser_report(db, &run, generation)?
        {
            task["browser_report"] = report;
        }
        for (key, table) in [
            ("approvals", "zeek_approvals"),
            ("questions", "zeek_run_questions"),
        ] {
            let sql = format!(
                "SELECT id,version FROM {table} WHERE run_id=? AND status='pending' ORDER BY id"
            );
            let values = db
                .prepare_cached(&sql)?
                .query_map([&run], |r| {
                    Ok(json!({
                "id":r.get::<_,String>(0)?,"version":r.get::<_,i64>(1)?}))
                })?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            task["execution"][key] = json!(values);
        }
        task["execution"]["has_unknown_operations"] = json!(
            db.prepare_cached("SELECT 1 FROM zeek_operations WHERE run_id=? AND status='unknown'")?
                .exists([run])?
        );
    }
    Ok(task)
}

/// Project the same activity as the task list. Count all tasks but keep
/// only three candidates per activity before ranking the visible examples.
pub(super) fn progress(db: &Connection, goal: &str, snapshot: &mut Value) -> Result<()> {
    let mut stmt = db.prepare_cached(&format!("{PROJECT} AND t.objective_id=? ORDER BY t.id"))?;
    let mut rows = stmt.query([goal])?;
    let mut counts = std::collections::BTreeMap::<String, usize>::new();
    let mut examples = Vec::new();
    while let Some(raw) = rows.next()? {
        let task = row(raw, false)?;
        let activity = field(&task, "activity")?;
        let position = counts.entry(activity.to_owned()).or_default();
        *position += 1;
        if *position > 3 || snapshot["review_required"] != false {
            continue;
        }
        let priority = match activity {
            "waiting_approval"
            | "waiting_input"
            | "dispatch_blocked"
            | "execution_failed"
            | "review_required"
            | "workspace_unavailable"
            | "session_unavailable" => 0,
            "execution_finished" => 2,
            _ => 1,
        };
        let id = field(&task, "id")?;
        let mut highlight = copy(&task, &["workspace_name", "outcome", "activity"]);
        highlight["task_id"] = json!(id);
        examples.push(((priority, *position, id.to_owned()), highlight));
    }
    snapshot["activities"] = json!(counts);
    if !examples.is_empty() {
        examples.sort_unstable_by(|a, b| a.0.cmp(&b.0));
        snapshot["highlights"] = Value::Array(
            examples
                .into_iter()
                .take(3)
                .map(|(_, value)| value)
                .collect(),
        );
    }
    Ok(())
}

fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let mut stmt=db.prepare_cached(&format!("{PROJECT} AND (?1 IS NULL OR o.id=?1) AND (?2 IS NULL OR t.id=?2)
        AND (?3 IS NULL OR w.id=?3) AND (?4 IS NULL OR o.conversation_id=?4) AND (?5 IS NULL OR t.state=?5)
        ORDER BY t.ordinal"))?;
    let mut rows = stmt.query([
        query(req, "objective_id"),
        query(req, "task_id"),
        query(req, "workspace_id"),
        query(req, "conversation_id"),
        query(req, "state"),
    ])?;
    let mut data = Vec::new();
    let needs_input = flag(req, "needs_input")?;
    while let Some(r) = rows.next()? {
        let item = row(r, false)?;
        if query(req, "activity").is_some_and(|name| item["activity"] != name)
            || needs_input
                && !matches!(
                    item["activity"].as_str(),
                    Some(
                        "waiting_approval"
                            | "waiting_input"
                            | "review_required"
                            | "recovery_required"
                            | "dispatch_blocked"
                            | "workspace_unavailable"
                    )
                )
        {
            continue;
        }
        data.push(item);
    }
    Ok(ok(page(db, req, data)?))
}

fn source(db: &Connection, req: &Call) -> Result<Reply> {
    let version = query(req, "message_version")
        .map(str::parse::<i64>)
        .transpose()
        .map_err(|_| invalid("version"))?;
    let values:(String,String,i64)=db.prepare_cached(
        "SELECT i.objective_id,i.input_id,h.input_revision FROM zeek_hyper_instructions i
        JOIN zeek_hyper_inputs h ON h.id=i.input_id AND i.objective_id=h.objective_id
        JOIN zeek_hyper_work_items t ON t.id=i.work_item_id AND t.management_state<>'source_retired'
        JOIN zeek_messages m ON m.owner_session_id=i.session_id AND m.id=i.message_id
        JOIN zeek_sessions s ON s.id=m.owner_session_id AND s.deleted_at IS NULL
        WHERE i.session_id=?1 AND i.message_id=?2 AND (?3 IS NULL OR i.message_version=?3)
        AND (?4 IS NULL OR i.message_digest=?4) AND m.version=i.message_version AND m.content_digest=i.message_digest"
    )?.query_row(params![path(req,"session_id")?,path(req,"message_id")?,version,query(req,"message_digest")],
        |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?.ok_or_else(Error::missing)?;
    visible(db, &values.0)?;
    Ok(ok(
        json!({"objective_id":values.0,"input_id":values.1,"input_revision":values.2,"database_epoch":req.epoch}),
    ))
}

fn instructions(db: &Connection, req: &Call, id: &str) -> Result<Reply> {
    let replies = flag(req, "include_replies")?;
    let mut stmt=db.prepare_cached(
        "SELECT i.id,i.input_id,h.input_revision,i.message_id,i.message_version,i.message_digest,
         r.turn_id,i.created_at,m.content_json,a.id,a.version,a.content_digest,a.updated_at,a.content_json,r.id,r.generation
         FROM zeek_hyper_instructions i JOIN zeek_hyper_inputs h ON h.id=i.input_id
         JOIN zeek_runs r ON r.id=i.run_id AND r.session_id=i.session_id
         JOIN zeek_messages m ON i.message_id=m.id AND m.version=i.message_version AND m.content_digest=i.message_digest
         LEFT JOIN zeek_run_dispositions d ON d.run_id=r.id AND d.generation=r.generation
         LEFT JOIN zeek_messages a ON a.id=coalesce(json_extract(d.details_json,'$.final_message_id'),
            CASE WHEN json_extract(i.mandate_json,'$.archived')=1 THEN
                json_extract(r.snapshot_json,'$.phases[#-1].details.delivery.final_message_id') END)
             AND a.role='assistant' AND a.owner_session_id=i.session_id AND a.turn_id=r.turn_id AND a.status='completed'
         WHERE i.work_item_id=? ORDER BY i.ordinal DESC")?;
    let mut rows = stmt.query([id])?;
    let mut data = Vec::new();
    while let Some(r) = rows.next()? {
        let mut item = json!({"id":r.get::<_,String>(0)?,"source_input_id":r.get::<_,String>(1)?,
            "input_revision":r.get::<_,i64>(2)?,"message_id":r.get::<_,String>(3)?,"message_version":r.get::<_,i64>(4)?,
            "message_digest":r.get::<_,String>(5)?,"turn_id":r.get::<_,String>(6)?,"delivered_at":r.get::<_,String>(7)?,
            "text":text(&r.get::<_,String>(8)?)?,"status":"delivered"});
        if replies && let Some(message) = r.get::<_, Option<String>>(9)? {
            let body = text(&r.get::<_, String>(13)?)?;
            item["reply"] = json!({"message_id":message,"message_version":r.get::<_,i64>(10)?,
                "message_digest":r.get::<_,String>(11)?,"replied_at":r.get::<_,String>(12)?,"excerpt":compact(&body,720),
                "summary":compact(&body,180),"run_id":r.get::<_,String>(14)?,"generation":r.get::<_,i64>(15)?});
        }
        data.push(item);
    }
    Ok(ok(page(db, req, data)?))
}

pub(super) fn text(raw: &str) -> Result<String> {
    let value: Value = serde_json::from_str(raw)?;
    let payload = if value.is_array() {
        json!({"content_blocks":value})
    } else {
        value
    };
    crate::conversations::messages::text(&payload)
}

fn dependencies(db: &Connection, req: &Call, id: &str) -> Result<Reply> {
    let mut stmt=db.prepare_cached(
        "SELECT e.id,e.upstream,json_extract(t.detail_json,'$.outcome'),e.required_result,
          e.evidence_json FROM zeek_hyper_dependencies e JOIN zeek_hyper_work_items t ON t.id=e.upstream
         WHERE e.downstream=? ORDER BY t.ordinal,e.id")?;
    let mut rows = stmt.query([id])?;
    let mut data = Vec::new();
    while let Some(r) = rows.next()? {
        let evidence = r
            .get::<_, Option<String>>(4)?
            .map(|s| serde_json::from_str::<Value>(&s))
            .transpose()?;
        let mut item = json!({"id":r.get::<_,String>(0)?,"upstream_task_id":r.get::<_,String>(1)?,
          "upstream_outcome":r.get::<_,String>(2)?,"required_result":r.get::<_,String>(3)?,
          "state":evidence.as_ref().and_then(|v|v["state"].as_str()).unwrap_or("awaiting_delivery")});
        if let Some(v) = evidence
            && v["handoff"].is_object()
        {
            item["handoff"] = v["handoff"].clone();
        }
        data.push(item);
    }
    Ok(ok(page(db, req, data)?))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    match req.operation.as_str() {
        "getHyperInstructionSource" => return source(db, req),
        "listHyperTasks" => return list(db, req),
        _ => {}
    }
    let id = path(req, "task_id")?;
    let task = get(db, id)?;
    if query(req, "objective_id").is_some_and(|key| task["objective_id"] != key) {
        return Err(Error::missing());
    }
    match req.operation.as_str() {
        "getHyperTask" => {
            Ok(ok(task.clone()).version(task["version"].as_i64().ok_or_else(Error::unavailable)?))
        }
        "listHyperTaskInstructions" => instructions(db, req, id),
        "listHyperTaskDependencies" => dependencies(db, req, id),
        _ => Err(Error::missing()),
    }
}
