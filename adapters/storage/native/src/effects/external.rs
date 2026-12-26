//! Admission of explicitly addressed local files outside a project. These
//! operations never inherit a working-copy grant or a delegated file scope.
use super::{Dispatch, admission::session_subject};
use crate::{
    Error, Result, configuration, delegations, execution, execution::Lease, history::cutover,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::path::{Path, PathBuf};
use zeekagent_security::{Effect, FileScope, Targets};

const READ: &str = "file_read_permission";
const WRITE: &str = "external_file";
mod recovery;
pub(crate) use recovery::interrupted_attempt;
pub(super) use recovery::resolve;
pub use recovery::{Confirmed, confirmed};

fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The current task cannot access this external file or directory.",
    )
}

fn writable(name: &str) -> Result<bool> {
    match name {
        "read_file" | "list_directory" | "search_files" | "search_content" => Ok(false),
        "write_file" | "edit_file" | "delete_file" => Ok(true),
        _ => Err(denied()),
    }
}

/// This capability controls discovery only. Admission checks live roles,
/// session permission, current resources and the concrete target again.
pub fn eligible(lease: &Lease) -> bool {
    eligible_run(&lease.run, &lease.configuration)
}

pub(crate) fn eligible_run(run: &Value, config: &Value) -> bool {
    cfg!(windows)
        && config["execution_mode"] == "trusted_local"
        && config["agent_binding"]["definition"]["permission"] == "full"
        && config["agent_binding"]["definition"]["type"] == "main"
        && config["workflow"].is_null()
        && run["workflow_version_id"].is_null()
        && run["execution_limit"].is_null()
        && config["execution_limit"].is_null()
        && config["historical_boundary"].is_null()
        && config["replay_preview_id"].is_null()
}

pub(super) fn subject(db: &Connection, lease: &Lease, tool: &str) -> Result<String> {
    if !eligible(lease) {
        return Err(denied());
    }
    match (&lease.workspace_id, &lease.working_copy_id) {
        (Some(id), Some(_)) => Ok(id.clone()),
        (None, None) if !writable(tool)? => session_subject(db, lease),
        _ => Err(denied()),
    }
}

fn key(path: &Path) -> PathBuf {
    let raw = path.to_string_lossy().replace('/', "\\");
    PathBuf::from(raw.strip_prefix(r"\\?\").unwrap_or(&raw).to_lowercase())
}

fn reservation(path: &str) -> String {
    format!(":external:{}", path.replace('\\', "/"))
}

pub(super) fn require_owner(db: &Connection, lease: &Lease, op: &Value) -> Result<()> {
    if op["normalized_action"]["kind"] == WRITE
        && !db.prepare_cached(
            "SELECT 1 FROM zeek_write_owners WHERE workspace_id=? AND development_id=? AND path_key=?"
        )?.exists(params![
            lease.workspace_id, lease.configuration["development_id"].as_str(),
            reservation(op["target"]["path_key"].as_str().ok_or_else(denied)?),
        ])?
    {
        return Err(denied());
    }
    Ok(())
}

fn exclude(path: &Path, protected: &Path) -> Result<()> {
    let protected = key(protected);
    if path.starts_with(&protected) || protected.starts_with(path) {
        return Err(denied());
    }
    Ok(())
}

/// Compare reserved names before any handle is opened. A directory search
/// cannot contain a protected project, even one owned by this same user.
pub(super) fn permitted_path(db: &Connection, path: &Path) -> Result<()> {
    check_reserved(db, path, None)
}

/// An absolute command directory may name this exact working copy. The
/// exception never applies to an external file or to another registered root.
pub(super) fn workspace_cwd(
    db: &Connection,
    lease: &Lease,
    path: &Path,
) -> Result<Option<PathBuf>> {
    let workspace = lease.workspace_id.as_deref().ok_or_else(denied)?;
    let root: String = db.prepare_cached(
        "SELECT w.canonical_root FROM zeek_workspaces w JOIN zeek_working_copies c ON c.workspace_id=w.id
         WHERE w.id=? AND c.id=? AND c.session_id=? AND c.status='ready'
           AND w.canonical_root=json_extract(c.snapshot_json,'$.root_path')"
    )?.query_row(params![workspace,lease.working_copy_id,lease.session_id], |row| row.get(0))
      .optional()?.ok_or_else(denied)?;
    let Ok(relative) = path.strip_prefix(&root) else {
        return Ok(None);
    };
    check_reserved(db, path, Some((workspace, &root)))?;
    Ok(Some(relative.to_owned()))
}

fn check_reserved(db: &Connection, path: &Path, bound: Option<(&str, &str)>) -> Result<()> {
    cutover::check_registered_root(db, path)?;
    let path = key(path);
    let program = std::env::current_exe().map_err(|_| denied())?;
    exclude(&path, program.parent().ok_or_else(denied)?)?;
    let mut q = db.prepare_cached(
        "SELECT id,canonical_root FROM zeek_workspaces
         UNION ALL SELECT workspace_id,json_extract(snapshot_json,'$.root_path') FROM zeek_working_copies
         WHERE json_type(snapshot_json,'$.root_path')='text'",
    )?;
    for item in q.query_map([], |row| {
        Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
    })? {
        let (id, root) = item?;
        if bound != Some((&id, &root)) {
            exclude(&path, Path::new(&root))?;
        }
    }
    Ok(())
}

#[cfg(windows)]
fn local(args: &Value) -> Result<PathBuf> {
    zeekagent_sandbox::ExternalTarget::local_path(args["path"].as_str().ok_or_else(denied)?)
        .map_err(|_| denied())
}

#[cfg(not(windows))]
fn local(_: &Value) -> Result<PathBuf> {
    Err(denied())
}

fn role(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    key: &str,
    tool: &str,
    path: &Path,
) -> Result<FileScope> {
    let owner = execution::get_invocation(db, actor)?;
    if !eligible(lease)
        || owner["kind"] != "main_agent"
        || !owner["parent_id"].is_null()
        || !owner["task_id"].is_null()
        || !configuration::allowed_tools(db, &lease.configuration)?.contains(tool)
    {
        return Err(denied());
    }
    let scope = delegations::guard_keyed(db, lease, actor, tool, key)?;
    if !scope.unrestricted_reads() || writable(tool)? && scope != FileScope::default() {
        return Err(denied());
    }
    permitted_path(db, path)?;
    Ok(scope)
}

/// Resolve edits and recheck the actor before looking at filesystem metadata.
#[cfg(windows)]
pub fn preflight(
    db: &Connection,
    req: &crate::Call,
    lease: &Lease,
    actor: &str,
    key: &str,
    request: &zeekagent_tools::Request,
) -> Result<(super::ReviewedCall, String, u64)> {
    if execution::effective_permission(db, req, lease)?
        < zeekagent_security::PermissionLevel::WorkspaceFull
    {
        return Err(denied());
    }
    let reviewed = super::ReviewedCall::load(db, lease, actor, key, request)?;
    let current = reviewed.request();
    let subject = subject(db, lease, &current.name)?;
    let path = local(&current.arguments)?;
    role(db, lease, actor, reviewed.key(), &current.name, &path)?;
    let revision = execution::permission_revision(db, &lease.session_id)?;
    Ok((reviewed, subject, revision))
}

pub(super) fn kind(dispatch: &Dispatch<'_>) -> Result<Option<&'static str>> {
    let action = dispatch.proposal;
    if action.targets != Targets::IncludesExternal
        || !matches!(
            action.effect,
            Effect::FileRead | Effect::FileWrite | Effect::FileDelete
        )
    {
        return Ok(None);
    }
    let write = writable(&action.tool)?;
    let expected = match action.tool.as_str() {
        "delete_file" => Effect::FileDelete,
        _ if write => Effect::FileWrite,
        _ => Effect::FileRead,
    };
    if action.effect != expected
        || dispatch.read_only
        || action.high_risk && dispatch.reusable
        || !dispatch.context["working_copy_id"].is_null()
        || !dispatch.context["candidate_task_id"].is_null()
    {
        return Err(denied());
    }
    Ok(Some(if write { WRITE } else { READ }))
}

pub(super) fn recorded(op: &Value) -> bool {
    matches!(op["normalized_action"]["kind"].as_str(), Some(READ | WRITE))
}

/// A standalone authorized observation has no project snapshot to review.
/// Keep explicit task requirements and all workspace checks independent.
pub fn conversation_read(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    tool: &str,
    observation: &Value,
) -> Result<bool> {
    if lease.workspace_id.is_some() || lease.working_copy_id.is_some() {
        return Ok(false);
    }
    let Some(id) = observation["authorization_operation_id"].as_str() else {
        return Ok(false);
    };
    let op = super::get(db, id)?;
    Ok(op["status"] == "succeeded"
        && op["run_id"] == lease.run_id
        && op["generation"] == lease.generation
        && op["invocation_id"] == actor
        && op["normalized_action"]["kind"] == READ
        && op["normalized_action"]["adapter"] == tool
        && op["target"]["workspace_id"].is_null()
        && op["result"]["operation_id"] == id
        && observation["operation_id"] == id)
}

pub(super) fn scope(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    tool: &str,
    args: &Value,
    target: &Value,
    operation_key: &str,
) -> Result<FileScope> {
    let requested = local(args)?;
    let root = Path::new(target["root"].as_str().ok_or_else(denied)?);
    let relative = target["relative_path"].as_str().ok_or_else(denied)?;
    let access = if writable(tool)? { "write" } else { "read" };
    if !root.is_absolute()
        || target["path"] != json!(requested)
        || target["access"] != access
        || target["workspace_id"] != json!(lease.workspace_id)
        || target["path_key"] != json!(key(&requested))
        || target["root_device"].as_u64().is_none()
        || target["root_inode"].as_u64().is_none_or(|v| v == 0)
        || !requested.starts_with(root)
        || root.join(relative) != requested
    {
        return Err(denied());
    }
    role(db, lease, actor, operation_key, tool, &requested)
}

/// External paths can be shared by otherwise disjoint workspaces. Compare
/// across every owner in the single writer transaction. The colon prefix
/// cannot be a legal project-relative file name.
pub(super) fn reserve(db: &Connection, lease: &Lease, op: &Value) -> Result<bool> {
    let workspace = lease.workspace_id.as_deref().ok_or_else(denied)?;
    let development = lease.configuration["development_id"]
        .as_str()
        .ok_or_else(denied)?;
    let path = op["target"]["path_key"].as_str().ok_or_else(denied)?;
    let name = reservation(path);
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_write_owners WHERE development_id<>?1 AND
           (path_key=?2 OR instr(?2||'/',path_key||'/')=1 OR instr(path_key||'/',?2||'/')=1)
         UNION ALL SELECT 1 FROM zeek_operations WHERE status IN ('running','unknown')
           AND json_extract(snapshot_json,'$.normalized_action.kind')='external_file'
           AND json_extract(snapshot_json,'$.target.path_key')=?3 LIMIT 1",
        )?
        .exists(params![development, name, path])?
    {
        return Ok(false);
    }
    db.execute(
        "INSERT INTO zeek_write_owners(workspace_id,path_key,development_id,operation_id)
         VALUES(?,?,?,?) ON CONFLICT(workspace_id,path_key) DO NOTHING",
        params![
            workspace,
            name,
            development,
            op["id"].as_str().ok_or_else(denied)?
        ],
    )?;
    Ok(true)
}
