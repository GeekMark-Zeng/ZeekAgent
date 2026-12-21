//! Versioned user controls act on a single assignment. Pausing holds dispatch
//! and publication, while detaching leaves an already issued local scope intact.
use super::*;

fn number(doc: &Value, key: &str) -> Result<i64> {
    doc[key].as_i64().ok_or_else(Error::unavailable)
}

pub(super) fn changed(db: &Connection, req: &Call, id: &str, goal: &str) -> Result<Value> {
    let item = tasks::get(db, id)?;
    event(
        db,
        req,
        "hyper.task.changed",
        json!({"objective_id":goal,"task_id":id,
        "state":item["state"],"source_version":item["version"]}),
    )?;
    objectives::changed(db, req, goal)?;
    Ok(item)
}

fn priority(db: &Connection, req: &Call, item: &Value) -> Result<Reply> {
    let id = field(item, "id")?;
    let goal = field(item, "objective_id")?;
    let next = field(&req.body, "priority")?;
    if item["intent"] == "stopped" {
        return Err(conflict("task_stopped"));
    }
    if item["priority"] != next {
        db.execute(
            "UPDATE zeek_hyper_work_items SET priority=?,version=version+1 WHERE id=?",
            [next, id],
        )?;
        changed(db, req, id, goal)?;
    }
    let rev = number(item, "version")? + i64::from(item["priority"] != next);
    Ok(ok(json!({"objective_id":goal,"task_id":id,"priority":next,"version":rev})).version(rev))
}

fn control(db: &Connection, req: &Call, mut item: Value) -> Result<Reply> {
    let (next, detach) = match req.operation.as_str() {
        "pauseHyperTask" => ("paused", false),
        "resumeHyperTask" => ("active", false),
        "stopHyperTask" => ("stopped", false),
        "detachHyperTask" => (field(&item, "intent")?, true),
        _ => return Err(Error::missing()),
    };
    let id = path(req, "task_id")?;
    let goal = field(&item, "objective_id")?.to_owned();
    if (detach || next != "stopped")
        && (item["intent"] == "stopped" || item["objective_intent"] == "stopped")
    {
        return Err(conflict("task_stopped"));
    }
    if (detach || next != "stopped") && objectives::get(db, &goal)?["review_required"] == true {
        return Err(conflict("restore_review_required"));
    }
    if !detach && next == "active" && !config::enabled(db)? {
        return Err(conflict("coordination_disabled"));
    }
    if (detach && item["management_state"] != "detached") || item["intent"] != next {
        if detach && let Some(run) = item["run_id"].as_str() {
            let (r,c):(String,String)=db.query_row("SELECT r.snapshot_json,c.snapshot_json FROM zeek_runs r
                JOIN zeek_config_snapshots c ON r.config_snapshot_id=c.id WHERE r.id=? AND r.session_id=?",
                params![run,item["session_id"].as_str()],|r|Ok((r.get(0)?,r.get(1)?)))?;
            dispatch::validate_mandate(db, &serde_json::from_str(&r)?, &serde_json::from_str(&c)?)?;
        }
        if next == "stopped"
            && let Some(run) = item["run_id"].as_str()
        {
            objectives::stop_run(db, req, run)?;
        }
        // Keep the actual run identity and task state for in-flight workers.
        // For parked tickets restore their previous dispatch state on resume.
        let new_state = if detach {
            "detached"
        } else if next == "stopped" {
            "stopped"
        } else if item["run_id"].is_string() {
            field(&item, "state")?
        } else if next == "paused" {
            "paused"
        } else {
            ""
        };
        db.execute(
            "UPDATE zeek_hyper_work_items SET intent=?1,management_state=?2,version=version+1,
              state=CASE WHEN ?3<>'' THEN ?3
                WHEN EXISTS(SELECT 1 FROM zeek_hyper_dependencies WHERE downstream=?4 AND evidence_json IS NULL)
                     THEN 'waiting_dependency'
                WHEN json_extract(detail_json,'$.parked')='waiting_dependency' THEN 'ready'
                ELSE coalesce(json_extract(detail_json,'$.parked'),'ready') END,
              detail_json=json_set(detail_json,'$.control_epoch',?5,'$.parked',iif(?3='paused',state,NULL))
             WHERE id=?4",
            params![next,if detach{"detached"}else{"managed"},new_state,id,number(&item,"control_epoch")?+1])?;
        if detach || next == "stopped" {
            if let Some(run) = item["run_id"].as_str() {
                handoffs::revoke_run(db, req, run)?;
            }
            db.execute("UPDATE zeek_hyper_work_items SET detail_json=json_remove(detail_json,'$.model_change_status',
                  '$.restart_run_id') WHERE id=?",[id])?;
            if detach && let Some(run) = item["run_id"].as_str() {
                db.execute(
                    "INSERT INTO zeek_detached_executions(run_id,task_id,source_run_id)
                  VALUES(?1,?2,?1)",
                    [run, id],
                )?;
            }
        }
        if !detach && next == "active" {
            delivery::complete(db, req, &goal)?;
        }
        item = changed(db, req, id, &goal)?;
    }
    let mut out = copy(
        &item,
        &[
            "objective_id",
            "intent",
            "management_state",
            "version",
            "control_epoch",
        ],
    );
    out["task_id"] = json!(id);
    Ok(Reply::json(202, out).version(number(&item, "version")?))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let item = tasks::get(db, path(req, "task_id")?)?;
    let edit = req.operation == "updateHyperTaskExecutionSettings";
    version(
        req,
        number(&item, if edit { "settings_revision" } else { "version" })?,
    )?;
    if item["management_state"] != "managed"
        && !(req.operation == "detachHyperTask" && item["management_state"] == "detached")
    {
        return Err(conflict("task_no_longer_managed"));
    }
    if req.body["session_id"].is_string() != req.body["run_id"].is_string() {
        return Err(conflict("execution_scope_changed"));
    }
    for k in ["objective_id", "session_id", "run_id"] {
        if req
            .body
            .get(k)
            .is_some_and(|v| !v.is_null() && v != &item[k])
        {
            return Err(conflict("execution_scope_changed"));
        }
    }
    match req.operation.as_str() {
        "setHyperTaskPriority" => priority(db, req, &item),
        "updateHyperTaskExecutionSettings" => preferences::update(db, req, &item),
        _ => control(db, req, item),
    }
}
