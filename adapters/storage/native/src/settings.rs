use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_domain::default_limits;

use crate::{Error, Reply, Result, utc_now};

mod launch;
pub use launch::{LaunchPolicy, launch};

const SCHEMA: &str = r#"
CREATE TABLE zeek_settings(
    id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL, body TEXT NOT NULL CHECK(json_valid(body))
) STRICT;
CREATE TABLE zeek_workspace_settings(
    workspace_id TEXT PRIMARY KEY REFERENCES zeek_workspaces(id), version INTEGER NOT NULL,
    body TEXT NOT NULL CHECK(json_valid(body))
) STRICT;
CREATE TABLE zeek_model_bindings(
    scope TEXT NOT NULL, model_ref TEXT NOT NULL, version INTEGER NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    binding_json TEXT NOT NULL CHECK(json_valid(binding_json)), PRIMARY KEY(scope,model_ref)
) STRICT;
"#;

pub(crate) fn initialize(conn: &Connection, origins: Vec<String>) -> Result<()> {
    conn.execute_batch(SCHEMA)?;
    let now = utc_now();
    let settings = json!({
        "id":"settings-service","version":1,"created_at":now,"updated_at":now,
        "harness_mode":"standard", "available_harness_modes":["standard","sim"],
        "default_model_ref":null, "allowed_origins":origins, "limits":default_limits(), "diagnostics":[],
        "search":{"provider":"tavily","credential_ref":null,"enabled":true},
        "memory":{"embedding_provider_ref":null,"automatic_extraction":false,"extraction_model_ref":null,
            "top_k":5,"retrieval_enabled":true},
        "exports":{"max_bytes":67108864,"gist_file_bytes":1048576,"gist_total_bytes":5242880,
            "gist_max_files":20,"preview_ttl_seconds":1800},
        "working_copies":{"max_file_bytes":67108864,"max_files":100000,"max_total_bytes":2147483648u64,
            "prepare_timeout_seconds":300,"capture_attempts":3,"max_diff_bytes":1048576,"max_diff_lines":10000,
            "exclude":[],"include":[]},
        "pipeline":{"enabled":true,"intent":"auto","intent_model_ref":null,
            "verification":{"enabled":true,"automatic":true,"max_repairs":3,"checks":[]}},
        "forks":{"preview_ttl_seconds":1800,"max_preview_messages":10000,
            "max_preview_bytes":16777216,"max_tree_sessions":1000},
        "context":{"automatic_compression":true,"summary_model_ref":null,"tool_preview_chars":2000,
            "preview_ttl_seconds":1800},
        "installations":{"max_files":10000,"max_file_bytes":8388608,"max_package_bytes":67108864,
            "max_archive_bytes":67108864,"source_timeout_seconds":120,"install_timeout_seconds":600,
            "plan_ttl_seconds":1800}
    });
    conn.execute(
        "INSERT INTO zeek_settings VALUES(1,1,?)",
        [settings.to_string()],
    )?;
    Ok(())
}

pub fn read(conn: &Connection) -> Result<Value> {
    let body: String = conn.query_row("SELECT body FROM zeek_settings WHERE id=1", [], |row| {
        row.get(0)
    })?;
    Ok(serde_json::from_str(&body)?)
}

pub fn resolve_model(
    conn: &Connection,
    workspace: Option<&str>,
    requested: Option<&str>,
) -> Result<String> {
    let global = read(conn)?;
    let workspace_choice: Option<String> = conn.query_row(
        "SELECT json_extract(body,'$.model_ref') FROM zeek_workspace_settings WHERE workspace_id=?",
        [workspace], |r| r.get(0),
    ).optional()?.flatten();
    let choice = requested
        .or(workspace_choice.as_deref())
        .or_else(|| global["default_model_ref"].as_str())
        .or_else(|| launch().fallback_model.as_deref())
        .ok_or_else(|| {
            Error::new(
                503,
                "dependency_unavailable",
                "A model must be selected before execution.",
            )
            .details(json!({"configuration_required":"model_ref"}))
        })?;
    if choice.trim().is_empty() {
        return Err(Error::invalid("A model reference cannot be empty."));
    }
    let key = crate::providers::model_index(conn, workspace, choice)?;
    let enabled = conn
        .query_row(
            "SELECT enabled FROM zeek_model_bindings WHERE model_ref=?1 AND scope IN ('',?2)
         ORDER BY scope<>'' DESC LIMIT 1",
            params![key.as_ref(), workspace],
            |r| r.get::<_, bool>(0),
        )
        .optional()?
        .unwrap_or(false);
    if !enabled {
        return Err(Error::new(
            503,
            "dependency_unavailable",
            "The selected model is unavailable.",
        )
        .details(json!({"configuration_required":"model_ref"})));
    }
    Ok(choice.into())
}

pub(crate) fn merge(value: &mut Value, patch: &Value) {
    if let (Some(destination), Some(fields)) = (value.as_object_mut(), patch.as_object()) {
        for (name, field) in fields {
            merge(destination.entry(name).or_insert(Value::Null), field);
        }
    } else {
        *value = patch.clone();
    }
}

pub(crate) fn response(conn: &Connection, running: &Value) -> Result<Reply> {
    let current = read(conn)?;
    let version = current["version"].as_i64().ok_or_else(Error::unavailable)?;
    decorate(current, version, running)
}

fn decorate(mut current: Value, version: i64, running: &Value) -> Result<Reply> {
    launch().advertise(&mut current);
    if !running.is_object() {
        return Ok(Reply::json(200, current).version(version));
    }
    let changed: Vec<_> = [
        "limits",
        "exports",
        "working_copies",
        "forks",
        "installations",
        "allowed_origins",
    ]
    .into_iter()
    .filter(|k| current[*k] != running[*k])
    .collect();
    if !changed.is_empty() {
        current["diagnostics"] = json!([{
            "code":"settings_restart_required", "severity":"info","path":null,
            "message":"Restart to apply process-level settings.","details":{"sections":changed}
        }]);
    }
    Ok(Reply::json(200, current).version(version))
}
