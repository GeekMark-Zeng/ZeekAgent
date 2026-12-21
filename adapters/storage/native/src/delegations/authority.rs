//! Resolve every child tool against the current parent and the immutable
//! assignment. No caller-supplied list of capabilities is an authority.
use super::*;
use crate::configuration;
use core_task::{Constraints, Mandate, Policy, Template};
use std::collections::BTreeSet;
use zeekagent_security::{FileEffect, FileScope, PathTarget, PermissionLevel};

pub(super) fn identity(lease: &Lease) -> String {
    lease.configuration["development_id"]
        .as_str()
        .map(String::from)
        .unwrap_or_else(|| format!("turn:{}", lease.turn_id))
}

pub fn constraints(db: &Connection, lease: &Lease) -> Result<Constraints> {
    let key = identity(lease);
    let row: Option<(String, String)> = db
        .prepare_cached(
            "SELECT session_id,snapshot_json FROM zeek_task_constraints WHERE scope_id=?",
        )?
        .query_row([&key], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?;
    let Some((session, raw)) = row else {
        return Constraints::new(&key).map_err(translate);
    };
    let state: Constraints = serde_json::from_str(&raw)?;
    if session != lease.session_id || state.scope_id != key {
        return Err(conflict());
    }
    state.validate().map_err(translate)?;
    Ok(state)
}

fn put(db: &Connection, lease: &Lease, prior: &Constraints, next: &Constraints) -> Result<()> {
    if next.scope_id != prior.scope_id
        || next.revision != prior.revision.checked_add(1).ok_or_else(conflict)?
    {
        return Err(stale());
    }
    if db.execute(
        "INSERT INTO zeek_task_constraints(scope_id,session_id,snapshot_json) VALUES(?1,?2,?3)
         ON CONFLICT(scope_id) DO UPDATE SET snapshot_json=excluded.snapshot_json
          WHERE session_id=?2 AND coalesce(json_extract(snapshot_json,'$.revision'),0)=?4",
        params![
            next.scope_id,
            lease.session_id,
            serde_json::to_string(next)?,
            prior.revision
        ],
    )? != 1
    {
        return Err(stale());
    }
    Ok(())
}

pub fn track_instruction(db: &Connection, req: &Call, lease: &Lease, message: &str) -> Result<u64> {
    execution::validate_lease(db, req, lease)?;
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_messages WHERE id=? AND role='user' AND owner_session_id=?
          AND turn_id=? AND status='completed'",
        )?
        .exists([message, &lease.session_id, &lease.turn_id])?
    {
        return Err(forbidden());
    }
    let prior = constraints(db, lease)?;
    if prior
        .inputs
        .iter()
        .any(|item| item.id == message && item.run_id == lease.run_id)
    {
        return Ok(prior.revision);
    }
    let mut next = prior.clone();
    next.append(core_task::Source {
        kind: core_task::SourceKind::UserExcerpt,
        id: message.into(),
        run_id: lease.run_id.clone(),
    })
    .map_err(translate)?;
    put(db, lease, &prior, &next)?;
    Ok(next.revision)
}

pub fn decide_constraint(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    revision: u64,
    decision: core_task::ScopeDecision,
) -> Result<Constraints> {
    execution::validate_lease(db, req, lease)?;
    let prior = constraints(db, lease)?;
    let sources = pending_sources(db, lease, &prior)?;
    let next = prior
        .apply(revision, &sources, decision)
        .map_err(translate)?;
    put(db, lease, &prior, &next)?;
    Ok(next)
}

/// Only materialized user messages on this turn may change task boundaries.
/// Tool output, examples, and coordinator instructions are never user grants.
pub fn track_inputs(db: &Connection, req: &Call, lease: &Lease) -> Result<Constraints> {
    execution::validate_lease(db, req, lease)?;
    let mut prior = constraints(db, lease)?;
    let mut query = db.prepare_cached(
        "SELECT id FROM zeek_messages WHERE owner_session_id=? AND turn_id=? AND role='user'
          AND status='completed' AND invocation_id IS NULL AND attempt_id IS NULL ORDER BY rowid",
    )?;
    let seen = prior
        .inputs
        .iter()
        .map(|s| s.id.clone())
        .collect::<BTreeSet<_>>();
    for row in query.query_map([&lease.session_id, &lease.turn_id], |r| {
        r.get::<_, String>(0)
    })? {
        let id = row?;
        if seen.contains(&id) {
            continue;
        }
        let mut next = prior.clone();
        next.append(core_task::Source {
            kind: core_task::SourceKind::UserExcerpt,
            id,
            run_id: lease.run_id.clone(),
        })
        .map_err(translate)?;
        put(db, lease, &prior, &next)?;
        prior = next;
    }
    Ok(prior)
}

pub fn pending_sources(
    db: &Connection,
    lease: &Lease,
    prior: &Constraints,
) -> Result<std::collections::BTreeMap<String, String>> {
    if prior.scope_id != identity(lease) {
        return Err(forbidden());
    }
    let mut sources = std::collections::BTreeMap::new();
    for entry in prior
        .inputs
        .iter()
        .rev()
        .take(prior.sequence.saturating_sub(prior.processed) as usize)
    {
        if entry.kind != core_task::SourceKind::UserExcerpt {
            return Err(forbidden());
        }
        let (raw, hash): (String, String) = db
            .prepare_cached(
                "SELECT m.content_json,m.content_digest FROM zeek_messages m JOIN zeek_runs r
                ON r.id=?3 AND r.turn_id=m.turn_id AND r.session_id=m.owner_session_id
                JOIN zeek_config_snapshots t ON t.id=r.config_snapshot_id
                WHERE m.id=?1 AND m.role='user' AND m.owner_session_id=?2 AND m.status='completed'
                AND m.invocation_id IS NULL AND m.attempt_id IS NULL
                AND (r.id=?4 OR json_extract(t.snapshot_json,'$.development_id')=?5)",
            )?
            .query_row(
                [
                    &entry.id,
                    &lease.session_id,
                    &entry.run_id,
                    &lease.run_id,
                    &prior.scope_id,
                ],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )?;
        let blocks: Value = serde_json::from_str(&raw)?;
        if digest(&blocks) != hash {
            return Err(conflict());
        }
        let text = blocks
            .as_array()
            .ok_or_else(conflict)?
            .iter()
            .filter(|b| b["type"] == "text")
            .filter_map(|b| b["text"].as_str())
            .collect::<Vec<_>>()
            .join("\n");
        sources.insert(entry.id.clone(), text);
    }
    Ok(sources)
}

pub fn artifact_allowed(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    artifact: &str,
) -> Result<bool> {
    let invocation = execution::get_invocation(db, actor)?;
    if invocation["run_id"] != lease.run_id
        || invocation["generation"] != lease.generation
        || invocation["status"] != "running"
    {
        return Ok(false);
    }
    if invocation["kind"] != "subagent" {
        return Ok(true);
    }
    let (task, binding, _) = verified_child(db, lease, actor)?;
    let c = &task["contract"];
    Ok(binding.tools.contains("read_artifact")
        && (c["input_artifact_ids"]
            .as_array()
            .is_some_and(|a| a.iter().any(|v| v == artifact))
            || c["images"]
                .as_array()
                .is_some_and(|a| a.iter().any(|v| v["artifact_id"] == artifact))))
}

pub(super) fn live_parent(
    db: &Connection,
    lease: &Lease,
    parent: &str,
) -> Result<BTreeSet<String>> {
    let actor = execution::get_invocation(db, parent)?;
    if actor["run_id"] != lease.run_id
        || actor["generation"] != lease.generation
        || actor["status"] != "running"
        || actor["kind"] != "main_agent"
        || !actor["parent_id"].is_null()
        || lease.configuration["harness"]["mode"] != "standard"
        || lease.configuration["agent_binding"]["definition"]["delegation"]["enabled"] != true
    {
        return Err(forbidden());
    }
    configuration::allowed_tools(db, &lease.configuration)
}

fn admitted_files(
    db: &Connection,
    lease: &Lease,
    contract: &TaskContract,
) -> Result<(BTreeSet<String>, BTreeSet<String>)> {
    let input: String = db
        .prepare_cached(
            "SELECT input_json FROM zeek_turns WHERE id=? AND session_id=? AND effective_run_id=?",
        )?
        .query_row([&lease.turn_id, &lease.session_id, &lease.run_id], |r| {
            r.get(0)
        })?;
    let input: Value = serde_json::from_str(&input)?;
    let images = input["content_blocks"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|item| item["type"] == "image")
        .filter_map(|item| item["artifact_id"].as_str().map(String::from))
        .collect::<BTreeSet<_>>();
    let mut available = BTreeSet::new();
    for id in contract.input_artifact_ids.iter().chain(images.iter()) {
        let artifact = crate::artifacts::get(db, id)?;
        let src = &artifact["origin"];
        let allowed = images.contains(id)
            || input["attachments"]
                .as_array()
                .is_some_and(|a| a.iter().any(|s| s == id))
            || src["run_id"] == lease.run_id
                && src["session_id"] == lease.session_id
                && src["generation"] == lease.generation
                && src["purpose"] == "evidence"
                && src["operation_id"].is_string()
                && src.get("file_state").is_none()
                && src.get("snapshot_id").is_none();
        if !allowed || artifact["status"] != "ready" {
            return Err(forbidden());
        }
        available.insert(id.clone());
    }
    Ok((available, images))
}

pub(super) fn mandate(
    db: &Connection,
    lease: &Lease,
    parent: &str,
    contract: &TaskContract,
) -> Result<(Mandate, FileScope)> {
    let tools = live_parent(db, lease, parent)?;
    if !tools.contains("start_agent_task") {
        return Err(forbidden());
    }
    let definition = &lease.configuration["agent_binding"]["definition"];
    let mut granted =
        serde_json::from_value::<PermissionLevel>(lease.configuration["permission_level"].clone())?;
    let session:String=db.prepare_cached(
        "SELECT permission_level FROM zeek_sessions WHERE id=? AND archived_at IS NULL AND deleted_at IS NULL"
    )?.query_row([&lease.session_id],|r|r.get(0))?;
    granted = granted.min(serde_json::from_value(json!(session))?);
    if let Some(level) = lease.run["execution_limit"].get("permission_level") {
        granted = granted.min(serde_json::from_value(level.clone())?)
    }
    let root = constraints(db, lease)?
        .restrict(FileScope::default())
        .map_err(translate)?;
    let model = field(&lease.configuration, "model_ref")?;
    let template = if let Some(request) = contract.template_ref.as_deref() {
        let id = lease.workspace_id.as_deref();
        let chosen = configuration::bind_template(db, id, request)?;
        let approved = definition["delegation"]["template_refs"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|s| s.as_str())
            .any(|key| {
                configuration::bind_template(db, id, key).is_ok_and(|b| b["id"] == chosen["id"])
            });
        if !approved
            || chosen["definition"]["model_ref"]
                .as_str()
                .is_some_and(|other| other != model)
        {
            return Err(forbidden());
        }
        Some(Template {
            reference: request.into(),
            digest: digest(&chosen),
            permission: serde_json::from_value(chosen["definition"]["permission"].clone())?,
            tools: serde_json::from_value(chosen["effective_tools"].clone())?,
        })
    } else {
        None
    };
    let (readable_artifacts, input_images) = admitted_files(db, lease, contract)?;
    let policy = Policy {
        standard: true,
        enabled: true,
        parent_depth: 0,
        permission: granted,
        tools,
        template_refs: template.iter().map(|e| e.reference.clone()).collect(),
        model_ref: model.into(),
        definition_digest: digest(&lease.configuration["agent_binding"]),
        readable_artifacts,
        input_images,
        files: root.clone(),
    };
    let binding = policy
        .admit(contract, template.as_ref())
        .map_err(translate)?;
    Ok((binding, contract.restrict(root).map_err(translate)?))
}

pub(super) fn verified_child(
    db: &Connection,
    lease: &Lease,
    invocation: &str,
) -> Result<(Value, Mandate, FileScope)> {
    let (id,parent,raw,expected):(String,String,String,String)=db.prepare_cached(
        "SELECT d.id,d.parent_id,d.mandate_json,d.admitted_digest FROM zeek_delegations d
         JOIN zeek_runs r ON r.id=d.run_id AND r.session_id=d.session_id AND r.generation=d.generation
         JOIN zeek_sessions s ON s.id=r.session_id AND s.working_copy_id IS d.working_copy_id
          AND s.workspace_id IS d.workspace_id AND s.permission_revision=d.permission_revision
         WHERE d.invocation_id=? AND d.status='running' AND d.lease_token IS NOT NULL
           AND r.id=? AND r.worker_owner=? AND r.generation=? AND r.status='running'
           AND d.development_id=? AND s.id=?"
    )?.query_row(params![invocation,lease.run_id,lease.token,lease.generation,identity(lease),lease.session_id],
        |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional()?.ok_or_else(forbidden)?;
    let task = get(db, &id)?;
    let contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
    let (active, files) = mandate(db, lease, &parent, &contract)?;
    if serde_json::from_str::<Mandate>(&raw)? != active
        || digest(&json!(active)) != expected
        || task["admission_digest"] != expected
    {
        return Err(forbidden());
    }
    for source in &contract.depends_on {
        let prior = get(db, source)?;
        if prior["status"] != "accepted"
            || prior["development_id"] != task["development_id"]
            || prior["revision"] != task["result"]["dependencies"][source]
        {
            return Err(conflict());
        }
    }
    Ok((task, active, files))
}

pub fn guard(db: &Connection, lease: &Lease, invocation: &str, tool: &str) -> Result<FileScope> {
    guard_keyed(db, lease, invocation, tool, "")
}

pub fn guard_keyed(
    db: &Connection,
    lease: &Lease,
    invocation: &str,
    tool: &str,
    key: &str,
) -> Result<FileScope> {
    let actor = execution::get_invocation(db, invocation)?;
    if actor["run_id"] != lease.run_id
        || actor["generation"] != lease.generation
        || actor["status"] != "running"
    {
        return Err(forbidden());
    }
    if actor["kind"] == "subagent" {
        let (_, binding, files) = verified_child(db, lease, invocation)?;
        if !binding.tools.contains(tool) {
            return Err(forbidden());
        }
        return Ok(files);
    }
    let state = constraints(db, lease)?;
    let mut limits = state.restrict(FileScope::default()).map_err(translate)?;
    if actor["kind"] == "command_check" {
        if !matches!(
            tool,
            "read_file"
                | "list_directory"
                | "search_files"
                | "search_content"
                | "run_validation"
                | "run_browser"
                | "read_artifact"
        ) {
            return Err(forbidden());
        }
        return Ok(limits.restrict_write(vec![], vec![]));
    }
    if actor["kind"] != "main_agent" || !actor["parent_id"].is_null() {
        return Err(forbidden());
    }
    let publishing = publication::authorized(db, lease, invocation, tool, key)?;
    let mut owned=db.prepare_cached(
        "SELECT j.value FROM zeek_delegations d,json_each(d.snapshot_json,'$.contract.writable_paths') j
         WHERE d.development_id=? AND coalesce(json_extract(d.snapshot_json,'$.result.main_takeover'),0)=0
          AND coalesce(json_extract(d.snapshot_json,'$.result.steering_retired'),0)=0"
    )?;
    let mut files = owned
        .query_map([identity(lease)], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    if let Some(path) = publishing {
        files.retain(|item| item != &path);
        let target = PathTarget::file(&path).map_err(|_| forbidden())?;
        let operations = vec![FileEffect::Create, FileEffect::Write, FileEffect::Delete];
        limits = limits.restrict_write(
            vec![zeekagent_security::WriteAllowance { target, operations }],
            vec![],
        );
    }
    if !files.is_empty() {
        // Excludes all child-owned exact leaves without widening the user's
        // existing write constraints. Main may regain a leaf only on takeover.
        limits = limits.deny_writes(
            files
                .iter()
                .map(|p| PathTarget::file(p).map_err(|_| conflict()))
                .collect::<Result<Vec<_>>>()?,
        );
    }
    if (matches!(tool, "run_shell" | "git_commit" | "git_push" | "git_pull")
        || tool.starts_with("mcp_tool_"))
        && (state.pending() || !state.restrictions.is_empty() || !files.is_empty())
    {
        return Err(forbidden());
    }
    Ok(limits)
}

pub(crate) fn check_action(
    db: &Connection,
    lease: &Lease,
    invocation: &str,
    tool: &str,
    args: &Value,
    target: &Value,
    key: &str,
) -> Result<FileScope> {
    let scope = guard_keyed(db, lease, invocation, tool, key)?;
    match tool {
        "read_file" | "write_file" | "edit_file" | "delete_file" => {
            let path = field(args, "path")?;
            if target["path"] != path || !scope.readable(path) {
                return Err(forbidden());
            }
            let effect = match tool {
                "read_file" => return Ok(scope),
                "write_file" if !args["expected_digest"].is_string() => FileEffect::Create,
                "delete_file" => FileEffect::Delete,
                _ => FileEffect::Write,
            };
            if !scope.writable(path, effect, false) {
                return Err(forbidden());
            }
        }
        "list_directory" | "search_content" | "search_files" => {
            if !scope.visible_directory(args["path"].as_str().unwrap_or(".")) {
                return Err(forbidden());
            }
        }
        "run_validation" | "run_browser" => {
            let paths = args["input_paths"]
                .as_array()
                .filter(|v| !v.is_empty())
                .ok_or_else(forbidden)?;
            for path in paths {
                let path = path.as_str().ok_or_else(forbidden)?;
                if path == "." && !scope.unrestricted_reads()
                    || path != "." && !scope.readable(path)
                {
                    return Err(forbidden());
                }
            }
        }
        _ => {}
    }
    Ok(scope)
}

/// Join the model reservation transaction. Recheck child ownership at send
/// time rather than relying on an earlier read of the assignment template.
pub fn verify_model(db: &Connection, lease: &Lease, actor: &str) -> Result<()> {
    let invocation = execution::get_invocation(db, actor)?;
    if invocation["run_id"] != lease.run_id
        || invocation["generation"] != lease.generation
        || invocation["status"] != "running"
    {
        return Err(forbidden());
    }
    if invocation["kind"] == "subagent" {
        verified_child(db, lease, actor)?;
    }
    Ok(())
}
