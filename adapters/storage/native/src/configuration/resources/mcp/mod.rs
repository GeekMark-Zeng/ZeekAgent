//! Workspace precedence, source identity and catalog approval are separate
//! checks. A disabled project override must not reveal a user-level server.
use super::*;
use rusqlite::{OptionalExtension, params};
use zeekagent_mcp::{Definition, Servers};
mod catalogue;
mod connections;
mod container;
mod discovery;
mod notifications;
pub(crate) use discovery::freeze_mcp_catalog;
pub(super) mod oauth;
pub(in crate::configuration) use oauth::recover as recover_oauth;
pub mod rounds;
mod runtime;
mod stdio;
mod tools;
pub(crate) use connections::request_close_session;
pub(super) use connections::server_changed;
pub(crate) use runtime::McpSessions;
pub use runtime::install_address;
#[cfg(windows)]
pub use runtime::install_mcp_sandbox;
pub use runtime::mcp_job;
pub use runtime::watch_mcp;
pub(in crate::configuration) use runtime::{prune, recover};
pub use tools::{McpInvocation, invoke_mcp, mcp_extensions, prepare_mcp};

pub(super) fn failure(error: zeekagent_mcp::Error) -> Error {
    use zeekagent_mcp::Error::*;
    match error {
        Definition => invalid(
            "The MCP configuration is invalid. Check the transport, references and unique IDs.",
        ),
        Limit => too_large(),
        Authority => forbidden(),
        Catalog => conflict(),
        Credential => Error::new(
            403,
            "permission_denied",
            "The MCP authentication reference is unavailable.",
        ),
        _ => Error::unavailable(),
    }
}

fn server(scope: &Scope, name: &str, entry: Definition, prior: &Entries) -> Result<Entry> {
    let path = scope.file("mcp.json");
    let owner = scope.id.as_deref();
    let root = public_path(&scope.root)?;
    let id = if let Some(id) = entry.id.as_ref() {
        id.clone()
    } else {
        let hashed = digest(&json!({"root":root,"path":path,"name":name}))?;
        let derived = format!("mcp_{}", &hashed.trim_start_matches("sha256:")[..32]);
        // Historic profiles can be restored to another directory. Only a
        // verified, blocked row from this exact scope may retain an old ID.
        let mut legacy = prior.values().filter(|row| {
            row.kind == "mcp"
                && row.layer == managed(owner)
                && row.owner == owner.unwrap_or_default()
                && row.relative_path.as_deref() == Some(&path)
                && row.name == name
                && !row.deleted
                && row.value["connection"] == entry.connection
        });
        let first = legacy.next();
        if legacy.next().is_some() {
            return Err(conflict());
        }
        first.map(|r| r.id().to_owned()).unwrap_or(derived)
    };
    let source = Source {
        scope: Some(scope),
        layer: managed(owner),
        path: Some(path),
        digest: entry.digest(name).map_err(failure)?,
    };
    let mut row = source.entry("mcp", &id, json!({"name":name}))?;
    row.enabled = Some(entry.enabled);
    let mode = entry.connection["auth"]["type"].as_str();
    let auth = if matches!(mode, Some("oauth2" | "bearer")) {
        "required"
    } else {
        "not_required"
    };
    row.value = json!({"id":id,"name":name,"description":entry.description,"connection":entry.connection,
        "enabled":entry.enabled,"source":row.value["source"],"authorization_status":auth,"diagnostics":[]});
    Ok(row)
}

fn read(scope: &Scope) -> Result<(Option<Vec<u8>>, Servers)> {
    let previous = scope.read(&scope.file("mcp.json"))?;
    let entries = zeekagent_mcp::parse(previous.as_deref()).map_err(failure)?;
    Ok((previous, entries))
}

pub(super) fn scan(scope: &Scope, prior: &Entries, entries: &mut Entries) -> Result<()> {
    let (_, servers) = read(scope)?;
    for (name, definition) in servers {
        let row = server(scope, &name, definition, prior)?;
        if entries.insert(row.id().to_owned(), row).is_some() {
            return Err(conflict());
        }
    }
    Ok(())
}

pub(super) fn prepare(
    scope: Scope,
    items: Entries,
    mut req: Call,
    current: Option<Entry>,
) -> Result<(Call, Change)> {
    let path = scope.file("mcp.json");
    let (previous, mut entries) = read(&scope)?;
    let create = current.is_none();
    let delete = req.operation == "deleteMcpServer";
    let mut source = if let Some(old) = current.as_ref() {
        let mut original = entries.remove(&old.name).ok_or_else(conflict)?;
        if original.digest(&old.name).map_err(failure)? != old.digest() {
            return Err(conflict());
        }
        original.id = Some(old.id().to_owned());
        original
    } else {
        Definition {
            id: Some(crate::new_id("mcp")),
            description: String::new(),
            enabled: false,
            connection: Value::Null,
        }
    };
    let mut row = if delete {
        current.ok_or_else(Error::missing)?
    } else {
        let name = match req.body.get("name") {
            Some(_) => field(&req.body, "name")?,
            None => &current.as_ref().ok_or_else(Error::missing)?.name,
        };
        if let Some(value) = req.body.get("description") {
            source.description = value.as_str().ok_or_else(conflict)?.into();
        }
        if let Some(value) = req.body.get("connection") {
            source.connection = value.clone()
        }
        if let Some(value) = req.body.get("enabled") {
            source.enabled = value.as_bool().ok_or_else(conflict)?
        }
        let source = source.checked().map_err(failure)?;
        let output = server(&scope, name, source.clone(), &items)?;
        if entries.insert(name.into(), source).is_some() {
            return Err(conflict());
        }
        output
    };
    let prior = items.get(row.id());
    if create && prior.is_some() || !create && prior.is_none() {
        return Err(conflict());
    }
    row.deleted = delete;
    if !row.prepare(prior, &req.now)? {
        row.value["version"] = json!(row.version().checked_add(1).ok_or_else(conflict)?);
        row.value["updated_at"] = json!(req.now);
    }
    validation::check("McpServer", &row.value)?;
    let bytes = zeekagent_mcp::render(&entries).map_err(failure)?;
    let write = Change::from_bytes(scope, path, previous, Some(bytes))?;
    req.prepared = json!({"resource":row});
    Ok((req, write))
}

fn active(db: &Connection, workspace: Option<&str>, reference: &str) -> Result<Value> {
    let rows = catalog::load(db, "mcp", workspace)?;
    let mut matching = catalog::effective(rows.values()).into_iter().filter(|v| {
        v["id"] == reference || v["name"] == reference || v["source"]["qualified_name"] == reference
    });
    let row = matching.next().ok_or_else(Error::missing)?;
    if matching.next().is_some() || row["enabled"] != true {
        return Err(forbidden());
    }
    Ok(row)
}

pub fn bind_mcp(
    db: &Connection,
    workspace: Option<&str>,
    server_ref: &str,
    tool_name: &str,
) -> Result<Value> {
    let server = active(db, workspace, server_ref)?;
    let name = field(&server, "id")?;
    let version = server["version"].as_i64().ok_or_else(conflict)?;
    let tool: Option<String> = db
        .query_row(
            "SELECT snapshot_json FROM zeek_mcp_tools
        WHERE server_id=? AND server_version=? AND name=? AND deleted=0",
            params![name, version, tool_name],
            |r| r.get(0),
        )
        .optional()?;
    let tool: Value = serde_json::from_str(&tool.ok_or_else(Error::missing)?)?;
    if tool["server_id"] != name
        || tool["name"] != tool_name
        || tool["enabled"] != true
        || tool["catalog_approved"] != true
        || !tool["catalog_digest"].is_string()
    {
        return Err(forbidden());
    }
    Ok(
        json!({"input_schema":tool["input_schema"],"output_schema":tool["output_schema"],
        "server":server,"tool":tool}),
    )
}

pub(super) async fn dispatch(store: &Store, req: Call, key: Option<RequestKey>) -> Result<Reply> {
    if req.operation.contains("Authorization") {
        return oauth::dispatch(store, req, key).await;
    }
    let (key, prior) = super::super::replay(store, key).await?;
    if let Some(reply) = prior {
        return Ok(reply);
    }
    let create = req.operation == "createMcpConnection";
    if create && key.is_none() {
        return Err(Error::invalid("An Idempotency-Key is required."));
    }
    match req.operation.as_str() {
        "createMcpConnection" => validation::check("McpConnectionCreate", &req.body)?,
        "patchMcpTool" => validation::check("McpToolPatch", &req.body)?,
        "closeMcpConnection" | "listMcpConnections" | "listMcpTools" => (),
        _ => return Err(Error::missing()),
    }
    let (mut req, id, owner) = store
        .read(move |db| {
            let id = if let Some(tool) = req.parameter("tool_id") {
                db.query_row(
                    "SELECT server_id FROM zeek_mcp_tools WHERE id=? AND deleted=0",
                    [tool],
                    |r| r.get::<_, String>(0),
                )
                .optional()?
                .ok_or_else(Error::missing)?
            } else {
                req.parameter("server_id")
                    .ok_or_else(Error::missing)?
                    .to_owned()
            };
            let owner = catalog::owner(db, "mcp", &id)?;
            let session = req.body["session_id"]
                .as_str()
                .or_else(|| req.query.get("session_id").map(String::as_str));
            let scope = if let Some(session) = session {
                let workspace = connections::session_workspace(db, session, create)?;
                if owner.is_some() && owner != workspace {
                    return Err(forbidden());
                }
                workspace
            } else {
                owner
            };
            Ok((req, id, scope))
        })
        .await?;
    refresh(store, owner.as_deref(), None, "mcp").await?;
    if create {
        req.prepared["mcp_sandbox"] = container::selection(
            store,
            &req.body["execution_context"]["mode"],
            field(&req.body, "session_id")?,
            &id,
        )
        .await?;
    }
    let read = req.operation.starts_with("list");
    let action = move |db: &Connection| {
        if let Some(item) = &key
            && let Some(response) = item.saved(db)?
        {
            return Ok(response);
        }
        let row = catalog::load(db, "mcp", owner.as_deref())?
            .remove(&id)
            .filter(|r| r.exists())
            .ok_or_else(Error::missing)?;
        let reply = match req.operation.as_str() {
            "createMcpConnection" => connections::create(db, &req, &row.value)?,
            "closeMcpConnection" => connections::close(db, &req, &row.value)?,
            "listMcpConnections" | "listMcpTools" => catalogue::page(db, &req, &row.value)?,
            "patchMcpTool" => catalogue::patch(db, &req, &row.value)?,
            _ => return Err(Error::missing()),
        };
        if let Some(k) = key {
            k.save(db, &reply)?;
        }
        Ok(reply)
    };
    if read {
        store.read(action).await
    } else {
        store.write(move |db| action(db)).await
    }
}
