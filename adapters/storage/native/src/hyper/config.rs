use super::*;

pub(super) fn enabled(db: &Connection) -> Result<bool> {
    Ok(db
        .prepare_cached("SELECT enabled FROM zeek_hyper_config WHERE id=1")?
        .query_row([], |row| row.get(0))?)
}

pub(super) fn model(db: &Connection) -> Result<Option<String>> {
    let explicit: Option<String> = db.query_row(
        "SELECT model_ref FROM zeek_hyper_config WHERE id=1",
        [],
        |r| r.get(0),
    )?;
    Ok(explicit.or_else(|| {
        settings::read(db)
            .ok()?
            .get("default_model_ref")?
            .as_str()
            .map(String::from)
    }))
}

pub(super) fn capacity(db: &Connection, limits: &Value) -> Result<Value> {
    let service = limits["concurrent_runs"]
        .as_i64()
        .ok_or_else(Error::unavailable)?;
    let ceiling: i64 = db.query_row(
        "SELECT ceiling FROM zeek_hyper_config WHERE id=1",
        [],
        |r| r.get(0),
    )?;
    let (total, active): (i64, i64) = db
        .prepare_cached(
            "SELECT count(*),count(w.id) FROM zeek_runs r LEFT JOIN zeek_hyper_work_items w
             ON w.run_id=r.id AND w.management_state='managed'
         WHERE r.worker_owner IS NOT NULL AND r.status IN ('running','cancelling')",
        )?
        .query_row([], |r| Ok((r.get(0)?, r.get(1)?)))?;
    let reserved: i64 = db
        .prepare_cached(
            "SELECT count(*) FROM zeek_hyper_work_items w JOIN zeek_runs r ON r.id=w.run_id
         JOIN zeek_hyper_objectives g ON g.id=w.objective_id
         WHERE w.management_state='managed' AND w.state='dispatched' AND r.status='queued'
         AND w.intent='active' AND g.intent='active' AND g.review_required=0
         AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake WHERE workspace_id=w.workspace_id AND intake='paused')",
        )?
        .query_row([], |r| r.get(0))?;
    Ok(
        json!({"service_limit":service,"managed_limit":ceiling,"foreground_active":total-active,
        "managed_executing":active,"managed_reserved":reserved,
        "available":(service-total).min(ceiling-active).saturating_sub(reserved).max(0)}),
    )
}

pub(crate) fn inspect_state(db: &Connection, req: &Call, limits: &Value) -> Result<Reply> {
    if !db.is_readonly("main")? || req.operation != "getHyperAgent" {
        return Err(denied());
    }
    state(db, req, limits, true)
}

fn state(db: &Connection, req: &Call, limits: &Value, review: bool) -> Result<Reply> {
    let (revision,on,dispatch,max,explicit):(i64,bool,bool,i64,Option<String>)=db.query_row(
        "SELECT version,enabled,dispatch_enabled,ceiling,model_ref FROM zeek_hyper_config WHERE id=1",
        [],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))?;
    let effective = model(db)?;
    let status = match &effective {
        None => "unconfigured",
        Some(name) if !review && providers::load_binding(db, None, name).is_ok() => "ready",
        _ => "unavailable",
    };
    Ok(ok(
        json!({"coordinator_id":"hyperagent","database_epoch":req.epoch,"enabled":on,
        "dispatch_enabled":dispatch && !review,"max_active_work_items":max,"capacity":capacity(db,limits)?,
        "config_revision":revision,"coordinator_model_ref":explicit,"effective_model_ref":effective,
        "model_source":if explicit.is_some(){"explicit"}else{"user_default"},"model_status":status,
        "effective_from":"next_accepted_coordination_job"}),
    )
    .version(revision))
}

fn update(db: &Connection, req: &Call) -> Result<()> {
    let (v,enabled,dispatch,ceiling,model):(i64,bool,bool,i64,Option<String>)=db.query_row(
        "SELECT version,enabled,dispatch_enabled,ceiling,model_ref FROM zeek_hyper_config WHERE id=1",
        [],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))?;
    version(req, v)?;
    let next = match req.body.get("coordinator_model_ref") {
        None => model,
        Some(Value::Null) => None,
        Some(Value::String(id)) => {
            providers::load_binding(db, None, id)?;
            Some(id.clone())
        }
        _ => return Err(invalid("coordinator_model")),
    };
    let cap = req.body["max_active_work_items"]
        .as_i64()
        .unwrap_or(ceiling);
    db.execute("UPDATE zeek_hyper_config SET enabled=?,dispatch_enabled=?,ceiling=?,model_ref=?,version=version+1 WHERE id=1",
        params![req.body["enabled"].as_bool().unwrap_or(enabled),req.body["dispatch_enabled"].as_bool().unwrap_or(dispatch),
            cap,next])?;
    event(
        db,
        req,
        "hyper.dispatch.changed",
        json!({"config_revision":v+1}),
    )
}

fn intake(db: &Connection, req: &Call) -> Result<Reply> {
    let id = path(req, "workspace_id")?;
    if !db
        .prepare_cached("SELECT 1 FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL")?
        .exists([id])?
    {
        return Err(Error::missing());
    }
    let (mut v, mut name): (i64, String) = db
        .prepare_cached("SELECT version,intake FROM zeek_hyper_intake WHERE workspace_id=?")?
        .query_row([id], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?
        .unwrap_or((1, "inherit".into()));
    if req.operation == "updateHyperWorkspacePolicy" {
        version(req, v)?;
        name = field(&req.body, "intake")?.into();
        v += 1;
        db.execute(
            "INSERT INTO zeek_hyper_intake VALUES(?,?,?) ON CONFLICT(workspace_id) DO UPDATE
            SET version=excluded.version,intake=excluded.intake",
            params![id, v, name],
        )?;
        event(
            db,
            req,
            "hyper.dispatch.changed",
            json!({"workspace_id":id,"version":v}),
        )?;
    }
    Ok(
        ok(json!({"workspace_id":id,"database_epoch":req.epoch,"intake":name,"version":v}))
            .version(v),
    )
}
fn preferences(db: &Connection, req: &Call) -> Result<Reply> {
    let raw: String = db.query_row(
        "SELECT preferences FROM zeek_hyper_config WHERE id=1",
        [],
        |r| r.get(0),
    )?;
    let mut doc: Value = serde_json::from_str(&raw)?;
    let mut v = doc["version"].as_i64().ok_or_else(Error::unavailable)?;
    if req.operation == "updateHyperNotificationPreferences" {
        version(req, v)?;
        v += 1;
        doc["version"] = json!(v);
        for key in ["stage_badge", "progress_in_conversation"] {
            if let Some(flag) = req.body[key].as_bool() {
                doc[key] = json!(flag);
            }
        }
        db.execute(
            "UPDATE zeek_hyper_config SET preferences=? WHERE id=1",
            [doc.to_string()],
        )?;
        event(
            db,
            req,
            "hyper.dispatch.changed",
            json!({"preferences_revision":v}),
        )?;
    }
    doc["database_epoch"] = json!(req.epoch);
    Ok(ok(doc).version(v))
}

pub(super) fn handle(db: &Connection, req: &Call, limits: &Value) -> Result<Reply> {
    match req.operation.as_str() {
        "getHyperAgent" => state(db, req, limits, false),
        "updateHyperAgent" => {
            update(db, req)?;
            state(db, req, limits, false)
        }
        "getHyperWorkspacePolicy" | "updateHyperWorkspacePolicy" => intake(db, req),
        "getHyperNotificationPreferences" | "updateHyperNotificationPreferences" => {
            preferences(db, req)
        }
        _ => Err(Error::missing()),
    }
}
