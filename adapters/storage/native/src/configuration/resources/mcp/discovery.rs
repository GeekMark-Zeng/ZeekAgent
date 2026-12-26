//! A run pins the approved tool and its effective server by content. These
//! pins carry no connection, credential material, result or startup permit.
use super::*;
use crate::{configuration, execution};
use std::sync::Arc;
use zeekagent_kernel::Lease;
use zeekagent_security::PermissionLevel;

pub(super) struct Binding {
    pub tool: Value,
    pub server: Arc<Value>,
}

fn pin(server: &Value, tool: &Value) -> Result<String> {
    digest(&json!([server, tool]))
}

pub(super) fn pinned(config: &Value, server: &Value, tool: &Value) -> Result<bool> {
    let Some(catalog) = config.get("mcp_catalog") else {
        // Earlier runs and directly bound workflows keep the ready-only path.
        return Ok(true);
    };
    Ok(catalog[field(tool, "id")?] == pin(server, tool)?)
}

pub(super) fn permits(allowed: &BTreeSet<String>, tool: &Value) -> Result<bool> {
    Ok(allowed.contains("mcp:*")
        || allowed.contains(field(tool, "id")?)
        || allowed.contains(field(tool, "qualified_name")?)
        || allowed.contains(&format!("mcp:{}/*", field(tool, "server_id")?)))
}

/// Admission considers every approved tool. For subsequent lazy discovery
/// exclude live channels, which must pass the separate startup receipt checks.
fn bindings(
    db: &Connection,
    config: &Value,
    session: Option<&str>,
    needle: Option<&str>,
) -> Result<Vec<Binding>> {
    let workspace = config["workspace_id"].as_str();
    let allowed = configuration::allowed_tools(db, config)?;
    if !allowed
        .iter()
        .any(|v| v.starts_with("mcp:") || v.starts_with("mcp_tool_"))
    {
        return Ok(vec![]);
    }
    let servers = catalog::effective(catalog::load(db, "mcp", workspace)?.values())
        .into_iter()
        .filter(|v| {
            v["enabled"] == true
                && (workspace.is_some()
                    || connections::session_server(v, &config["execution_mode"]))
        })
        .map(|v| Ok((field(&v, "id")?.to_owned(), Arc::new(v))))
        .collect::<Result<BTreeMap<_, _>>>()?;
    if servers.is_empty() {
        return Ok(vec![]);
    }
    let mut query = db.prepare_cached(
        "SELECT t.id,t.server_id,t.version,t.snapshot_json
         FROM zeek_mcp_tools t JOIN zeek_config_resources r ON t.server_id=r.id AND t.server_version=r.version
         LEFT JOIN zeek_mcp_connections c ON c.server_id=t.server_id AND c.session_id=?1
         WHERE r.kind='mcp' AND r.owner IN ('',?2) AND r.deleted=0 AND r.blocked=0 AND t.deleted=0
           AND (c.id IS NULL OR c.status IN ('disconnected','failed')) AND (?3 IS NULL OR t.id=?3)
           AND json_extract(t.snapshot_json,'$.enabled')=1 AND json_extract(t.snapshot_json,'$.catalog_approved')=1
         ORDER BY t.id"
    )?;
    let mut rows = query.query(params![session, workspace, needle])?;
    let mut tools = vec![];
    while let Some(row) = rows.next()? {
        let server_id: String = row.get(1)?;
        let Some(server) = servers.get(&server_id) else {
            continue;
        };
        let tool: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
        if tool["id"] != row.get::<_, String>(0)?
            || tool["server_id"] != server_id
            || tool["version"] != row.get::<_, i64>(2)?
            || tool["enabled"] != true
            || tool["catalog_approved"] != true
            || !tool["catalog_digest"].is_string()
            || !permits(&allowed, &tool)?
            || !pinned(config, server, &tool)?
        {
            continue;
        }
        if session.is_some()
            && server["connection"]["transport"] == "stdio"
            && server["connection"]["execution_mode"] != config["execution_mode"]
        {
            // Lazy startup never opts an isolated session into a trusted host.
            continue;
        }
        tools.push(Binding {
            server: server.clone(),
            tool,
        });
    }
    Ok(tools)
}

pub(crate) fn freeze_mcp_catalog(db: &Connection, config: &mut Value) -> Result<()> {
    let mut catalog = json!({});
    if config["permission_level"] != "workspace_readonly" {
        for binding in bindings(db, config, None, None)? {
            catalog[field(&binding.tool, "id")?] = json!(pin(&binding.server, &binding.tool)?);
        }
    }
    config["mcp_catalog"] = catalog;
    Ok(())
}

pub(super) fn disconnected(
    db: &Connection,
    lease: &Lease,
    needle: Option<&str>,
) -> Result<Vec<Binding>> {
    if lease.configuration["mcp_catalog"]
        .as_object()
        .is_none_or(|v| v.is_empty())
        || execution::live_permission(db, lease)? == PermissionLevel::WorkspaceReadonly
    {
        return Ok(vec![]);
    }
    bindings(db, &lease.configuration, Some(&lease.session_id), needle)
}
