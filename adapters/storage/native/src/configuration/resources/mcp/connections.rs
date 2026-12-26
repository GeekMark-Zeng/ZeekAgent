use super::*;
use crate::{conversations, emit, execution, new_id};

pub(super) fn version(row: &Value) -> Result<i64> {
    row["version"]
        .as_i64()
        .filter(|v| *v > 0)
        .ok_or_else(conflict)
}

pub(super) fn expected(req: &Call, row: &Value) -> Result<()> {
    if req.version != Some(version(row)?) {
        return Err(Error::new(
            412,
            "version_conflict",
            "Refresh the MCP resource before modifying it.",
        ));
    }
    Ok(())
}

pub(super) fn next(req: &Call, item: &mut Value) -> Result<()> {
    item["version"] = json!(version(item)?.checked_add(1).ok_or_else(conflict)?);
    item["updated_at"] = json!(req.now);
    Ok(())
}

pub(super) fn session_workspace(
    db: &Connection,
    session: &str,
    writable: bool,
) -> Result<Option<String>> {
    conversations::require_session(db, session, writable)?;
    Ok(db.query_row(
        "SELECT workspace_id FROM zeek_sessions WHERE id=?",
        [session],
        |r| r.get(0),
    )?)
}

pub(super) fn session_remote(server: &Value) -> bool {
    server["source"]["scope"] == managed(None)
        && server["source"]["scope_id"].is_null()
        && matches!(
            server["connection"]["transport"].as_str(),
            Some("streamable_http" | "sse")
        )
}

pub(super) fn session_server(server: &Value, mode: &Value) -> bool {
    session_remote(server)
        || mode == "isolated"
            && server["source"]["scope"] == managed(None)
            && server["source"]["scope_id"].is_null()
            && container::required(&server["connection"], None)
}

pub(super) fn context(
    db: &Connection,
    server: &Value,
    session: &str,
    context: &Value,
) -> Result<Value> {
    let workspace = session_workspace(db, session, true)?;
    let (mode, copy, access): (String, Option<String>, String) = db.query_row(
        "SELECT execution_mode,working_copy_id,permission_level FROM zeek_sessions WHERE id=?",
        [session],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
    )?;
    let config = &server["connection"];
    let linux = container::required(config, workspace.as_deref());
    let session_image = linux
        && server["source"]["scope"] == managed(None)
        && server["source"]["scope_id"].is_null();
    if active(db, workspace.as_deref(), field(server, "id")?)? != *server
        || workspace.is_none()
            && (!session_remote(server) && !session_image
                || copy.is_some()
                || context["trusted_host_mcp"] == true)
        || context["mode"] != mode
        || !context["environment_id"].is_null()
        || !context["working_copy_id"].is_null() && context["working_copy_id"] != json!(copy)
        || context.as_object().is_none_or(|obj| {
            obj.keys().any(|k| {
                !matches!(
                    k.as_str(),
                    "mode" | "working_copy_id" | "environment_id" | "trusted_host_mcp"
                )
            })
        })
    {
        return Err(forbidden());
    }
    if config["transport"] == "stdio" {
        let explicit_host = mode == "isolated"
            && config["execution_mode"] == "trusted_local"
            && context["trusted_host_mcp"] == true
            && config["trusted_host"] == true;
        if workspace.is_none() && !session_image
            || config["execution_mode"] != mode && !explicit_host
            || linux && context["trusted_host_mcp"] == true
            || access == "workspace_readonly" && config["workspace_access"] == "workspace_full"
        {
            return Err(forbidden());
        }
        if linux {
            container::cwd(config)?;
        }
    }
    Ok(
        json!({"mode":mode,"environment_id":null,"working_copy_id":copy,
        "trusted_host_mcp":context["trusted_host_mcp"].as_bool().unwrap_or(false)}),
    )
}

pub(super) fn get(db: &Connection, server: &str, session: &str) -> Result<Option<Value>> {
    let raw: Option<String> = db
        .query_row(
            "SELECT snapshot_json FROM zeek_mcp_connections WHERE server_id=? AND session_id=?",
            params![server, session],
            |r| r.get(0),
        )
        .optional()?;
    let value: Option<Value> = raw.map(|s| serde_json::from_str(&s)).transpose()?;
    if value
        .as_ref()
        .is_some_and(|v| v["server_id"] != server || v["session_id"] != session)
    {
        return Err(conflict());
    }
    Ok(value)
}

pub(super) fn save(
    db: &Connection,
    req: &Call,
    server_version: i64,
    row: &Value,
    catalog_digest: Option<&str>,
) -> Result<()> {
    let updated=db.execute("INSERT INTO zeek_mcp_connections(id,version,server_id,server_version,
        session_id,status,job_id,catalog_digest,snapshot_json)
        VALUES(?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET version=excluded.version,server_version=excluded.server_version,
        status=excluded.status,job_id=excluded.job_id,catalog_digest=excluded.catalog_digest,
        snapshot_json=excluded.snapshot_json
        WHERE zeek_mcp_connections.version+1=excluded.version
         AND zeek_mcp_connections.server_id=excluded.server_id AND zeek_mcp_connections.session_id=excluded.session_id",
        params![field(row,"id")?,version(row)?,field(row,"server_id")?,server_version,field(row,"session_id")?,
            field(row,"status")?,row["job_id"].as_str(),catalog_digest,row.to_string()])?;
    if updated != 1 {
        return Err(conflict());
    }
    let issues = if row["last_error"].is_null() {
        json!([])
    } else {
        json!([row["last_error"]])
    };
    emit(
        db,
        req,
        "mcp.status",
        json!({"server_id":row["server_id"],"connection_id":row["id"],
        "version":row["version"],"status":row["status"],"diagnostics":issues}),
        json!({"session_id":row["session_id"],"job_id":row["job_id"]}),
    )?;
    Ok(())
}

pub(in crate::configuration::resources) fn server_changed(
    db: &Connection,
    req: &Call,
    row: &Entry,
) -> Result<()> {
    oauth::changed(db, req, row)?;
    let mut query=db.prepare_cached("SELECT c.snapshot_json,j.status FROM zeek_mcp_connections c
        LEFT JOIN zeek_jobs j ON j.id=c.job_id WHERE c.server_id=? AND
        (c.status NOT IN ('disconnected','failed') OR j.status NOT IN ('succeeded','failed','cancelled'))")?;
    let rows = query
        .query_map([row.id()], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, Option<String>>(1)?))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    if req.operation == "deleteMcpServer" && !rows.is_empty() {
        return Err(Error::new(
            409,
            "dependency_conflict",
            "Close active connections before deleting the MCP server.",
        ));
    }
    for (data, status) in rows {
        let mut value: Value = serde_json::from_str(&data)?;
        if matches!(status.as_deref(), Some("queued" | "waiting_approval")) {
            execution::cancel_connection_job(
                db,
                req,
                field(&value, "session_id")?,
                field(&value, "id")?,
            )?;
        }
        next(req, &mut value)?;
        value["status"] = json!("disconnected");
        value["protocol_version"] = Value::Null;
        value["last_error"] = Value::Null;
        save(db, req, row.version(), &value, None)?;
    }
    Ok(())
}

fn reuse(
    db: &Connection,
    row: &Value,
    revision: i64,
    context: &Value,
    container: &Value,
) -> Result<bool> {
    let (current, status, prior): (i64, Option<String>, Option<String>) = db.query_row(
        "SELECT c.server_version,j.status,json_extract(j.payload_json,'$.container')
            FROM zeek_mcp_connections c LEFT JOIN zeek_jobs j ON c.job_id=j.id
            WHERE c.id=?",
        [field(row, "id")?],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
    )?;
    if status.as_deref() == Some("recovery_required") {
        return Err(Error::new(
            409,
            "operation_result_unknown",
            "Reconcile the previous MCP startup before requesting another connection.",
        ));
    }
    if status.as_deref() == Some("cancelling") {
        return Err(Error::outstanding());
    }
    if matches!(
        status.as_deref(),
        Some("queued" | "running" | "waiting_approval")
    ) || matches!(
        row["status"].as_str(),
        Some("connecting" | "ready" | "idle" | "closing")
    ) {
        let previous: Value = prior
            .map(|s| serde_json::from_str(&s))
            .transpose()?
            .unwrap_or_default();
        let mut expected = context.clone();
        if container.is_object() {
            expected["environment_id"] = row["execution_context"]["environment_id"].clone();
        }
        if current != revision || row["execution_context"] != expected || previous != *container {
            return Err(conflict());
        }
        return Ok(true);
    }
    Ok(false)
}

pub(super) fn create(db: &Connection, req: &Call, server: &Value) -> Result<Reply> {
    let session = field(&req.body, "session_id")?;
    let row = request(
        db,
        req,
        server,
        session,
        &req.body["execution_context"],
        &req.prepared["mcp_sandbox"],
    )?;
    let id = field(server, "id")?;
    let v = version(&row)?;
    Ok(Reply::json(201, row).version(v).location(format!(
        "/api/v1/mcp-servers/{id}/connections?session_id={session}"
    )))
}

pub(super) fn request(
    db: &Connection,
    req: &Call,
    server: &Value,
    session: &str,
    execution_context: &Value,
    source: &Value,
) -> Result<Value> {
    let mut ctx = context(db, server, session, execution_context)?;
    let workspace = session_workspace(db, session, true)?;
    let isolated = container::admit(db, server, session, workspace.as_deref(), &ctx, source)?;
    let id = field(server, "id")?;
    let previous = get(db, id, session)?;
    let mut row = if let Some(mut row) = previous {
        if reuse(db, &row, version(server)?, &ctx, &isolated)? {
            return Ok(row);
        }
        execution::cancel_connection_job(db, req, session, field(&row, "id")?)?;
        next(req, &mut row)?;
        row
    } else {
        json!({"id":new_id("mcp_connection"),"version":1,"server_id":id,"session_id":session,
            "created_at":req.now,"updated_at":req.now})
    };
    let seconds = if req.prepared["service_limits"].is_null() {
        crate::settings::read(db)?["limits"]["tool_timeout_seconds"].as_u64()
    } else {
        req.prepared["service_limits"]["tool_timeout_seconds"].as_u64()
    }
    .filter(|s| *s > 0)
    .ok_or_else(conflict)?;
    if isolated.is_object() {
        ctx["environment_id"] = json!(new_id("zeek-mcp-env"));
    }
    let job = execution::enqueue_job(
        db,
        req,
        "mcp_connection",
        json!({"connection_id":row["id"],"server":server,"execution_context":ctx,
            "workspace_id":workspace,"session_id":session,"container":isolated,
            "credential_id":oauth::credential_id(db,server)?,
            "timeout_seconds":seconds,"credential_revision":runtime::credential(db,server)?.map(|v|v.revision()),
            "permission_revision":execution::permission_revision(db,session)?}),
        "restart",
        None,
    )?;
    row["execution_context"] = ctx;
    row["status"] = json!("disconnected");
    row["job_id"] = job["job_id"].clone();
    row["protocol_version"] = Value::Null;
    row["last_error"] = Value::Null;
    validation::check("McpConnection", &row)?;
    save(db, req, version(server)?, &row, None)?;
    Ok(row)
}

pub(super) fn close(db: &Connection, req: &Call, server: &Value) -> Result<Reply> {
    let session = req.query.get("session_id").ok_or_else(Error::missing)?;
    session_workspace(db, session, false)?;
    let id = field(server, "id")?;
    let mut row = get(db, id, session)?.ok_or_else(Error::missing)?;
    expected(req, &row)?;
    execution::cancel_connection_job(db, req, session, field(&row, "id")?)?;
    next(req, &mut row)?;
    row["status"] = if matches!(row["status"].as_str(), Some("ready" | "idle" | "closing")) {
        json!("closing")
    } else {
        json!("disconnected")
    };
    row["last_error"] = Value::Null;
    row["protocol_version"] = Value::Null;
    save(db, req, version(server)?, &row, None)?;
    Ok(Reply::empty(204))
}

pub(crate) fn request_close_session(db: &Connection, req: &Call, session: &str) -> Result<()> {
    if db.is_autocommit() {
        return Err(conflict());
    }
    let entries = db
        .prepare_cached(
            "SELECT snapshot_json,server_version FROM zeek_mcp_connections
        WHERE session_id=? AND status IN ('ready','idle','connecting')",
        )?
        .query_map([session], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (raw, revision) in entries {
        let mut row: Value = serde_json::from_str(&raw)?;
        next(req, &mut row)?;
        row["status"] = json!("closing");
        save(db, req, revision, &row, None)?;
    }
    Ok(())
}
