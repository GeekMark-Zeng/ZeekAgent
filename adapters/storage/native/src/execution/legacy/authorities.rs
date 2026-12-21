//! Translate a retained permission envelope, with explicit intersections.
//! No fallback model, session grant or new MCP endpoint is inferred.
use super::{Run, conflict, field};
use crate::{
    Call, Error, Result,
    conversations::{self, admission},
    providers,
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_security::PermissionLevel;

fn refused() -> Error {
    conflict("The original owner, policy, provider or permission boundary cannot be reconstructed.")
}

fn model(db: &Connection, owner: Option<&str>, old: &Value) -> Result<()> {
    let binding = &old["model_binding"];
    let expected = field(old, "model_ref")?;
    let current = providers::load_binding(db, owner, expected)
        .map_err(|_| refused().details(json!({"check":"model"})))?;
    let saved =
        zeekagent_models::ProviderDefinition::parse(&binding["provider"]).map_err(|_| refused())?;
    // Legacy workspace_id is the request context, even when resolution
    // selected a user provider. The native source owns only its own scope.
    let scope = match binding["provider_scope"].as_str() {
        Some("user") => None,
        Some("workspace") if owner.is_some() => owner,
        _ => return Err(refused()),
    };
    if binding["model_ref"] != expected
        || binding["provider_resource_id"] != current.source().id
        || binding["workspace_id"].as_str() != owner
        || scope != current.source().workspace_id.as_deref()
        || saved.as_json() != current.definition().as_json()
        || binding["provider"]["credential_ref"] != current.definition().as_json()["credential_ref"]
        || binding["profile"]["name"] != current.model().ok_or_else(refused)?.name
    {
        return Err(refused().details(json!({"check":"frozen_provider"})));
    }
    Ok(())
}

fn level(input: &Value) -> Result<PermissionLevel> {
    serde_json::from_value(input.clone()).map_err(|_| refused())
}

fn narrow(session: &Value, old: &Value, config: &mut Value) -> Result<Value> {
    let permitted = &old["tool_permissions"];
    let original = &old["agent_binding"];
    let active = &config["agent_binding"];
    if original["id"] != active["id"]
        || original["source"]["scope"] != active["source"]["scope"]
        || original["source"]["scope_id"] != active["source"]["scope_id"]
        || original["definition"] != active["definition"]
        || !permitted["parent"].is_null()
        || permitted["agent"]["permission"] != original["definition"]["permission"]
    {
        return Err(refused().details(json!({"check":"frozen_agent"})));
    }
    let mut grant = level(&session["permission_level"])?.min(level(&config["permission_level"])?);
    for value in [
        &permitted["session"]["automatic_level"],
        &permitted["session"]["max_level"],
        &permitted["agent"]["permission"],
    ] {
        grant = grant.min(level(value)?);
    }
    let allowed = permitted["agent"]["allowed_tools"]
        .as_array()
        .ok_or_else(refused)?;
    let current = active["effective_tools"].as_array().ok_or_else(refused)?;
    let session_tools = match &permitted["session"]["allowed_tools"] {
        Value::Null => None,
        Value::Array(a) => Some(a),
        _ => return Err(refused()),
    };
    let mut effective = vec![];
    for name in allowed {
        if !name.is_string() {
            return Err(refused());
        }
        if current.contains(name) && session_tools.is_none_or(|subset| subset.contains(name)) {
            effective.push(name);
        }
    }
    config["permission_level"] = json!(grant);
    Ok(json!(effective))
}

pub(super) fn rebuild(db: &Connection, req: &Call, run: &Run, source: &Value) -> Result<Value> {
    let old = &run.config;
    let session = conversations::current(db, "session", &run.session)?;
    if old["context_epoch"] != session["context_epoch"]
        || old["workspace_id"] != session["workspace_id"]
        || session["active_run_id"] != run.id
        || session["archived"] == true
        || old["execution_mode"] != session["execution_mode"]
        || !old["delegation_task_id"].is_null()
        || !old["parent_agent_binding"].is_null()
        || !old["execution_limit"].is_null()
        || !old["replay_preview_id"].is_null()
        || !old["workflow"].is_null()
        || !old["delegated_write_paths"].is_null()
        || old["required_delegations"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
        || old["mcp_tools"].as_array().is_some_and(|v| !v.is_empty())
        || !matches!(old["harness"]["mode"].as_str(), Some("sim" | "standard"))
    {
        return Err(refused().details(json!({"check":"execution_boundary"})));
    }
    model(db, run.workspace.as_deref(), old)?;
    let turn = conversations::current(db, "turn", &run.turn)?;
    if turn["status"] != "active"
        || turn["effective_run_id"] != run.id
        || turn["session_id"] != run.session
    {
        return Err(refused().details(json!({"check":"active_turn"})));
    }
    let mut call = Call::new("createTurn");
    call.epoch = req.epoch.clone();
    call.path.insert("session_id".into(), run.session.clone());
    call.body = json!({"input":turn["input"],"model_ref":old["model_ref"],"harness_mode":old["harness"]["mode"]});
    let mut prepared =
        admission::prepare(db, &call).map_err(|e| e.details(json!({"check":"turn_binding"})))?;
    let mut config = prepared["config"].take();
    let permission_tools = narrow(&session, old, &mut config)?;
    let id = field(old, "development_id")?;
    let dev = conversations::current(db, "development", id)
        .map_err(|_| refused().details(json!({"check":"development"})))?;
    let policy = &dev["verification_policy"];
    if dev["active_run_id"] != run.id
        || dev["execution_epoch"] != old["development_epoch"]
        || dev["session_id"] != run.session
        || dev["harness"]["mode"] != old["harness"]["mode"]
        || !matches!(policy["strategy"].as_str(), Some("standard" | "goal"))
        || old["verification_policy"] != *policy
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_development_executions WHERE run_id=?
           AND development_id=? AND epoch=? AND status='active'",
            )?
            .exists(params![run.id, id, dev["execution_epoch"].as_i64()])?
    {
        return Err(refused().details(json!({"check":"active_development"})));
    }
    if let Some(workspace) = &run.workspace {
        let expected = &prepared["workspace"]["identity"];
        if !db
            .prepare_cached(
                "SELECT 1 FROM zeek_history_identities h JOIN zeek_working_copies c
            ON c.workspace_id=h.workspace_id JOIN zeek_workspaces w ON w.id=h.workspace_id
           WHERE h.workspace_id=? AND h.status='available' AND h.native_identity=w.root_identity
           AND c.id=? AND c.session_id=? AND c.status='ready' AND c.capture_job_id IS NULL
           AND w.root_identity=? AND w.archived_at IS NULL AND w.deleted_at IS NULL",
            )?
            .exists(params![
                workspace,
                run.copy,
                run.session,
                expected.to_string()
            ])?
        {
            return Err(refused().details(json!({"check":"rollback_identity"})));
        }
        config["workspace_identity"] = expected.clone();
    } else if run.copy.is_some() {
        return Err(refused());
    }
    config["working_copy_id"] = json!(run.copy);
    config["development_id"] = json!(id);
    config["development_epoch"] = dev["execution_epoch"].clone();
    config["verification_policy"] = policy.clone();
    config["harness"] = old["harness"].clone();
    config["historical_boundary"] = json!({"source":source,"allowed_tools":permission_tools,
        "permission_revision":super::super::permission_revision(db,&run.session)?});
    config["workflow_tools"] = json!([]);
    config["extraction_target"] = Value::Null;
    Ok(config)
}
