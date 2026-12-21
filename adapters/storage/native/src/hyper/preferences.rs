//! Task preferences are independent from session defaults. Revalidate the
//! provider route, the current session and the immutable user mandate.
use super::*;
use zeekagent_security::PermissionLevel as Level;

pub(super) fn level(value: &Value) -> Result<Level> {
    serde_json::from_value(value.clone()).map_err(|_| invalid("permission_level"))
}

pub(super) fn original(settings: &Value, text: &str) -> Result<Level> {
    if zeekagent_coordination::requires_read_only(text) {
        return Ok(Level::WorkspaceReadonly);
    }
    if settings["permission_level"].is_null() {
        return Ok(Level::WorkspaceFull);
    }
    level(&settings["permission_level"])
}

pub(super) fn limit(item: &Value) -> Result<Level> {
    let granted = level(&item["permission_ceiling"])?;
    let requested = &item["requested_settings"]["permission_level"];
    Ok(if requested.is_null() {
        granted
    } else {
        granted.min(level(requested)?)
    })
}

pub(crate) fn effective(db: &Connection, task: &str, session: &str) -> Result<Level> {
    let meta: String = db
        .prepare_cached(
            "SELECT detail_json FROM zeek_hyper_work_items
       WHERE id=? AND session_id=? AND management_state IN('managed','detached')",
        )?
        .query_row([task, session], |r| r.get(0))
        .optional()?
        .ok_or_else(denied)?;
    limit(&serde_json::from_str(&meta)?)
}

fn ceiling(db: &Connection, item: &Value) -> Result<Level> {
    let mut authorized = level(&item["permission_ceiling"])?;
    if let Some(session) = item["session_id"].as_str() {
        let doc = crate::conversations::current(db, "session", session)?;
        authorized = authorized.min(level(&doc["permission_level"])?);
    }
    Ok(authorized)
}

pub(super) fn validate_route(
    db: &Connection,
    workspace: &str,
    old: Option<&str>,
    prefs: &Value,
) -> Result<String> {
    let name = settings::resolve_model(db, Some(workspace), prefs["model_ref"].as_str())?;
    let selected = providers::load_binding(db, Some(workspace), &name)?;
    let allowed = if let Some(current) = old {
        providers::load_binding(db, Some(workspace), current)?
            .source()
            .id
            .clone()
    } else {
        let coordinator = config::model(db)?.ok_or_else(denied)?;
        providers::load_binding(db, None, &coordinator)?
            .source()
            .id
            .clone()
    };
    if allowed != selected.source().id {
        return Err(denied().details(json!({"reason":"required_source_route_denied"})));
    }
    if let Some(effort) = prefs["reasoning_effort"].as_str() {
        let model = selected.model().ok_or_else(Error::missing)?;
        if !model.reasoning || !model.reasoning_effort_levels.iter().any(|x| x == effort) {
            return Err(invalid("unsupported_reasoning_effort"));
        }
    }
    Ok(name)
}

pub(super) fn update(db: &Connection, req: &Call, item: &Value) -> Result<Reply> {
    let id = field(item, "id")?;
    let goal = field(item, "objective_id")?;
    let body = &req.body;
    if body
        .get("expected_run_id")
        .is_some_and(|v| v != &item["run_id"])
    {
        return Err(conflict("execution_scope_changed"));
    }
    if item["intent"] == "stopped"
        || item["objective_intent"] == "stopped"
        || ["control_epoch", "objective_control_epoch"]
            .iter()
            .any(|&n| item[n] != body[n])
    {
        return Err(conflict("work_item_control_changed"));
    }
    if objectives::get(db, goal)?["review_required"] == true {
        return Err(conflict("restore_review_required"));
    }
    let mut next = item["requested_settings"].clone();
    let cap = ceiling(db, item)?;
    let before = limit(item)?.min(cap);
    let permission = match body.get("permission_level") {
        Some(v) => level(v)?,
        None => before,
    };
    if permission > cap {
        return Err(denied().details(json!({"reason":"mandate_permission_required"})));
    }
    next["permission_level"] = json!(permission);
    let edit = body.get("model_ref").is_some() || body.get("reasoning_effort").is_some();
    for k in ["model_ref", "reasoning_effort"] {
        if let Some(v) = body.get(k) {
            next[k] = v.clone();
        }
    }
    if !edit && body.get("permission_level").is_none() && body["apply_mode"] != "stop_then_restart"
    {
        return Err(invalid("empty_settings_change"));
    }
    let live_model = item["current_model_ref"].as_str();
    let changed = if edit || body["apply_mode"] == "stop_then_restart" {
        let target = validate_route(db, field(item, "workspace_id")?, live_model, &next)?;
        live_model.is_some_and(|name| name != target)
            || item["current_reasoning_effort"] != next["reasoning_effort"]
    } else {
        false
    };
    let run = item["run_id"].as_str();
    let restart = changed
        && body["apply_mode"] == "stop_then_restart"
        && run.is_some()
        && !matches!(
            item["execution"]["run_status"].as_str(),
            Some("succeeded" | "failed" | "cancelled")
        );
    if restart && (item["intent"] != "active" || item["objective_intent"] != "active") {
        return Err(conflict("work_item_control_changed"));
    }
    if item["model_change_status"].is_string() {
        return Err(conflict("restart_pending"));
    }
    let revision = req.version.ok_or_else(Error::unavailable)? + 1;
    if permission != before
        && let Some(session) = item["session_id"].as_str()
    {
        // An intervening revocation also invalidates approvals after a regrant.
        db.execute(
            "UPDATE zeek_sessions SET permission_revision=permission_revision+1 WHERE id=?",
            [session],
        )?;
    }
    db.execute("UPDATE zeek_hyper_work_items SET version=version+1,detail_json=json_set(detail_json,
        '$.settings_revision',?,'$.settings_source','work_item','$.requested_settings',json(?)) WHERE id=?",
        params![revision,next.to_string(),id])?;
    if restart && let Some(original) = run {
        db.execute(
            "UPDATE zeek_hyper_work_items SET detail_json=json_set(detail_json,
            '$.model_change_status','pending','$.restart_run_id',?) WHERE id=?",
            [original, id],
        )?;
        objectives::stop_run(db, req, original)?;
    }
    controls::changed(db, req, id, goal)?;
    Ok(ok(json!({"task_id":id,"task_title":item["outcome"],"objective_id":goal,
        "settings_revision":revision,"requested_settings":next,"run_id":run,
        "model_effect":if restart{"pending_restart"}else if edit{"next_turn"}else{"unchanged"},
        "permission_effect":if permission==before{"unchanged"}else if run.is_some(){"next_tool"}else{"next_run"}
    })).version(revision))
}
