//! A declared command may modify one disposable tree. Its permit never
//! authorizes a host command or directly authorizes live file writes.
use super::{Dispatch, Owner, ReviewedCall};
use crate::{
    Call, Error, Result, configuration, delegations,
    execution::{self, Lease},
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use zeekagent_security::{Effect, FileEffect, FileScope, PathTarget, PermissionLevel, Targets};
use zeekagent_tools::Request;
mod publication;
pub use publication::Publication;
#[cfg(windows)]
pub use publication::begin;
pub(super) use publication::validate_file;

fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "This command cannot access or publish the declared paths.",
    )
}

fn changed() -> Error {
    super::conflict("The authorized command snapshot or declared outputs changed.")
}

/// Re-read only successfully published leaves from the live project for
/// independent review. A private input/output tree is never review evidence.
pub fn published(db: &Connection, lease: &Lease) -> Result<Vec<String>> {
    let mut query=db.prepare_cached(
        "SELECT DISTINCT i.path FROM zeek_operations f
         JOIN zeek_file_intents i ON i.operation_id=f.id
         JOIN zeek_operations b ON b.id=json_extract(f.snapshot_json,'$.target.command_publication_id')
         JOIN zeek_operations s ON s.id=json_extract(b.snapshot_json,'$.normalized_action.source_operation_id')
         JOIN zeek_invocations a ON a.id=json_extract(s.snapshot_json,'$.invocation_id')
         WHERE f.run_id=? AND f.generation=? AND b.run_id=f.run_id AND s.run_id=f.run_id
           AND b.generation=f.generation AND s.generation=f.generation AND a.generation=f.generation
           AND a.run_id=f.run_id AND a.parent_id IS NULL AND json_extract(a.snapshot_json,'$.kind')='main_agent'
           AND f.status='succeeded' AND b.status='succeeded' AND s.status='succeeded'
           AND json_extract(s.snapshot_json,'$.normalized_action.execution_scope')='command_snapshot'
           AND json_extract(s.snapshot_json,'$.execution_context.working_copy_id')=?
           AND json_extract(b.snapshot_json,'$.normalized_action.kind')='command_publication'
           AND json_extract(f.snapshot_json,'$.result.digest')=i.after_digest
           AND json_extract(f.snapshot_json,'$.result.path')=i.path
           AND EXISTS(SELECT 1 FROM json_each(b.snapshot_json,'$.result.published_paths') p WHERE p.value=i.path)
         ORDER BY i.path"
    )?;
    Ok(query
        .query_map(
            params![lease.run_id, lease.generation, lease.working_copy_id],
            |row| row.get(0),
        )?
        .collect::<rusqlite::Result<Vec<_>>>()?)
}

/// A partial or generated tree is not a verified capture of the live
/// project. Never issue a current-state evidence pin for these snapshots.
pub fn retain(
    db: &Connection,
    lease: &Lease,
    snapshot: &str,
    operation: Option<&str>,
) -> Result<()> {
    let kind = if operation.is_some() {
        "operation"
    } else {
        "command_snapshot"
    };
    if db.execute(
        "UPDATE zeek_retention_pins SET owner_kind=?,owner_id=?,reason='Isolated command tree'
         WHERE target_kind='snapshot' AND target_id=? AND owner_kind='run' AND owner_id=?
           AND EXISTS(SELECT 1 FROM zeek_capture_links c WHERE c.snapshot_id=? AND c.run_id=?
             AND c.generation=? AND c.working_copy_id=? AND c.stage='current')",
        params![
            kind,
            operation.unwrap_or(&lease.run_id),
            snapshot,
            lease.run_id,
            snapshot,
            lease.run_id,
            lease.generation,
            lease.working_copy_id
        ],
    )? != 1
    {
        return Err(changed());
    }
    Ok(())
}

#[derive(Clone, Eq, PartialEq)]
pub struct View {
    pub files: FileScope,
    pub excluded: BTreeSet<String>,
    pub tasks: BTreeSet<String>,
    pub writes: Vec<String>,
}

impl View {
    pub fn digest(&self) -> Result<String> {
        super::digest(&json!([self.files, self.excluded, self.tasks, self.writes]))
    }
}

fn checked(arguments: &Value) -> Result<Vec<String>> {
    let writes: Vec<String> =
        serde_json::from_value(arguments["write_paths"].clone()).map_err(|_| denied())?;
    let mut names = BTreeSet::new();
    let cwd = arguments["cwd"].as_str().unwrap_or(".");
    if arguments["background"] == true
        || arguments["sandbox_permissions"]
            .as_str()
            .unwrap_or("use_default")
            != "use_default"
        || arguments["network_targets"]
            .as_array()
            .is_some_and(|items| !items.is_empty())
        || cwd != "." && PathTarget::subtree(&cwd.replace('\\', "/")).is_err()
        || writes.len() > 256
        || writes.iter().any(|path| {
            path.contains(['[', ']'])
                || PathTarget::file(path).is_err()
                || !names.insert(path.to_lowercase())
        })
        || names.iter().any(|path| {
            path.match_indices('/')
                .any(|(i, _)| names.contains(&path[..i]))
        })
    {
        return Err(denied());
    }
    Ok(writes)
}

pub fn view(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    key: &str,
    arguments: &Value,
) -> Result<View> {
    let writes = checked(arguments)?;
    let workspace = lease.workspace_id.as_deref().ok_or_else(denied)?;
    let config = &lease.configuration;
    let development = config["development_id"].as_str().ok_or_else(denied)?;
    let invocation = execution::get_invocation(db, actor)?;
    let main = invocation["kind"] == "main_agent" && invocation["parent_id"].is_null();
    if config["execution_mode"] != "trusted_local"
        || lease.working_copy_id.is_none()
        || !main && invocation["kind"] != "subagent"
        || main && !configuration::allowed_tools(db, config)?.contains("run_shell")
        || !main && delegations::candidate_task_id(db, actor)?.is_none()
        || delegations::constraints(db, lease)?.pending()
        || db
            .prepare_cached("SELECT 1 FROM zeek_run_inputs WHERE run_id=? AND status='pending'")?
            .exists([&lease.run_id])?
    {
        return Err(denied());
    }
    let files = delegations::scoped_command(db, lease, actor, key)?;
    let mut excluded = BTreeSet::new();
    let mut tasks = BTreeSet::new();
    if main {
        let mut q = db.prepare_cached(
            "SELECT d.id,p.value FROM zeek_delegations d,json_each(d.snapshot_json,'$.contract.writable_paths') p
             WHERE d.workspace_id=? AND d.status<>'accepted'
               AND coalesce(json_extract(d.snapshot_json,'$.result.main_takeover'),0)=0
               AND coalesce(json_extract(d.snapshot_json,'$.result.steering_retired'),0)=0
               AND (d.development_id=? OR d.status NOT IN ('failed','cancelled'))"
        )?;
        for item in q.query_map(params![workspace, development], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
        })? {
            let (id, path) = item?;
            tasks.insert(id);
            excluded.insert(path.to_lowercase());
        }
    }
    let mut peers = db.prepare_cached(
        "SELECT path_key FROM zeek_write_owners WHERE workspace_id=? AND development_id<>?
         AND path_key NOT LIKE ':external:%'",
    )?;
    for item in peers.query_map(params![workspace, development], |r| r.get::<_, String>(0))? {
        let path = item?;
        if path == "*" {
            return Err(denied());
        }
        excluded.insert(path.to_lowercase());
    }
    for path in &writes {
        if !files.readable(path)
            || excluded.contains(&path.to_lowercase())
            || ![FileEffect::Create, FileEffect::Write, FileEffect::Delete]
                .into_iter()
                .any(|effect| files.writable(path, effect, false))
        {
            return Err(denied());
        }
    }
    Ok(View {
        files,
        excluded,
        tasks,
        writes,
    })
}

pub fn preflight(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    actor: &str,
    key: &str,
    request: &Request,
) -> Result<(Option<ReviewedCall>, View)> {
    if request.name != "run_shell"
        || execution::effective_permission(db, req, lease)? < PermissionLevel::WorkspaceFull
    {
        return Err(denied());
    }
    let review = if execution::get_invocation(db, actor)?["kind"] == "main_agent" {
        Some(ReviewedCall::load(db, lease, actor, key, request)?)
    } else {
        None
    };
    let selected = review.as_ref().map_or(request, ReviewedCall::request);
    let key = review.as_ref().map_or(key, ReviewedCall::key);
    let view = view(db, lease, actor, key, &selected.arguments)?;
    Ok((review, view))
}

pub(super) fn selected(dispatch: &Dispatch<'_>, review: Option<&ReviewedCall>) -> Result<bool> {
    let p = dispatch.proposal;
    if p.tool != "run_shell" || dispatch.arguments.get("write_paths").is_none() {
        if !dispatch.target["command_view"].is_null() {
            return Err(denied());
        }
        return Ok(false);
    }
    if dispatch.read_only
        || dispatch.reusable
        || p.high_risk
        || p.effect != (Effect::WorkspaceCommand { read_only: false })
        || p.targets != Targets::AllInside
        || dispatch.context["mode"] != "trusted_local"
        || dispatch.target["command_view"].as_str().is_none()
        || dispatch.context["manifest_digest"] != dispatch.target["input_digest"]
        || dispatch.context["snapshot_id"] != dispatch.target["input_snapshot_id"]
        || dispatch.context["candidate_task_id"].is_null() != review.is_some()
    {
        return Err(denied());
    }
    if let Some(review) = review {
        let mut reviewed = review.request().arguments.clone();
        if reviewed.get("timeout_seconds").is_none() {
            reviewed["timeout_seconds"] = dispatch.arguments["timeout_seconds"].clone();
        }
        if reviewed != dispatch.arguments {
            return Err(denied());
        }
    }
    Ok(true)
}

pub(super) fn scope(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    tool: &str,
    arguments: &Value,
    target: &Value,
    key: &str,
) -> Result<FileScope> {
    let profile = view(db, lease, actor, key, arguments)?;
    if tool!="run_shell" || target["command_view"]!=profile.digest()?
        || target["input_digest"].as_str().is_none()
        || !db.prepare_cached(
            "SELECT 1 FROM zeek_capture_links c JOIN zeek_snapshots s ON c.snapshot_id=s.id
             WHERE c.snapshot_id=? AND c.run_id=? AND c.generation=? AND c.working_copy_id=? AND c.stage='current'
               AND s.workspace_id=? AND json_extract(s.snapshot_json,'$.manifest.digest')=?"
        )?.exists(params![
            target["input_snapshot_id"].as_str(),lease.run_id,lease.generation,lease.working_copy_id,
            lease.workspace_id,target["input_digest"].as_str(),
        ])?
    {
        return Err(changed());
    }
    Ok(profile.files)
}

pub(super) fn describe(action: &mut Value, target: &Value) {
    action["execution_scope"] = json!("command_snapshot");
    action["write_paths"] = action["arguments"]["write_paths"].clone();
    action["before_snapshot_id"] = target["input_snapshot_id"].clone();
    action["after_snapshot_id"] = target["output_snapshot_id"].clone();
    action["snapshot_digest"] = target["input_digest"].clone();
    action["integrated_input"] = target["integrated_input"].clone();
    action["excluded_task_ids"] = target["excluded_task_ids"].clone();
}

pub(super) fn reserve(db: &Connection, lease: &Lease, op: &Value) -> Result<()> {
    let id = op["id"].as_str().ok_or_else(changed)?;
    for path in checked(&op["normalized_action"]["arguments"])? {
        if !super::files::reserve(db, lease, &path, id)? {
            return Err(changed());
        }
    }
    db.execute(
        "INSERT OR IGNORE INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
         VALUES('snapshot',?,'operation',?,'Isolated command inputs')",
        params![op["target"]["input_snapshot_id"].as_str(),id],
    )?;
    Ok(())
}

/// Reuse the immutable snapshot identities when approval retries the same
/// request. Freshly captured content must still have the reviewed digest.
pub fn identities(
    db: &Connection,
    lease: &Lease,
    key: &str,
    fresh: &str,
    digest: &str,
) -> Result<(String, String)> {
    let Some(op) = super::registered(db, Owner::Run(lease), key)? else {
        return Ok((fresh.to_owned(), crate::new_id("snapshot")));
    };
    if op["status"] != "not_started"
        || op["normalized_action"]["execution_scope"] != "command_snapshot"
        || op["target"]["input_digest"] != digest
    {
        return Err(changed());
    }
    Ok((
        op["target"]["input_snapshot_id"]
            .as_str()
            .ok_or_else(changed)?
            .to_owned(),
        op["target"]["output_snapshot_id"]
            .as_str()
            .ok_or_else(changed)?
            .to_owned(),
    ))
}
