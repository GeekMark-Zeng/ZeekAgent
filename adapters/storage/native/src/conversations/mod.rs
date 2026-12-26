//! Session admission and snapshot-consistent history. The API owner validates
//! contracts and binds this call to a single database transaction.
pub(crate) mod admission;
pub(crate) mod catalog;
mod cleanup;
mod development;
pub(crate) mod exports;
pub(crate) mod forks;
#[cfg(windows)]
pub(crate) mod git_jobs;
mod jobs;
mod lifecycle;
pub(crate) mod messages;
pub(crate) mod pages;
mod retirement;
mod routing;
pub(crate) use routing::Locks as RoutingLocks;
pub use routing::resolve as resolve_task;
mod search;
mod sessions;
mod snapshot;
mod transfer;
pub use transfer::transfer;
pub(crate) use transfer::verify as verify_transfer;
pub(crate) mod workspaces;

pub use jobs::{JOB_KINDS, run_job};
pub use messages::{NewMessage, append_message};

use rusqlite::{Connection, OptionalExtension};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::{Call, Error, Reply, Result, emit};

pub const SCHEMA: &str = concat!(
    include_str!("schema.sql"),
    "\n",
    include_str!("catalog.sql")
);

pub const OPERATIONS: &[&str] = &[
    "importWorkspace",
    "exportWorkspace",
    "createGitOperation",
    "createWorkspace",
    "getWorkspace",
    "patchWorkspace",
    "listWorkspaces",
    "getWorkspaceAvailability",
    "createSessionFromMessage",
    "getSession",
    "previewFork",
    "createFork",
    "exportSession",
    "previewShare",
    "createShare",
    "deleteSession",
    "deleteWorkspace",
    "reassociateWorkspace",
    "getSessionTree",
    "getSessionActivity",
    "stopSession",
    "abandonDevelopment",
    "patchSession",
    "listSessions",
    "getSessionTitleJob",
    "getWorkingCopy",
    "listMessages",
    "searchMessages",
    "getMessage",
    "createTurn",
    "retryTurn",
    "listTurns",
    "getTurn",
    "listSessionRuns",
    "listTurnRuns",
    "listSessionDevelopments",
    "getRunSnapshot",
];

/// This runs outside the write transaction. It never accepts a caller's
/// assertions about directory identity, model bindings or ownership.
pub fn prepare(conn: &Connection, req: &mut Call) -> Result<()> {
    req.prepared = match req.operation.as_str() {
        "previewFork" => forks::prepare(conn, req)?,
        "retryTurn" => crate::execution::replay::prepare_retry(conn, req)?,
        "exportSession" | "previewShare" => exports::prepare(conn, req)?,
        "createWorkspace" | "reassociateWorkspace" => {
            workspaces::inspect(conn, nonempty(&req.body, "root_path")?)?
        }
        "getWorkspaceAvailability" => workspaces::availability(conn, req)?,
        "createSessionFromMessage" => admission::prepare(conn, req)?,
        "createTurn" => admission::prepare_direct(conn, req)?,
        "patchSession" => sessions::prepare_patch(conn, req)?,
        _ => Value::Null,
    };
    Ok(())
}

/// Resolve workspace inheritance even when Studio has never visited the
/// settings page. A replay must still succeed after the directory is moved.
pub async fn refresh_for_admission(
    store: &crate::Store,
    req: Call,
    key: crate::RequestKey,
) -> Result<std::result::Result<(Call, crate::RequestKey), Reply>> {
    let result = store
        .read(move |db| {
            if let Some(reply) = key.saved(db)? {
                return Ok(Err(reply));
            }
            let workspace = match req.operation.as_str() {
                "retryTurn" => {
                    let turn = current(db, "turn", parameter(&req, "turn_id")?)?;
                    let id = nonempty(&turn, "session_id")?;
                    require_session(db, id, true)?;
                    current(db, "session", id)?["workspace_id"]
                        .as_str()
                        .map(str::to_owned)
                }
                "createSessionFromMessage" => req.body["workspace_id"].as_str().map(str::to_owned),
                "createTurn" => {
                    let id = parameter(&req, "session_id")?;
                    require_session(db, id, true)?;
                    current(db, "session", id)?["workspace_id"]
                        .as_str()
                        .map(str::to_owned)
                }
                _ => return Err(Error::invalid("Expected a session or turn admission.")),
            };
            Ok(Ok((req, key, workspace)))
        })
        .await?;
    match result {
        Err(value) => Ok(Err(value)),
        Ok((request, key, workspace)) => {
            crate::configuration::refresh_resources(store, workspace.as_deref(), None).await?;
            crate::configuration::refresh_mcp_catalog(store, workspace.as_deref()).await?;
            Ok(Ok((request, key)))
        }
    }
}

pub fn handle(conn: &Connection, req: &Call) -> Result<Reply> {
    require_transaction(conn)?;
    match req.operation.as_str() {
        "createWorkspace" => workspaces::create(conn, req),
        "previewFork" => forks::preview(conn, req),
        "createFork" => forks::create(conn, req),
        "retryTurn" => crate::execution::replay::retry(conn, req),
        "exportSession" => exports::accept(conn, req),
        "previewShare" => exports::preview(conn, req),
        "createShare" => exports::share(conn, req),
        "reassociateWorkspace" => workspaces::reassociate(conn, req),
        "getSessionTree" => lifecycle::tree(conn, req),
        "deleteSession" => retirement::session(conn, req),
        "deleteWorkspace" => retirement::workspace(conn, req),
        "getSessionActivity" => lifecycle::activity(conn, req),
        "stopSession" => lifecycle::stop(conn, req),
        "abandonDevelopment" => lifecycle::abandon(conn, req),
        "getWorkspace" => versioned(current(conn, "workspace", parameter(req, "workspace_id")?)?),
        "getWorkspaceAvailability" => workspaces::verified_availability(conn, req),
        "patchWorkspace" => workspaces::patch(conn, req),
        "createSessionFromMessage" | "createTurn" => admission::admit(conn, req),
        "getSession" => versioned(current(conn, "session", parameter(req, "session_id")?)?),
        "patchSession" => sessions::patch(conn, req),
        "getWorkingCopy" => jobs::copy(conn, req),
        "getSessionTitleJob" => jobs::title(conn, req),
        "getMessage" => messages::get(conn, req),
        "getTurn" => versioned(current(conn, "turn", parameter(req, "turn_id")?)?),
        "getRunSnapshot" => snapshot::get(conn, req),
        "listMessages" => messages::list(conn, req),
        "searchMessages" => search::page(conn, req),
        "listWorkspaces"
        | "listSessions"
        | "listTurns"
        | "listSessionRuns"
        | "listTurnRuns"
        | "listSessionDevelopments" => catalog::list(conn, req),
        _ => Err(Error::missing()),
    }
}

fn require_transaction(conn: &Connection) -> Result<()> {
    if conn.is_autocommit() {
        return Err(Error::new(
            500,
            "internal_error",
            "Conversation operations require an owned database transaction.",
        ));
    }
    Ok(())
}

fn invalid(message: &str) -> Error {
    Error::new(422, "invalid_request", message)
}

fn unavailable(message: &str) -> Error {
    Error::new(503, "dependency_unavailable", message)
}

fn conflict(message: &str) -> Error {
    Error::new(409, "dependency_conflict", message)
}

fn nonempty<'a>(obj: &'a Value, field: &str) -> Result<&'a str> {
    obj[field]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(|| invalid("A required string is missing."))
}

fn parameter<'a>(req: &'a Call, name: &str) -> Result<&'a str> {
    req.parameter(name)
        .filter(|s| !s.is_empty())
        .ok_or_else(|| invalid("Missing resource ID."))
}

fn fields<'a>(body: &'a Value, allowed: &[&str]) -> Result<&'a serde_json::Map<String, Value>> {
    body.as_object()
        .filter(|m| !m.is_empty() && m.keys().all(|k| allowed.contains(&k.as_str())))
        .ok_or_else(|| invalid("Supply a nonempty object of supported fields."))
}

fn version(resource: &Value) -> Result<i64> {
    resource["version"].as_i64().ok_or_else(Error::unavailable)
}

fn checked_version(req: &Call, resource: &Value) -> Result<i64> {
    let expected = req
        .version
        .ok_or_else(|| Error::new(428, "version_required", "An If-Match version is required."))?;
    if expected != version(resource)? {
        return Err(Error::new(
            412,
            "version_conflict",
            "The resource version changed.",
        ));
    }
    Ok(expected)
}

fn versioned(resource: Value) -> Result<Reply> {
    let version = version(&resource)?;
    Ok(Reply::json(200, resource).version(version))
}

pub(crate) fn digest(value: &Value) -> Result<String> {
    let mut canonical = value.clone();
    canonical.sort_all_objects();
    let mut hasher = Sha256::new();
    serde_json::to_writer(&mut hasher, &canonical)?;
    Ok(format!("sha256:{}", hex::encode(hasher.finalize())))
}

pub(crate) fn configuration(
    conn: &Connection,
    req: &Call,
    kind: &str,
    resource: &Value,
) -> Result<()> {
    let scope = if kind == "session" {
        json!({"session_id":resource["id"]})
    } else {
        json!({})
    };
    emit(
        conn,
        req,
        "configuration.changed",
        json!({
            "resource_kind":kind, "resource_id":resource["id"],
            "version":resource["version"], "config_digest":digest(resource)?,
        }),
        scope,
    )?;
    Ok(())
}

fn public(kind: &str, body: String) -> Result<Value> {
    let mut value: Value = serde_json::from_str(&body)?;
    if kind == "workspace" {
        let map = value.as_object_mut().ok_or_else(Error::unavailable)?;
        if map["description"] == "" {
            map.remove("description");
        }
        if map["aliases"].as_array().is_some_and(Vec::is_empty) {
            map.remove("aliases");
        }
        if map["modified_at"].is_null() {
            map.remove("modified_at");
        }
    }
    Ok(value)
}

pub(crate) fn current(conn: &Connection, kind: &str, id: &str) -> Result<Value> {
    let raw: String = conn.query_row(
        "SELECT body FROM zeek_catalog_versions WHERE kind=? AND id=? AND superseded IS NULL AND deleted=0",
        [kind,id], |row| row.get(0)
    ).optional()?.ok_or_else(Error::missing)?;
    let resource = public(kind, raw)?;
    match kind {
        "session" => {
            if let Some(ws) = resource["workspace_id"].as_str() {
                require_workspace(conn, ws, false)?;
            }
        }
        "turn" | "run" | "development" => {
            require_session(conn, nonempty(&resource, "session_id")?, false)?;
        }
        _ => {}
    }
    Ok(resource)
}

/// Preserve missing-container semantics on a rejected API request. Successful
/// operations always check their own scope again inside the owning transaction.
pub async fn check_container(store: &crate::Store, req: &Call) -> Result<()> {
    let id = |field: &str| {
        req.parameter(field)
            .or_else(|| req.query.get(field).map(String::as_str))
            .or_else(|| req.body[field].as_str())
            .filter(|v| !v.is_empty())
            .map(String::from)
    };
    let session = id("session_id");
    let workspace = id("workspace_id");
    if session.is_none() && workspace.is_none() {
        return Ok(());
    }
    store
        .read(move |db| {
            if let Some(id) = session {
                require_session(db, &id, false)?;
            }
            if let Some(id) = workspace {
                require_workspace(db, &id, false)?;
            }
            Ok(())
        })
        .await
}

fn require_workspace(conn: &Connection, id: &str, writable: bool) -> Result<()> {
    let archived: bool = conn
        .query_row(
            "SELECT archived_at IS NOT NULL FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL",
            [id],
            |row| row.get(0),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    if writable && archived {
        return Err(conflict("Restore the workspace before starting new work."));
    }
    Ok(())
}

pub(super) fn require_session(conn: &Connection, id: &str, writable: bool) -> Result<()> {
    let (workspace,archived): (Option<String>,bool) = conn.query_row(
        "SELECT workspace_id, archived_at IS NOT NULL FROM zeek_sessions WHERE id=? AND deleted_at IS NULL",
        [id], |row| Ok((row.get(0)?,row.get(1)?))
    ).optional()?.ok_or_else(Error::missing)?;
    if writable && archived {
        return Err(Error::new(
            403,
            "permission_denied",
            "Restore the session before starting new work.",
        ));
    }
    if let Some(ws) = workspace {
        require_workspace(conn, &ws, writable)?;
    }
    Ok(())
}

pub(crate) fn timestamp(text: &str) -> Result<time::OffsetDateTime> {
    time::OffsetDateTime::parse(text, &time::format_description::well_known::Rfc3339)
        .map_err(|_| Error::unavailable())
}

pub(crate) fn expires(req: &Call, seconds: i64) -> Result<String> {
    timestamp(&req.now)?
        .checked_add(time::Duration::seconds(seconds))
        .ok_or_else(Error::unavailable)?
        .format(&time::format_description::well_known::Rfc3339)
        .map_err(|_| Error::unavailable())
}

fn expired() -> Error {
    Error::new(
        410,
        "preview_expired",
        "The preview expired. Request a fresh preview.",
    )
}

pub(crate) fn fresh(req: &Call, preview: &Value) -> Result<()> {
    if timestamp(nonempty(preview, "expires_at")?)? <= timestamp(&req.now)? {
        return Err(expired());
    }
    Ok(())
}
