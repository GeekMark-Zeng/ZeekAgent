//! Record stable tool identities, while approval always covers the current
//! complete catalog and the corresponding configured server version.
use super::*;
use crate::{conversations::pages::Page, emit};
use connections::{expected, version};

pub(super) fn page(db: &Connection, req: &Call, server: &Value) -> Result<Reply> {
    let session = req.query.get("session_id").map(String::as_str);
    let id = field(server, "id")?;
    let tools = req.operation == "listMcpTools";
    let relation = if tools {
        if let Some(session) = session {
            let owner = connections::session_workspace(db, session, false)?;
            if active(db, owner.as_deref(), id)? != *server {
                return Err(forbidden());
            }
            let connection = connections::get(db, id, session)?.ok_or_else(Error::missing)?;
            if connection["status"] != "ready" {
                return Err(conflict());
            }
        }
        Some(version(server)?.to_string())
    } else {
        if let Some(session) = session {
            connections::session_workspace(db, session, false)?;
        }
        session.map(str::to_owned)
    };
    let kind = if tools { "mcp_tool" } else { "mcp_connection" };
    let page = Page::start(db, req, json!([kind, id, session, relation]))?;
    let mut q=db.prepare_cached("SELECT c.id,c.position,c.body FROM zeek_catalog_versions c
        WHERE kind=?1 AND owner=?2 AND (?3 IS NULL OR relation=?3) AND revision<=?4
        AND (superseded IS NULL OR superseded>?4) AND deleted=0 AND (position,id)>(?5,?6)
        AND (?1='mcp_tool' OR EXISTS(SELECT 1 FROM zeek_sessions s LEFT JOIN zeek_workspaces w
            ON w.id=s.workspace_id WHERE s.id=c.relation AND s.deleted_at IS NULL AND w.deleted_at IS NULL))
        ORDER BY position,id LIMIT ?7")?;
    let mut source = q.query(params![
        kind,
        id,
        relation,
        page.catalog(),
        page.position,
        page.key,
        page.limit() + 1
    ])?;
    let mut values = vec![];
    let mut cursor = None;
    while let Some(row) = source.next()? {
        if values.len() == page.limit() {
            return page.finish(db, values, cursor);
        }
        let key: String = row.get(0)?;
        let value: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        if value["server_id"] != id
            || value["id"] != key
            || !tools && session.is_some() && value["session_id"] != json!(session)
        {
            return Err(conflict());
        }
        cursor = Some((row.get(1)?, key));
        values.push(value)
    }
    page.finish(db, values, None)
}

fn save(db: &Connection, server_version: i64, tool: &Value, deleted: bool) -> Result<()> {
    let changed=db.execute("INSERT INTO zeek_mcp_tools(id,version,server_id,server_version,name,deleted,snapshot_json)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,
        server_version=excluded.server_version,deleted=excluded.deleted,snapshot_json=excluded.snapshot_json
        WHERE zeek_mcp_tools.server_id=excluded.server_id AND zeek_mcp_tools.name=excluded.name
            AND zeek_mcp_tools.version+1=excluded.version",
        params![field(tool,"id")?,version(tool)?,field(tool,"server_id")?,server_version,field(tool,"name")?,
            deleted,tool.to_string()])?;
    if changed != 1 {
        return Err(conflict());
    }
    Ok(())
}

pub(super) fn patch(db: &Connection, req: &Call, server: &Value) -> Result<Reply> {
    let id = req.parameter("tool_id").ok_or_else(Error::missing)?;
    let raw: String = db
        .query_row(
            "SELECT snapshot_json FROM zeek_mcp_tools
        WHERE id=? AND server_id=? AND server_version=? AND deleted=0",
            params![id, field(server, "id")?, version(server)?],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    let mut item: Value = serde_json::from_str(&raw)?;
    expected(req, &item)?;
    let enabled = req.body["enabled"].as_bool().ok_or_else(conflict)?;
    if item["id"] != id
        || item["server_id"] != server["id"]
        || enabled
            && (server["enabled"] != true || item["catalog_digest"] != req.body["catalog_digest"])
    {
        return Err(conflict());
    }
    connections::next(req, &mut item)?;
    item["enabled"] = json!(enabled);
    item["catalog_approved"] = json!(enabled || item["catalog_approved"] == true);
    save(db, version(server)?, &item, false)?;
    let next = version(&item)?;
    emit(
        db,
        req,
        "mcp.status",
        json!({"server_id":item["server_id"],"tool_id":id,"version":next,
        "status":if enabled{"enabled"}else{"disabled"},"diagnostics":[]}),
        json!({}),
    )?;
    Ok(Reply::json(200, item).version(next))
}

pub(super) fn publish(
    db: &Connection,
    req: &Call,
    server: &Value,
    tools: &[Value],
    digest: &str,
) -> Result<()> {
    let id = field(server, "id")?;
    let revision = version(server)?;
    let mut existing = BTreeMap::new();
    let mut query = db.prepare_cached(
        "SELECT name,server_version,deleted,snapshot_json FROM zeek_mcp_tools
        WHERE server_id=? ORDER BY name",
    )?;
    let mut rows = query.query([id])?;
    while let Some(row) = rows.next()? {
        let key: String = row.get(0)?;
        let prior: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
        if prior["name"] != key || prior["server_id"] != id {
            return Err(conflict());
        }
        existing.insert(key, (row.get::<_, i64>(1)?, row.get::<_, bool>(2)?, prior));
    }
    drop(rows);
    for definition in tools {
        let name = field(definition, "name")?;
        let mut row = if let Some((source, deleted, mut old)) = existing.remove(name) {
            if source == revision && !deleted && old["catalog_digest"] == digest {
                continue;
            }
            connections::next(req, &mut old)?;
            old
        } else {
            let hash = super::super::digest(&json!({"server":id,"name":name}))?;
            json!({"id":format!("mcp_tool_{}",&hash[7..39]),"version":1,"created_at":req.now,"updated_at":req.now,
                "server_id":id,"name":name,"qualified_name":format!("mcp:{id}/{name}")})
        };
        row["catalog_digest"] = json!(digest);
        row["input_schema"] = definition["input_schema"].clone();
        row["output_schema"] = definition["output_schema"].clone();
        row["description"] = definition["description"].clone();
        row["annotations"] = definition["annotations"].clone();
        row["enabled"] = json!(false);
        row["catalog_approved"] = json!(false);
        validation::check("McpTool", &row)?;
        save(db, revision, &row, false)?;
    }
    for (_, deleted, mut removed) in existing.into_values() {
        if !deleted {
            connections::next(req, &mut removed)?;
            removed["enabled"] = json!(false);
            removed["catalog_approved"] = json!(false);
            save(db, revision, &removed, true)?;
        }
    }
    Ok(())
}
