use super::*;
use crate::conversations::digest;

const FIELDS: &[&str] = &[
    "id",
    "kind",
    "version",
    "digest",
    "workspace_id",
    "workspace_name",
    "task_id",
    "session_id",
    "run_id",
    "generation",
];

pub(super) fn reference(report: &Value) -> Value {
    copy(report, FIELDS)
}

pub(super) fn notification_source(report: &Value) -> Value {
    let mut source = reference(report);
    if matches!(report["kind"].as_str(), Some("result" | "needs_decision")) {
        source["report_kind"] = report["kind"].clone();
    }
    source["kind"] = json!("workspace_report");
    source["label"] = json!(compact(report["summary"].as_str().unwrap_or_default(), 180));
    source
}

pub(super) fn append(
    db: &Connection,
    req: &Call,
    task: &Value,
    key: &str,
    report: &Value,
) -> Result<Value> {
    let goal = field(task, "objective_id")?;
    let work = field(task, "id")?;
    let run = field(task, "run_id")?;
    let kind = field(report, "kind")?;
    let summary = field(report, "summary")?.trim();
    let generation = task["execution"]["generation"]
        .as_i64()
        .ok_or_else(Error::unavailable)?;
    let checksum = digest(&json!([
        work,
        run,
        generation,
        kind,
        summary,
        report["workspace_purpose"]
    ]))?;
    let prior: Option<String> = db
        .prepare_cached(
            "SELECT detail_json FROM zeek_hyper_workspace_reports
        WHERE run_id=? AND generation=? AND logical_key=?",
        )?
        .query_row(params![run, generation, key], |r| r.get(0))
        .optional()?;
    if let Some(raw) = prior {
        let detail: Value = serde_json::from_str(&raw)?;
        if detail["digest"] != checksum {
            return Err(conflict("report_changed"));
        }
        return Ok(detail);
    }
    let id = new_id("report");
    let mut details = json!({"id":id,"version":1,"kind":kind,"digest":checksum,"workspace_id":task["workspace_id"],
        "workspace_name":task["workspace_name"],"task_id":work,"session_id":task["session_id"],
        "run_id":run,"generation":generation,"created_at":req.now,"summary":summary});
    if let Some(text) = report["workspace_purpose"].as_str() {
        details["workspace_purpose"] = json!(text);
    }
    db.execute(
        "INSERT INTO zeek_hyper_workspace_reports(id,objective_id,work_item_id,run_id,generation,
        kind,summary,detail_json,logical_key) VALUES(?,?,?,?,?,?,?,?,?)",
        params![
            id,
            goal,
            work,
            run,
            generation,
            kind,
            summary,
            details.to_string(),
            key
        ],
    )?;
    purpose::capture(db, &details)?;
    if kind == "needs_decision"
        && let Some(review) = handoffs::inquiry::admit(db, req, task, &details)?
    {
        details["review_id"] = json!(review);
        db.execute(
            "UPDATE zeek_hyper_workspace_reports SET detail_json=? WHERE id=?",
            params![details.to_string(), id],
        )?;
    }
    if kind != "delivery" {
        notices::publish(
            db,
            req,
            goal,
            if kind == "progress" {
                "stage"
            } else {
                "workspace_report"
            },
            &id,
            if kind == "needs_decision" {
                "pending"
            } else {
                "recorded"
            },
            &[notification_source(&details)],
        )?;
    }
    Ok(details)
}

pub fn submit(
    db: &Connection,
    req: &Call,
    lease: &execution::Lease,
    actor: &str,
    key: &str,
    input: &Value,
) -> Result<Value> {
    execution::validate_lease(db, req, lease)?;
    let task_id = field(&lease.run["execution_limit"], "work_item_id")?;
    let task = tasks::get(db, task_id)?;
    if task["management_state"] != "managed"
        || task["intent"] == "stopped"
        || task["run_id"] != lease.run_id
        || task["execution"]["generation"] != lease.generation
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_invocations WHERE id=? AND run_id=? AND generation=?
           AND parent_id IS NULL AND status='running'",
            )?
            .exists(params![actor, lease.run_id, lease.generation])?
    {
        return Err(denied());
    }
    if !matches!(
        input["kind"].as_str(),
        Some("progress" | "result" | "needs_decision")
    ) || !input.as_object().is_some_and(|o| {
        o.keys()
            .all(|k| matches!(k.as_str(), "kind" | "summary" | "workspace_purpose"))
    }) || input.get("workspace_purpose").is_some_and(|s| {
        !s.is_null()
            && !s
                .as_str()
                .is_some_and(|s| !s.trim().is_empty() && s.chars().count() <= 2048)
    }) {
        return Err(invalid("report_format"));
    }
    let report = append(db, req, &task, &format!("tool/{actor}/{key}"), input)?;
    Ok(reference(&report))
}

/// A live preview is scoped to the active execution. The report journal still
/// holds completed, superseded and decision records for the task history.
fn latest_progress(db: &Connection, req: &Call) -> Result<Reply> {
    let goal = path(req, "objective_id")?;
    let row: Option<String> = db.prepare_cached(
        "SELECT p.detail_json FROM zeek_hyper_objectives g
         JOIN zeek_hyper_work_items t ON t.objective_id=g.id AND t.management_state='managed'
            AND t.intent<>'stopped'
         JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.archived_at IS NULL AND w.deleted_at IS NULL
            AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
         JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=w.id
            AND s.deleted_at IS NULL AND s.archived_at IS NULL
         JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=s.id
            AND r.status IN ('running','waiting_input','waiting_approval','paused')
            AND json_extract(r.snapshot_json,'$.execution_limit.work_item_id')=t.id
            AND json_extract(r.snapshot_json,'$.development_id')=t.development_id
         JOIN zeek_hyper_workspace_reports p ON p.work_item_id=t.id AND p.objective_id=g.id
            AND p.run_id=r.id AND p.generation=r.generation AND p.kind='progress'
         WHERE g.id=?1 AND g.closure='open' AND g.intent<>'stopped' AND g.review_required=0
         ORDER BY p.ordinal DESC LIMIT 1",
    )?.query_row([goal], |r| r.get(0)).optional()?;
    let preview = if let Some(raw) = row {
        let report: Value = serde_json::from_str(&raw)?;
        let mut preview = reference(&report);
        preview["excerpt"] = json!(compact(field(&report, "summary")?, 180));
        preview["created_at"] = report["created_at"].clone();
        preview
    } else {
        Value::Null
    };
    Ok(ok(json!({"objective_id":goal,"report":preview})))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let detail = req.operation == "listHyperTaskReports";
    let workspace = req.parameter("workspace_id");
    let task = req.parameter("task_id").or_else(|| query(req, "task_id"));
    let goal = req
        .parameter("objective_id")
        .or_else(|| query(req, "objective_id"));
    if let Some(key) = goal {
        visible(db, key)?;
    }
    if req.operation == "getHyperLatestProgressReport" {
        return latest_progress(db, req);
    }
    if req.operation == "listHyperDeliveryOutcomes" {
        let raw: String = db
            .prepare_cached(
                "SELECT results_json FROM zeek_hyper_deliveries WHERE id=? AND objective_id=?",
            )?
            .query_row(
                [path(req, "delivery_id")?, path(req, "objective_id")?],
                |r| r.get(0),
            )
            .optional()?
            .ok_or_else(Error::missing)?;
        let mut items: Vec<Value> = serde_json::from_str(&raw)?;
        validity::visible_outcomes(db, path(req, "objective_id")?, &mut items)?;
        return Ok(ok(page(db, req, items)?));
    }
    if let Some(wid) = workspace {
        crate::conversations::current(db, "workspace", wid)?;
    }
    if let Some(key) = task {
        let record = tasks::get(db, key)?;
        if goal.is_some_and(|v| record["objective_id"] != v)
            || workspace.is_some_and(|v| record["workspace_id"] != v)
        {
            return Err(Error::missing());
        }
    }
    let mut stmt = db.prepare_cached(
        "SELECT r.detail_json,r.objective_id FROM zeek_hyper_workspace_reports r
        JOIN zeek_hyper_work_items t ON t.id=r.work_item_id
        JOIN zeek_hyper_objectives g ON g.id=t.objective_id AND g.id=r.objective_id
        JOIN zeek_hyper_conversations c ON c.id=g.conversation_id AND c.deleted_at IS NULL
        WHERE (?1 IS NULL OR t.id=?1) AND (?2 IS NULL OR g.id=?2)
          AND (?3 IS NULL OR r.id=?3) AND (?4 IS NULL OR t.workspace_id=?4)
          AND t.management_state<>'source_retired' ORDER BY r.ordinal DESC",
    )?;
    let mut rows = stmt.query(params![task, goal, query(req, "report_id"), workspace])?;
    let mut data = Vec::new();
    while let Some(row) = rows.next()? {
        let report: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        if detail {
            data.push(report);
        } else {
            let mut item = copy(
                &report,
                &[
                    "id",
                    "version",
                    "digest",
                    "task_id",
                    "workspace_id",
                    "session_id",
                    "run_id",
                    "generation",
                    "summary",
                ],
            );
            item["kind"] = json!(if report["kind"] == "delivery" {
                "delivery"
            } else {
                "report"
            });
            item["objective_id"] = json!(row.get::<_, String>(1)?);
            item["occurred_at"] = report["created_at"].clone();
            data.push(item);
        }
    }
    Ok(ok(page(db, req, data)?))
}
