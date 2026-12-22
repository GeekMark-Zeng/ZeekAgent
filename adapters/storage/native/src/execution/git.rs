//! Bind each Git view to a live registration, its actual filesystem
//! identity and the original selection. The process adapter constructs its
//! own fixed argument vector, private metadata and reduced environment.
use std::{
    path::{Path, PathBuf},
    sync::Arc,
};

use rusqlite::{Connection, OptionalExtension};
use serde_json::{Value, json};

use super::{comparison, copies::path_key};
use crate::{Call, Error, Reply, Result, Store, conversations::workspaces};

pub const GIT_READS: &[&str] = &["getWorkspaceGitChanges", "getWorkspaceGitDiff"];

pub type GitRunner = fn(
    &Path,
    &Value,
    &[PathBuf],
    &[PathBuf],
    Option<(&str, &str)>,
) -> std::result::Result<(Value, Option<[Vec<u8>; 2]>), u16>;

fn changed() -> Error {
    Error::new(
        409,
        "version_conflict",
        "The repository changed. Refresh the Git view.",
    )
}

fn failed(status: u16) -> Error {
    match status {
        403 => Error::new(
            403,
            "permission_denied",
            "The requested source is outside the authorized Git scope.",
        ),
        409 => changed(),
        413 => Error::new(
            413,
            "capacity_exceeded",
            "The requested Git output exceeds the read limit.",
        ),
        504 => Error::new(503, "dependency_unavailable", "The Git read timed out.").retryable(),
        _ => Error::new(
            503,
            "dependency_unavailable",
            "The local Git view is unavailable.",
        ),
    }
}

#[derive(Clone, PartialEq)]
pub(super) struct Source {
    pub id: String,
    pub root: PathBuf,
    pub identity: Value,
    pub location: i64,
    pub configuration: i64,
}

pub(super) fn source(db: &Connection, id: &str) -> Result<Source> {
    let (root,raw,location,configuration):(String,String,i64,i64)=db.prepare_cached(
        "SELECT canonical_root,root_identity,location_epoch,configuration_version FROM zeek_workspaces
         WHERE id=? AND deleted_at IS NULL"
    )?.query_row([id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))
        .optional()?.ok_or_else(Error::missing)?;
    Ok(Source {
        id: id.into(),
        root: root.into(),
        identity: serde_json::from_str(&raw)?,
        location,
        configuration,
    })
}

fn view(
    docs: &comparison::ChangeDocuments,
    req: &Call,
    source: &Source,
    denied: &[PathBuf],
    reserved: &[PathBuf],
    runner: GitRunner,
) -> Result<Value> {
    let diff = req.operation == "getWorkspaceGitDiff";
    let get = |key: &str| req.query.get(key).map(String::as_str);
    let revision = get("revision");
    let target = if diff {
        let path = get("path").ok_or_else(|| Error::invalid("A path is required."))?;
        let area = get("area")
            .filter(|a| matches!(*a, "staged" | "unstaged" | "untracked" | "conflicted"))
            .ok_or_else(|| Error::invalid("Choose a valid Git area."))?;
        path_key(path).map_err(|_| failed(403))?;
        Some((path, area))
    } else {
        None
    };
    let scope = json!([
        "git",
        source.id,
        source.identity,
        source.location,
        source.configuration,
        revision,
        target
    ]);
    if diff && let Some(page) = docs.cached(&scope, req)? {
        return Ok(page);
    }
    let (mut result, content) =
        runner(&source.root, &source.identity, denied, reserved, target).map_err(failed)?;
    if revision.is_some_and(|tag| result["revision"] != tag) {
        return Err(changed());
    }
    if let Some((path, _)) = target {
        let meta = result["selection"].take();
        if meta["path"] != path {
            return Err(changed());
        }
        return match content {
            Some([a, b]) => docs.render(scope, req, meta, a, b),
            None if !meta["omitted_reason"].is_null() => Ok(meta),
            None => Err(changed()),
        };
    }
    let offset = comparison::offset(req)?;
    let limit = get("limit")
        .unwrap_or("200")
        .parse::<usize>()
        .ok()
        .filter(|n| (1..=200).contains(n))
        .ok_or_else(|| Error::invalid("Invalid Git page size."))?;
    let files = result["files"]
        .as_array_mut()
        .ok_or_else(Error::unavailable)?;
    let total = files.len();
    let end = offset.saturating_add(limit).min(total);
    files.truncate(end);
    files.drain(..offset.min(end));
    result["workspace_id"] = json!(source.id);
    result["checked_at"] = json!(req.now);
    result["total"] = json!(total);
    result["next_offset"] = json!((end < total).then_some(end));
    Ok(result)
}

pub async fn read_git(store: &Store, req: Call, runner: GitRunner) -> Result<Reply> {
    if !GIT_READS.contains(&req.operation.as_str()) {
        return Err(Error::missing());
    }
    if !req.epoch.is_empty() && req.epoch != store.epoch() {
        return Err(changed());
    }
    let id = req
        .parameter("workspace_id")
        .ok_or_else(Error::missing)?
        .to_owned();
    let registered = store.read(move |db| source(db, &id)).await?;
    store.require_project_root(&registered.root)?;
    let image = std::env::current_exe().map_err(|_| Error::unavailable())?;
    let denied = vec![
        store.directory().to_path_buf(),
        image.parent().ok_or_else(Error::unavailable)?.to_owned(),
    ];
    let start = registered.clone();
    let reserved = store.workspace_reservations();
    let body = comparison::project(&store.view, Arc::new(req), move |docs, req| {
        if workspaces::identity(&start.root).map_err(|_| changed())? != start.identity {
            return Err(changed());
        }
        view(docs, req, &start, &denied, &reserved, runner)
    })
    .await?;
    store
        .read(move |db| {
            if source(db, &registered.id)? != registered
                || workspaces::identity(&registered.root).map_err(|_| changed())?
                    != registered.identity
            {
                return Err(changed());
            }
            Ok(Reply::json(200, body))
        })
        .await
}
