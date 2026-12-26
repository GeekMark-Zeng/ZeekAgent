//! Translate a retained permission envelope, with explicit intersections.
//! No fallback model, session grant or new MCP endpoint is inferred.
use super::{Run, conflict, field};
use crate::{
    Call, Error, Result,
    conversations::{self, admission},
    providers,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_security::PermissionLevel;

fn refused() -> Error {
    conflict("The original owner, policy, provider or permission boundary cannot be reconstructed.")
}

/// Runs from before the harness selector used the standard execution loop.
/// Never infer that behavior from a missing current policy or a draft override.
/// The old source configuration and development stay byte-for-byte intact.
pub(crate) fn original_harness(db: &Connection, development: &str, session: &str) -> Result<Value> {
    let (count, explicit): (i64, i64) = db.prepare_cached(
        "SELECT count(*), count(json_extract(c.snapshot_json,'$.harness'))
           FROM zeek_development_executions e JOIN zeek_history_runs h ON h.run_id=e.run_id
           JOIN zeek_config_snapshots c ON c.id=h.config_id
          WHERE e.development_id=? AND h.session_id=? AND json_extract(c.snapshot_json,'$.development_id')=?"
    )?.query_row([development,session,development],|r| Ok((r.get(0)?,r.get(1)?)))?;
    if count == 0 || explicit != 0 {
        return Err(refused());
    }
    Ok(json!({"mode":"standard","source":"default","version":1}))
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

/// The original standard agent used the previous engine's prompt and tool
/// catalog. Only the adjacent, built-in replacement may translate these two
/// fields. The immutable source must match the original revision exactly.
fn replaced_builtin(db: &Connection, original: &Value, active: &Value) -> Result<bool> {
    let source = &original["source"];
    if source["scope"] != "builtin"
        || source["qualified_name"] != "builtin:zeekagent"
        || !source["scope_id"].is_null()
        || source["writable"] != false
        || !source["path"].is_null()
        || active["source"]["qualified_name"] != source["qualified_name"]
        || original["version"].as_u64().and_then(|v| v.checked_add(1)) != active["version"].as_u64()
        || conversations::digest(&original["definition"])? != source["digest"]
        || conversations::digest(&active["definition"])? != active["source"]["digest"]
    {
        return Ok(false);
    }
    let saved: Option<String> = db.prepare_cached(
        "SELECT v.snapshot_json FROM zeek_resource_versions v JOIN zeek_config_resources c ON c.id=v.id
         WHERE v.id=? AND v.version=? AND v.deleted=0 AND v.blocked=0
           AND c.kind='agent' AND c.layer='builtin' AND c.name='zeekagent' AND c.owner=''
           AND c.version=v.version+1 AND c.deleted=0 AND c.blocked=0"
    )?.query_row(params![original["id"].as_str(), original["version"].as_i64()], |r| r.get(0)).optional()?;
    let Some(saved) = saved else {
        return Ok(false);
    };
    let row: Value = serde_json::from_str(&saved)?;
    let mut expected = active["definition"].clone();
    expected["system_prompt"] = original["definition"]["system_prompt"].clone();
    expected["tools"] = original["definition"]["tools"].clone();
    Ok(row["source"] == *source
        && row["definition"] == original["definition"]
        && row["enabled"] == true
        && expected == original["definition"])
}

fn narrow(db: &Connection, session: &Value, old: &Value, config: &mut Value) -> Result<Value> {
    let permitted = &old["tool_permissions"];
    let original = &old["agent_binding"];
    let active = &config["agent_binding"];
    if original["id"] != active["id"]
        || original["source"]["scope"] != active["source"]["scope"]
        || original["source"]["scope_id"] != active["source"]["scope_id"]
        || original["definition"] != active["definition"]
            && !replaced_builtin(db, original, active)?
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
    let declared = original["definition"]["tools"]
        .as_array()
        .ok_or_else(refused)?;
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
        if declared.contains(name)
            && current.contains(name)
            && session_tools.is_none_or(|subset| subset.contains(name))
        {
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
        || !old["harness"].is_null()
            && !matches!(old["harness"]["mode"].as_str(), Some("sim" | "standard"))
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
    let permission_tools = narrow(db, &session, old, &mut config)?;
    let id = field(old, "development_id")?;
    let dev = conversations::current(db, "development", id)
        .map_err(|_| refused().details(json!({"check":"development"})))?;
    let policy = &dev["verification_policy"];
    if dev["active_run_id"] != run.id
        || dev["execution_epoch"] != old["development_epoch"]
        || dev["session_id"] != run.session
        || dev["harness"] != old["harness"]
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
    config["harness"] = if old["harness"].is_null() {
        original_harness(db, id, &run.session)?
    } else {
        old["harness"].clone()
    };
    crate::verification::configured::inherit(&mut config, old, false)?;
    config["historical_boundary"] = json!({"source":source,"allowed_tools":permission_tools,
        "permission_revision":super::super::permission_revision(db,&run.session)?});
    config["workflow_tools"] = json!([]);
    config["extraction_target"] = Value::Null;
    Ok(config)
}

/// A historical run has no execution authority. For a terminal checkpoint
/// only, a preview may compare the same still-registered physical copy.
/// The snapshot worker receives an independent read-only authorization.
pub(in crate::execution) fn preview_identity(db: &Connection, run: &Run) -> Result<Value> {
    if run.snapshot["graph_version"] == "zeek-native-v1" {
        if !run.enabled {
            return Err(refused());
        }
        return Ok(run.config["workspace_identity"].clone());
    }
    let workspace = run.workspace.as_deref().ok_or_else(refused)?;
    let copy = run.copy.as_deref().ok_or_else(refused)?;
    if !run.status.terminal() || run.config["workspace_id"] != workspace {
        return Err(refused());
    }
    let mut query=db.prepare_cached(
        "SELECT h.native_identity FROM zeek_history_runs x
           JOIN zeek_sessions s ON s.id=x.session_id AND s.workspace_id=?1 AND s.working_copy_id=?2
           JOIN zeek_workspaces w ON w.id=s.workspace_id
           JOIN zeek_history_identities h ON h.workspace_id=w.id AND h.native_identity=w.root_identity
           JOIN zeek_history_owners a ON a.table_name='zeek_sessions' AND a.identity=s.id
           JOIN zeek_history_rows v ON v.table_name=a.table_name AND v.ordinal=a.ordinal
           JOIN zeek_working_copies c ON c.id=s.working_copy_id AND c.session_id=s.id AND c.workspace_id=w.id
         WHERE x.run_id=?3 AND x.held=0 AND x.session_id=?4 AND x.source_digest=?5 AND h.status='available'
           AND json_extract(v.entity_json,'$.id')=s.id AND json_extract(v.entity_json,'$.workspace_id')=w.id
           AND json_extract(v.entity_json,'$.working_copy_id')=c.id
           AND json_extract(v.entity_json,'$.context_epoch')=s.context_epoch
           AND s.deleted_at IS NULL AND s.archived_at IS NULL AND w.deleted_at IS NULL AND w.archived_at IS NULL
           AND s.execution_mode=?6 AND s.context_epoch=?7 AND c.status='ready' AND c.capture_job_id IS NULL"
    )?;
    let identity: String = query
        .query_row(
            params![
                workspace,
                copy,
                run.id,
                run.session,
                field(&run.snapshot, "config_digest")?,
                run.config["execution_mode"].as_str(),
                run.config["context_epoch"].as_i64()
            ],
            |r| r.get(0),
        )
        .map_err(|_| refused())?;
    Ok(serde_json::from_str(&identity)?)
}

/// The new run must be independently admitted. An old actor, approval,
/// provider continuation, or permission expansion is never inherited.
pub(crate) fn restrict_replay(
    db: &Connection,
    source: &str,
    session: &str,
    frozen: &mut Value,
) -> Result<()> {
    let run = Run::load(db, source)?;
    if run.session != session || !run.status.terminal() {
        return Err(refused());
    }
    let previous = &run.config;
    if frozen.get("replay_preview_id").is_none()
        && let Some(parts) = previous.get("replay_input_parts")
    {
        frozen["replay_input_parts"] = parts.clone();
    }
    let legacy = run.snapshot["graph_version"] != "zeek-native-v1";
    crate::verification::configured::inherit(frozen, previous, !legacy)?;
    let inherited = previous.get("historical_boundary");
    if !legacy && inherited.is_none() {
        return Ok(());
    }
    let current = conversations::current(db, "session", session)?;
    if current["context_epoch"] != previous["context_epoch"]
        || current["execution_mode"] != previous["execution_mode"]
        || current["workspace_id"] != previous["workspace_id"]
        || frozen["model_ref"] != previous["model_ref"]
        || frozen["development_id"] != previous["development_id"]
        || !previous["workflow"].is_null()
        || !previous["delegation_task_id"].is_null()
        || !previous["parent_agent_binding"].is_null()
        || !previous["delegated_write_paths"].is_null()
        || previous["required_delegations"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
        || previous["mcp_tools"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
        || previous["verification_policy"]["strategy"] == "goal"
            && frozen["verification_policy"]["strategy"] != "goal"
        || run.workspace.is_some() && preview_identity(db, &run)? != frozen["workspace_identity"]
    {
        return Err(refused());
    }
    let allowed = if let Some(ceiling) = inherited {
        if previous["model_binding_digest"] != frozen["model_binding_digest"]
            || previous["model_source_id"] != frozen["model_source_id"]
            || previous["agent_binding"] != frozen["agent_binding"]
            || !ceiling["allowed_tools"].is_array()
        {
            return Err(refused());
        }
        frozen["permission_level"] =
            json!(level(&frozen["permission_level"])?.min(level(&previous["permission_level"])?));
        ceiling["allowed_tools"].clone()
    } else {
        model(db, run.workspace.as_deref(), previous)?;
        narrow(db, &current, previous, frozen)?
    };
    let expected = if legacy && previous["harness"].is_null() {
        original_harness(db, field(previous, "development_id")?, session)?
    } else {
        previous["harness"].clone()
    };
    if frozen["harness"] != expected || expected.is_null() {
        return Err(refused());
    }
    frozen["historical_boundary"] = json!({"allowed_tools":allowed,
        "permission_revision":super::super::permission_revision(db,session)?});
    frozen["workflow_tools"] = json!([]);
    frozen["extraction_target"] = Value::Null;
    Ok(())
}
