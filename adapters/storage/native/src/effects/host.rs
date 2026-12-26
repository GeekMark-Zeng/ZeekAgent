//! Crossing the command boundary is a separate, non-delegable operation.
//! Approval never changes the session's automatic authority.
use super::{Dispatch, ReviewedCall, external};
use crate::{
    Call, Error, Result, configuration,
    execution::{self, Lease},
};
use rusqlite::Connection;
use serde_json::Value;
use std::path::{Path, PathBuf};
use zeekagent_security::{Effect, FileScope, PermissionLevel, Targets};
use zeekagent_tools::Request;

fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "This task cannot request access outside the command sandbox.",
    )
}

pub fn requested(args: &Value) -> bool {
    args["sandbox_permissions"] == "require_escalated"
        || args["cwd"]
            .as_str()
            .is_some_and(|path| Path::new(path).is_absolute())
}

#[cfg(windows)]
fn absolute(raw: &str) -> Result<PathBuf> {
    zeekagent_sandbox::ExternalTarget::local_path(raw).map_err(|_| denied())
}

#[cfg(not(windows))]
fn absolute(_: &str) -> Result<PathBuf> {
    Err(denied())
}

/// Only strip the exact bound working copy. The sandbox will pin every
/// component from this root again during preparation and launch.
fn bind_cwd(db: &Connection, lease: &Lease, args: &mut Value) -> Result<()> {
    if let Some(raw) = args["cwd"].as_str().filter(|v| Path::new(v).is_absolute()) {
        let path = absolute(raw)?;
        if let Some(relative) = external::workspace_cwd(db, lease, &path)? {
            let cwd = relative.to_str().ok_or_else(denied)?;
            args["cwd"] = Value::from(if cwd.is_empty() { "." } else { cwd });
        }
    }
    Ok(())
}

fn role(db: &Connection, lease: &Lease, actor: &str, args: &Value) -> Result<()> {
    let owner = execution::get_invocation(db, actor)?;
    if !external::eligible(lease)
        || lease.workspace_id.is_none()
        || lease.working_copy_id.is_none()
        || !lease.configuration["mandate"].is_null()
        || owner["kind"] != "main_agent"
        || !owner["parent_id"].is_null()
        || !owner["task_id"].is_null()
        || !configuration::allowed_tools(db, &lease.configuration)?.contains("run_shell")
        || args["sandbox_permissions"] == "require_escalated"
            && args["justification"]
                .as_str()
                .is_none_or(|v| v.trim().is_empty())
    {
        return Err(denied());
    }
    if let Some(cwd) = args["cwd"].as_str().filter(|v| Path::new(v).is_absolute()) {
        external::permitted_path(db, &absolute(cwd)?)?;
    }
    Ok(())
}

/// Resolve the original immutable call and each user replacement against
/// the same working copy. Only the original can be admitted without review.
pub fn preflight(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    actor: &str,
    key: &str,
    request: &Request,
) -> Result<(Option<ReviewedCall>, Request)> {
    if request.name != "run_shell"
        || !requested(&request.arguments)
        || execution::effective_permission(db, req, lease)? < PermissionLevel::WorkspaceFull
    {
        return Err(denied());
    }
    let mut bound = request.clone();
    bind_cwd(db, lease, &mut bound.arguments)?;
    if !requested(&bound.arguments) {
        return Ok((None, bound));
    }
    let review = ReviewedCall::load(db, lease, actor, key, request)?;
    if review.edited() {
        bound = review.request().clone();
        bind_cwd(db, lease, &mut bound.arguments)?;
    }
    role(db, lease, actor, &bound.arguments)?;
    Ok((Some(review), bound))
}

pub(super) fn validate(
    dispatch: &Dispatch<'_>,
    review: Option<&ReviewedCall>,
    scope: &FileScope,
) -> Result<bool> {
    let p = dispatch.proposal;
    let shell = matches!(p.effect, Effect::Shell { .. });
    if !shell && p.tool != "run_shell" {
        return Ok(false);
    }
    if !shell && !requested(&dispatch.arguments) {
        return Ok(false);
    }
    let call = review.ok_or_else(denied)?;
    let mut expected = call.request().arguments.clone();
    if expected["cwd"] != dispatch.arguments["cwd"] {
        // The editable request retains the absolute name. The host approval
        // must resolve to that exact pinned directory after normalization.
        let original = absolute(expected["cwd"].as_str().ok_or_else(denied)?)?;
        if dispatch.target["resolved_cwd"] != serde_json::json!(original)
            || dispatch.target["cwd"] != dispatch.arguments["cwd"]
        {
            return Err(denied());
        }
        expected["cwd"] = dispatch.arguments["cwd"].clone();
    }
    if expected.get("timeout_seconds").is_none() {
        expected["timeout_seconds"] = dispatch.arguments["timeout_seconds"].clone();
    }
    if expected != dispatch.arguments
        || p.tool != "run_shell"
        || p.effect != (Effect::Shell { read_only: false })
        || p.targets != Targets::IncludesExternal
        || !p.high_risk
        || !requested(&dispatch.arguments)
        || dispatch.reusable
        || dispatch.read_only
        || *scope != FileScope::default()
        || !dispatch.context["candidate_task_id"].is_null()
        || !requested(&call.request().arguments)
    {
        return Err(denied());
    }
    Ok(true)
}

pub(super) fn recorded(op: &Value) -> bool {
    op["normalized_action"]["kind"] == "host_command"
}

pub(super) fn current(db: &Connection, lease: &Lease, op: &Value) -> Result<()> {
    let action = &op["normalized_action"];
    if action["adapter"] != "run_shell"
        || action["execution_scope"] != "native"
        || action["high_risk"] != true
        || action["read_only_actor"] != false
        || !requested(&action["arguments"])
        || action["scope_digest"] != super::digest(&serde_json::json!(FileScope::default()))?
    {
        return Err(denied());
    }
    if let Some(cwd) = action["arguments"]["cwd"].as_str() {
        let resolved = action["resolved_cwd"].as_str().ok_or_else(denied)?;
        if Path::new(cwd).is_absolute() {
            external::permitted_path(db, Path::new(resolved))?;
        } else if external::workspace_cwd(db, lease, Path::new(resolved))?.is_none() {
            return Err(denied());
        }
    }
    role(
        db,
        lease,
        op["invocation_id"].as_str().ok_or_else(denied)?,
        &action["arguments"],
    )
}

pub(super) fn describe(action: &mut Value, target: &Value) -> Result<()> {
    let binary = target["resolved_program"].as_str().ok_or_else(denied)?;
    let cwd = target["resolved_cwd"].as_str().ok_or_else(denied)?;
    if !Path::new(binary).is_absolute() || !Path::new(cwd).is_absolute() {
        return Err(denied());
    }
    action["kind"] = "host_command".into();
    action["execution_scope"] = "native".into();
    action["resolved_cwd"] = cwd.into();
    if action["arguments"]["program"].is_string() {
        let mut argv = vec![Value::from(binary)];
        if let Some(args) = action["arguments"]["argv"].as_array() {
            argv.extend_from_slice(args);
        }
        action["argv"] = Value::Array(argv);
    }
    Ok(())
}
