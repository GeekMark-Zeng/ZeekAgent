//! Repository reads are constrained by the current file scope. Mutations
//! always require an explicit, non-reusable approval on the exact native
//! proposal. The HTTP user's Git job is intentionally a separate entry point.
use super::{Dispatch, Owner};
use crate::{
    Error, Result, Store, artifacts, configuration,
    execution::{self, Lease},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{collections::BTreeSet, sync::Arc};
use zeekagent_security::{Effect, Targets};

fn changed() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The repository, approval or workspace ownership changed.",
    )
}
fn field<'a>(v: &'a Value, key: &str) -> Result<&'a str> {
    v[key]
        .as_str()
        .filter(|v| !v.is_empty())
        .ok_or_else(changed)
}

pub fn access(db: &Connection, lease: &Lease) -> Result<(bool, bool)> {
    if lease.working_copy_id.is_none() {
        return Ok((false, false));
    }
    Ok(db
        .prepare_cached(
            "SELECT w.vcs_kind='git',
        json_extract(c.snapshot_json,'$.kind')='worktree' AND
        json_extract(c.snapshot_json,'$.root_path')=w.canonical_root
        FROM zeek_working_copies c JOIN zeek_workspaces w ON w.id=c.workspace_id
        WHERE c.id=? AND c.workspace_id=? AND c.session_id=? AND c.status='ready'
        AND c.capture_job_id IS NULL AND w.archived_at IS NULL AND w.deleted_at IS NULL",
        )?
        .query_row(
            params![lease.working_copy_id, lease.workspace_id, lease.session_id],
            |r| Ok((r.get::<_, bool>(0)?, r.get::<_, bool>(1)?)),
        )
        .optional()?
        .unwrap_or_default())
}

pub async fn baseline(store: &Store, lease: Arc<Lease>) -> Result<BTreeSet<String>> {
    let root = store.directory().to_owned();
    store.read(move|db|{
        if access(db,&lease)?!=(true,true){return Err(changed())}
        let id:String=db.prepare_cached("SELECT p.target_id FROM zeek_working_copies c
            JOIN zeek_retention_pins p ON p.target_id=json_extract(c.snapshot_json,'$.base_snapshot_id')
              AND p.target_kind='snapshot' AND p.owner_kind='working_copy' AND p.owner_id=c.id
            WHERE c.id=? AND c.workspace_id=? AND c.session_id=?")?
            .query_row(params![lease.working_copy_id,lease.workspace_id,lease.session_id],|r|r.get(0))
            .optional()?.ok_or_else(changed)?;
        let m=execution::changesets::baseline(db,&id,lease.workspace_id.as_deref().ok_or_else(changed)?)?;
        let n=m["byte_length"].as_u64().ok_or_else(changed)?;
        let bytes=artifacts::load_blob(&root,field(&m,"digest")?,n,64*1024*1024)?;
        let manifest:Value=serde_json::from_slice(&bytes)?;
        let mut names=BTreeSet::new();
        for file in manifest["files"].as_array().ok_or_else(changed)?{
            let path=field(file,"path")?;
            if !names.insert(path.to_string()){return Err(changed())}
        }
        Ok(names)
    }).await
}

fn mutation(tool: &str) -> bool {
    zeekagent_tools::GIT_PROPOSALS.contains(&tool)
}

fn available(
    db: &Connection,
    lease: &Lease,
    tool: &str,
    target: &Value,
    except: Option<&str>,
) -> Result<()> {
    let (can_read, can_mutate) = access(db, lease)?;
    if !can_read || !configuration::allowed_tools(db, &lease.configuration)?.contains(tool) {
        return Err(changed());
    }
    if !mutation(tool) {
        return Ok(());
    }
    if !can_mutate
        || target["workspace_id"] != json!(lease.workspace_id)
        || target["root_identity"] != lease.configuration["workspace_identity"]
    {
        return Err(changed());
    }
    let busy=db.prepare_cached("SELECT 1 FROM zeek_workspace_job_owners WHERE workspace_id=?1
        UNION ALL SELECT 1 FROM zeek_processes p JOIN zeek_working_copies c ON c.id=p.working_copy_id
         WHERE c.workspace_id=?1 AND p.status IN ('starting','running','stopping','recovery_required')
        UNION ALL SELECT 1 FROM zeek_operations o LEFT JOIN zeek_runs r ON r.id=o.run_id
         LEFT JOIN zeek_sessions s ON s.id=r.session_id
         WHERE o.id IS NOT ?2 AND o.status IN('running','unknown') AND (
           (s.workspace_id=?1 AND json_extract(o.snapshot_json,'$.execution_context.working_copy_id') IS NOT NULL)
           OR json_extract(o.snapshot_json,'$.target.common_directory')=?3 COLLATE NOCASE) LIMIT 1")?
         .exists(params![lease.workspace_id,except,field(target,"common_directory")?])?;
    if busy {
        return Err(changed());
    }
    Ok(())
}

pub(super) fn check(db: &Connection, lease: &Lease, input: &Dispatch<'_>) -> Result<()> {
    let p = input.proposal;
    if mutation(&p.tool) {
        if p.effect != Effect::GitProposal
            || input.read_only
            || input.reusable
            || input.arguments["branch"] != input.target["branch"]
            || input.arguments["expected_head"] != input.target["expected_head"]
            || execution::get_invocation(db, input.invocation)?["kind"] != "main_agent"
        {
            return Err(changed());
        }
        if p.tool == "git_commit" {
            if input.target["phase"].is_string() || p.targets != Targets::AllInside {
                return Err(changed());
            }
        } else if input.target["phase"] != "read_remote_head" {
            let proof = observation(
                db,
                lease,
                input.invocation,
                input.key,
                &p.tool,
                &input.arguments,
            )?
            .ok_or_else(changed)?;
            let mut expected = proof["target"].clone();
            expected
                .as_object_mut()
                .ok_or_else(changed)?
                .remove("phase");
            expected["remote_head"] = proof["result"]["remote_head"].clone();
            if expected != input.target {
                return Err(changed());
            }
        }
    } else if zeekagent_tools::GIT_READS.contains(&p.tool.as_str()) {
        if !matches!(
            p.effect,
            Effect::Git {
                read_only: true,
                ..
            }
        ) || p.targets != Targets::AllInside
        {
            return Err(changed());
        }
    } else {
        if matches!(p.effect, Effect::GitProposal | Effect::Git { .. }) {
            return Err(changed());
        }
        return Ok(());
    }
    available(db, lease, &p.tool, &input.target, None)
}

pub(super) fn current(db: &Connection, lease: &Lease, op: &Value) -> Result<()> {
    let tool = field(&op["normalized_action"], "adapter")?;
    if mutation(tool) || zeekagent_tools::GIT_READS.contains(&tool) {
        available(db, lease, tool, &op["target"], Some(field(op, "id")?))?;
    }
    Ok(())
}

pub fn probe_key(key: &str) -> String {
    format!("{key}/read-remote-head")
}

pub fn observation(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    key: &str,
    tool: &str,
    args: &Value,
) -> Result<Option<Value>> {
    if !matches!(tool, "git_pull" | "git_push") {
        return Err(changed());
    }
    let Some(op) = super::registered(db, Owner::Run(lease), &probe_key(key))? else {
        return Ok(None);
    };
    if op["generation"] != lease.generation
        || op["invocation_id"] != actor
        || op["permission_epoch"] != execution::permission_revision(db, &lease.session_id)?
        || op["normalized_action"]["tool"] != tool
        || op["normalized_action"]["arguments"] != *args
        || op["target"]["phase"] != "read_remote_head"
        || op["target"]["workspace_id"] != json!(lease.workspace_id)
    {
        return Err(changed());
    }
    if op["status"] == "not_started" {
        return Ok(None);
    }
    if op["status"]!="succeeded"||!op["result"]["remote_head"].is_string()||!db.prepare_cached(
        "SELECT 1 FROM zeek_effect_permits p JOIN zeek_approvals a ON a.id=p.approval_id
         AND a.operation_id=p.operation_id WHERE p.operation_id=? AND p.invocation_id=? AND a.status='approved'")?
        .exists(params![op["id"].as_str(),actor])?{
        return Err(changed())
    }
    Ok(Some(op))
}
