use rusqlite::{Connection, params};
use serde_json::Value;

use super::{
    checked_version, configuration, conflict, current, fields, invalid, jobs, nonempty, parameter,
    versioned, workspaces,
};
use crate::{Call, Reply, Result, new_id};

pub(super) fn permission(value: Option<&Value>) -> Result<&str> {
    match value {
        None => Ok("workspace_full"),
        Some(raw) => raw
            .as_str()
            .filter(|name| matches!(*name, "full" | "workspace_full" | "workspace_readonly"))
            .ok_or_else(|| invalid("Unknown workspace permission level.")),
    }
}

fn optional_text(value: Option<&Value>) -> Result<Option<&str>> {
    match value {
        None | Some(Value::Null) => Ok(None),
        Some(value) => value
            .as_str()
            .map(Some)
            .ok_or_else(|| invalid("Expected text or null.")),
    }
}

pub(super) fn insert(conn: &Connection, req: &Call, title: &str) -> Result<Value> {
    let id = new_id("session");
    let workspace = optional_text(req.body.get("workspace_id"))?;
    let mode = nonempty(&req.body, "execution_mode")?;
    if !matches!(mode, "trusted_local" | "isolated") {
        return Err(invalid("Unknown execution mode."));
    }
    let model = optional_text(req.body.get("model_ref"))?;
    let effort = optional_text(req.body.get("reasoning_effort"))?;
    let level = permission(req.body.get("permission_level"))?;
    conn.execute(
        "INSERT INTO zeek_sessions(id,version,created_at,updated_at,workspace_id,title,model_ref,
         reasoning_effort,permission_level,execution_mode) VALUES(?1,1,?2,?2,?3,?4,?5,?6,?7,?8)",
        params![id, req.now, workspace, title, model, effort, level, mode],
    )?;
    if let Some(workspace) = workspace {
        let binding = jobs::allocate_copy(conn, req, &id, workspace)?;
        conn.execute(
            "UPDATE zeek_sessions SET working_copy_id=? WHERE id=?",
            params![binding, id],
        )?;
    }
    let session = current(conn, "session", &id)?;
    configuration(conn, req, "session", &session)?;
    Ok(session)
}

pub(super) fn prepare_patch(conn: &Connection, req: &Call) -> Result<Value> {
    let Some(value) = req.body.get("workspace_id") else {
        return Ok(Value::Null);
    };
    let workspace = value
        .as_str()
        .ok_or_else(|| invalid("A workspace binding cannot be cleared."))?;
    let session = current(conn, "session", parameter(req, "session_id")?)?;
    if !session["workspace_id"].is_null() {
        return Ok(Value::Null);
    }
    workspaces::probe(conn, workspace, true)
}

fn check_new_binding(conn: &Connection, req: &Call, before: &Value, workspace: &str) -> Result<()> {
    if !before["workspace_id"].is_null() || !before["working_copy_id"].is_null() {
        return Err(conflict(
            "A session's existing workspace cannot be changed. Start a new session instead.",
        ));
    }
    if before["archived"] == true || req.body["archived"] == true {
        return Err(conflict(
            "Restore the session before selecting a workspace.",
        ));
    }
    let id = nonempty(before, "id")?;
    let blocked: bool = conn.query_row(
        "SELECT EXISTS(SELECT 1 FROM zeek_runs WHERE session_id=?1
            AND status NOT IN ('succeeded','failed','cancelled'))
            OR EXISTS(SELECT 1 FROM zeek_jobs WHERE json_extract(payload_json,'$.session_id')=?1
            AND status NOT IN ('succeeded','failed','cancelled'))",
        [id],
        |r| r.get(0),
    )?;
    if blocked || !before["active_run_id"].is_null() {
        return Err(conflict(
            "Settle active work and uncertain effects before selecting a workspace.",
        ));
    }
    workspaces::check_probe(conn, workspace, &req.prepared, true)
}

pub(super) fn patch(conn: &Connection, req: &Call) -> Result<Reply> {
    let body = fields(
        &req.body,
        &[
            "workspace_id",
            "title",
            "model_ref",
            "reasoning_effort",
            "permission_level",
            "archived",
        ],
    )?;
    let id = parameter(req, "session_id")?;
    let before = current(conn, "session", id)?;
    let version = checked_version(req, &before)?;
    let field = |key: &str| body.get(key).or_else(|| before.get(key));
    let title = field("title")
        .and_then(Value::as_str)
        .ok_or_else(|| invalid("A title must be text."))?;
    let model = optional_text(field("model_ref"))?;
    let effort = optional_text(field("reasoning_effort"))?;
    let level = permission(field("permission_level"))?;
    let archived = field("archived")
        .and_then(Value::as_bool)
        .ok_or_else(|| invalid("Invalid archive flag."))?;
    let mut workspace = before["workspace_id"].as_str();
    let mut binding = before["working_copy_id"].as_str().map(String::from);
    if body.contains_key("workspace_id") {
        let target = nonempty(&req.body, "workspace_id")?;
        if req.body["archived"] == true {
            return Err(conflict(
                "Restore the session before selecting a workspace.",
            ));
        }
        if workspace != Some(target) {
            check_new_binding(conn, req, &before, target)?;
            workspace = Some(target);
            binding = Some(jobs::allocate_copy(conn, req, id, target)?);
        }
    }
    if body.contains_key("title") {
        // A delayed title-generator response cannot overwrite an explicit rename.
        conn.execute(
            "UPDATE zeek_jobs SET payload_json=json_set(payload_json,'$.user_renamed',json('true'))
             WHERE kind='session_title' AND json_extract(payload_json,'$.session_id')=?",
            [id],
        )?;
    }
    let affected=conn.execute(
        "UPDATE zeek_sessions SET version=version+1,updated_at=?1,title=?2,model_ref=?3,reasoning_effort=?4,
         permission_level=?5,archived_at=iif(?6,?1,NULL),workspace_id=?7,working_copy_id=?8
         WHERE id=?9 AND version=?10 AND deleted_at IS NULL",
        params![req.now,title,model,effort,level,archived,workspace,binding,id,version]
    )?;
    if affected != 1 {
        return Err(conflict("The session changed while applying this edit."));
    }
    let session = current(conn, "session", id)?;
    configuration(conn, req, "session", &session)?;
    versioned(session)
}
