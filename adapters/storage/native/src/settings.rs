use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use zeekagent_domain::default_limits;

use crate::{Call, Error, Reply, Result, emit, utc_now};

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
    let enabled = conn
        .query_row(
            "SELECT enabled FROM zeek_model_bindings WHERE model_ref=?1 AND scope IN ('',?2)
         ORDER BY scope<>'' DESC LIMIT 1",
            params![choice, workspace],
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

fn merge(value: &mut Value, patch: &Value) {
    if let (Some(destination), Some(fields)) = (value.as_object_mut(), patch.as_object()) {
        for (name, field) in fields {
            merge(destination.entry(name).or_insert(Value::Null), field);
        }
    } else {
        *value = patch.clone();
    }
}

pub fn handle(conn: &Connection, req: &Call, running: &Value) -> Result<Reply> {
    let mut current = read(conn)?;
    let mut version = current["version"].as_i64().ok_or_else(Error::unavailable)?;
    if req.operation == "patchServiceSettings" {
        if req.version != Some(version) {
            return Err(
                Error::new(412, "version_conflict", "The resource version changed.")
                    .details(json!({"expected_version":req.version,"current_version":version})),
            );
        }
        let patch = req
            .body
            .as_object()
            .filter(|p| !p.is_empty())
            .ok_or_else(|| Error::new(422, "invalid_request", "An update is required."))?;
        if patch
            .iter()
            .any(|(key, v)| v.is_null() && key != "default_model_ref")
        {
            return Err(Error::new(
                422,
                "invalid_request",
                "Unexpected null setting.",
            ));
        }
        let mut next = current.clone();
        merge(&mut next, &req.body);
        if let Some(origins) = next["allowed_origins"].as_array_mut() {
            let mut seen = std::collections::HashSet::new();
            origins.retain(|s| seen.insert(s.clone()));
        }
        if next != current {
            version += 1;
            next["version"] = json!(version);
            next["updated_at"] = json!(req.now);
            conn.execute(
                "UPDATE zeek_settings SET version=?,body=? WHERE id=1",
                params![version, next.to_string()],
            )?;
            emit(
                conn,
                req,
                "configuration.changed",
                json!({"resource_kind":"settings","resource_id":"settings-service","version":version,
                    "config_digest":format!("sha256:{}",hex::encode(Sha256::digest(serde_json::to_vec(&next)?)))
                }),
                json!({}),
            )?;
        }
        current = next;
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
