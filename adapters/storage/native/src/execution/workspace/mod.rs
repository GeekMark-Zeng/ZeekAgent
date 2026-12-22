//! Passive Studio inspection shares the workspace identity checks, but its
//! read-only viewer grant is never presented to a model or inherited by a job.
use base64::{Engine as _, engine::general_purpose::STANDARD};
use serde_json::{Value, json};
use std::{
    path::PathBuf,
    sync::Arc,
    time::{Duration, SystemTime},
};
use zeekagent_processes::{
    Authority, Binding, Decision, FileScope, HardLimit, PermissionLevel, Worktree,
};
use zeekagent_sandbox::PreviewResult;

use super::{comparison, git};
use crate::{Call, Error, Reply, Result, Store, conversations::workspaces, effects, new_id};

mod watch;
pub use watch::WorkspaceWatch;

const TEXT_LIMIT: usize = 128 * 1024;
const IMAGE_LIMIT: usize = 2 * 1024 * 1024;

fn changed() -> Error {
    Error::new(
        409,
        "version_conflict",
        "The workspace entry changed. Refresh the preview.",
    )
}

fn invalid() -> Error {
    Error::new(
        422,
        "invalid_request",
        "Invalid workspace preview path or page.",
    )
}

fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The entry is outside the protected workspace reader.",
    )
}

fn map(error: zeekagent_sandbox::Error) -> Error {
    use zeekagent_sandbox::Error as Fault;
    match error {
        Fault::FileConflict => changed(),
        Fault::FileLimit => Error::new(
            413,
            "capacity_exceeded",
            "The preview would exceed the supported size.",
        ),
        Fault::Preparation(io)
            if matches!(
                io.kind(),
                std::io::ErrorKind::NotFound | std::io::ErrorKind::NotADirectory
            ) =>
        {
            Error::missing()
        }
        Fault::Invalid(_) => invalid(),
        _ => denied(),
    }
}

fn protected(store: &Store) -> Result<Vec<PathBuf>> {
    let command = std::env::current_exe().map_err(|_| Error::unavailable())?;
    Ok(vec![
        store.directory().to_owned(),
        command.parent().ok_or_else(Error::unavailable)?.to_owned(),
    ])
}

async fn validate(store: &Store, registered: git::Source, config: bool) -> Result<()> {
    store
        .read(move |db| {
            let latest = git::source(db, &registered.id)?;
            if latest.identity != registered.identity
                || latest.root != registered.root
                || latest.location != registered.location
                || config && latest.configuration != registered.configuration
                || workspaces::identity(&registered.root).map_err(|_| changed())?
                    != registered.identity
            {
                return Err(changed());
            }
            Ok(())
        })
        .await
}

fn picture(bytes: &[u8]) -> Option<&'static str> {
    if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        Some("image/png")
    } else if bytes.starts_with(b"\xff\xd8\xff") {
        Some("image/jpeg")
    } else if bytes.starts_with(b"GIF87a") || bytes.starts_with(b"GIF89a") {
        Some("image/gif")
    } else if bytes.starts_with(b"RIFF") && bytes.get(8..12) == Some(b"WEBP") {
        Some("image/webp")
    } else {
        None
    }
}

fn excerpt(mut bytes: Vec<u8>) -> Option<String> {
    if bytes.len() > TEXT_LIMIT {
        bytes.truncate(TEXT_LIMIT);
        if bytes.starts_with(&[255, 254, 0, 0]) || bytes.starts_with(&[0, 0, 254, 255]) {
            // The bound is a multiple of four.
        } else if bytes.starts_with(&[255, 254]) || bytes.starts_with(&[254, 255]) {
            let pair = bytes[TEXT_LIMIT - 2..].try_into().ok()?;
            let unit = if bytes[0] == 255 {
                u16::from_le_bytes(pair)
            } else {
                u16::from_be_bytes(pair)
            };
            if (0xd800..=0xdbff).contains(&unit) {
                bytes.truncate(TEXT_LIMIT - 2);
            }
        } else if let Err(end) = std::str::from_utf8(&bytes)
            && end.error_len().is_none()
        {
            bytes.truncate(end.valid_up_to());
        }
    }
    comparison::decode(bytes)
}

fn reader(epoch: &str, registered: &git::Source) -> Result<Authority> {
    Ok(Authority {
        binding: Binding {
            workspace_id: registered.id.clone(),
            session_id: format!("viewer:{}", registered.id),
            run_id: new_id("workspace_view"),
            lease_token: new_id("viewer"),
            operation_id: new_id("preview"),
            database_generation: effects::database_generation(epoch)?,
            run_generation: 1,
            permission_revision: registered.location.try_into().map_err(|_| changed())?,
        },
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: vec![HardLimit {
            source: "workspace_view".into(),
            permission: PermissionLevel::WorkspaceReadonly,
            allowed_tools: Some(["list_directory".to_owned(), "read_file".to_owned()].into()),
        }],
        expires_at: SystemTime::now()
            .checked_add(Duration::from_secs(20))
            .ok_or_else(changed)?,
    })
}

fn passive(
    docs: &comparison::ChangeDocuments,
    req: &Call,
    source: &git::Source,
    denied_dirs: Vec<PathBuf>,
    full: bool,
    maximum: usize,
) -> Result<Value> {
    let path = req.query.get("path").map(String::as_str).unwrap_or(".");
    let limit = req
        .query
        .get("limit")
        .map_or(Some(200usize), |n| n.parse().ok())
        .filter(|n| (1..=200).contains(n))
        .ok_or_else(invalid)?;
    let offset = comparison::offset(req)?;
    let work = Worktree {
        workspace_id: source.id.clone(),
        root: source.root.clone(),
        identity: serde_json::from_value(source.identity.clone())?,
        denied: denied_dirs,
        scope: FileScope::default(),
    };
    let selected = work
        .files()
        .map_err(map)?
        .prepare_preview(path, full, if full { maximum } else { IMAGE_LIMIT })
        .map_err(map)?;
    let authority = reader(&req.epoch, source)?;
    let Decision::Allow(grant) = authority.decide(selected.action()) else {
        return Err(denied());
    };
    let scope = json!([
        "workspace-preview",
        source.id,
        source.location,
        source.configuration,
        source.identity,
        path,
        hex::encode(selected.identity())
    ]);
    if req.query.contains_key("document_id") {
        if !full {
            return Err(invalid());
        }
        selected.verify_cached(grant, &authority).map_err(map)?;
        return docs.cached(&scope, req)?.ok_or_else(changed);
    }
    let opened = selected.read(grant, || Ok(authority)).map_err(map)?;
    match opened {
        PreviewResult::Directory(mut items) => {
            items.sort_by_cached_key(|entry| {
                (
                    entry.kind != "directory",
                    workspaces::fold(&entry.path),
                    entry.path.clone(),
                )
            });
            let count = items.len();
            let end = offset.saturating_add(limit).min(count);
            Ok(
                json!({"path":path,"kind":"directory","entries":&items[offset.min(end)..end],
                "next_offset":(end<count).then_some(end),"byte_length":0,"truncated":false}),
            )
        }
        PreviewResult::File { size, bytes } => {
            let mut meta =
                json!({"path":path,"kind":"binary","byte_length":size,"truncated":false});
            if let Some(mime) = picture(&bytes) {
                if size <= IMAGE_LIMIT as u64 {
                    meta["kind"] = json!("image");
                    meta["media_type"] = json!(mime);
                    meta["content_base64"] = json!(STANDARD.encode(bytes));
                } else {
                    meta["truncated"] = json!(true);
                }
            } else if full {
                if offset != 0 {
                    return Err(invalid());
                }
                let indexed = docs.render(
                    scope,
                    req,
                    json!({"path":path,"kind":"text","byte_length":size,
                    "truncated":false}),
                    vec![],
                    bytes,
                )?;
                if indexed["binary"] != true {
                    return Ok(indexed);
                }
            } else if let Some(text) = excerpt(bytes) {
                meta["kind"] = json!("text");
                meta["text"] = json!(text);
                meta["truncated"] = json!(size > TEXT_LIMIT as u64);
            }
            Ok(meta)
        }
    }
}

pub async fn read_workspace(store: &Store, mut req: Call) -> Result<Reply> {
    if req.operation != "getWorkspacePreview" {
        return Err(Error::missing());
    }
    if req.epoch.is_empty() {
        req.epoch = store.epoch().to_owned();
    }
    if req.epoch != store.epoch() {
        return Err(changed());
    }
    let full = match req
        .query
        .get("full")
        .map(|v| v.to_ascii_lowercase())
        .as_deref()
    {
        Some("true" | "1" | "on" | "yes" | "t" | "y") => true,
        None | Some("false" | "0" | "off" | "no" | "f" | "n") => false,
        _ => return Err(invalid()),
    };
    if full {
        req.query.insert("view".into(), "after".into());
    }
    let id = req
        .parameter("workspace_id")
        .ok_or_else(Error::missing)?
        .to_owned();
    let (registered, maximum) = store
        .read(move |db| {
            let bound = crate::settings::read(db)?["working_copies"]["max_file_bytes"]
                .as_u64()
                .ok_or_else(Error::unavailable)?;
            Ok((git::source(db, &id)?, bound.min(192 * 1024 * 1024) as usize))
        })
        .await?;
    store.require_project_root(&registered.root)?;
    let bound = registered.clone();
    let forbidden = protected(store)?;
    let data = comparison::project(&store.view, Arc::new(req), move |docs, req| {
        passive(docs, req, &bound, forbidden, full, maximum)
    })
    .await?;
    validate(store, registered, true).await?;
    Ok(Reply::json(200, data))
}
