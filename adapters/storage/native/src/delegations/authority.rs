//! Resolve every child tool against the current parent and the immutable
//! assignment. No caller-supplied list of capabilities is an authority.
use super::*;
use crate::configuration;
use core_task::{Constraints, Mandate, Policy, Template};
use std::collections::BTreeSet;
use zeekagent_security::{FileEffect, FileScope, PathTarget};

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

/// The initial turn and every applied steering entry are already durable
/// identities. Reopening a legacy development must not count their message
/// projections as additional grants. A coordinator's excerpt keeps its own ID.
pub fn track_inputs(db: &Connection, req: &Call, lease: &Lease) -> Result<Constraints> {
    use core_task::SourceKind::*;
    execution::validate_lease(db, req, lease)?;
    let mut prior = constraints(db, lease)?;
    let mut query=db.prepare_cached(
        "SELECT m.id,i.id,coalesce(json_extract(m.content_json,'$[0].data.kind'),''),
            json_array_length(m.source_ids)
         FROM zeek_messages m LEFT JOIN zeek_run_inputs i
           ON i.id=json_extract(m.source_ids,'$[0]') AND i.run_id=?3 AND i.status='applied'
         WHERE m.owner_session_id=?1 AND m.turn_id=?2 AND m.role='user'
           AND m.status='completed' AND m.invocation_id IS NULL AND m.attempt_id IS NULL ORDER BY m.rowid")?;
    let mut rows = query.query(params![lease.session_id, lease.turn_id, lease.run_id])?;
    let mut seen = prior
        .inputs
        .iter()
        .map(|s| s.id.clone())
        .collect::<BTreeSet<_>>();
    let mut initial = true;
    while let Some(row) = rows.next()? {
        let msg: String = row.get(0)?;
        let origin: Option<String> = row.get(1)?;
        let excerpt = row.get::<_, String>(2)? == "coordination_source_excerpt";
        let (kind, id) = if let Some(id) = origin {
            (Input, id)
        } else if initial && !excerpt && row.get::<_, u64>(3)? == 0 {
            initial = false;
            (Turn, lease.turn_id.clone())
        } else {
            (UserExcerpt, msg.clone())
        };
        if seen.contains(&msg) || !seen.insert(id.clone()) {
            continue;
        }
        let mut next = prior.clone();
        next.append(core_task::Source {
            kind,
            id,
            run_id: lease.run_id.clone(),
        })
        .map_err(translate)?;
        put(db, lease, &prior, &next)?;
        prior = next;
    }
    Ok(prior)
}

fn original(db: &Connection, lease: &Lease, source: &core_task::Source) -> Result<Value> {
    let (turn,revision):(String,i64)=db.prepare_cached(
        "SELECT r.turn_id,r.generation FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
          WHERE r.id=?1 AND r.session_id=?2 AND (r.id=?3
            OR r.turn_id=?4 OR json_extract(c.snapshot_json,'$.development_id')=?5)"
    )?.query_row(params![source.run_id,lease.session_id,lease.run_id,lease.turn_id,identity(lease)],
        |r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(forbidden)?;
    let id = &source.id;
    match source.kind {
        core_task::SourceKind::Turn if turn == *id => {
            let raw: String = db
                .prepare_cached("SELECT input_json FROM zeek_turns WHERE id=? AND session_id=?")?
                .query_row([id, &lease.session_id], |r| r.get(0))
                .optional()?
                .ok_or_else(forbidden)?;
            Ok(
                zeekagent_domain::strict_json(&raw).map_err(|_| conflict())?["content_blocks"]
                    .clone(),
            )
        }
        core_task::SourceKind::Input => {
            let raw:String=db.prepare_cached("SELECT snapshot_json FROM zeek_run_inputs
              WHERE id=? AND run_id=? AND status='applied' AND json_extract(snapshot_json,'$.status')=status
                AND json_extract(snapshot_json,'$.id')=id AND json_extract(snapshot_json,'$.run_id')=run_id
                AND json_extract(snapshot_json,'$.version')=version
                AND json_extract(snapshot_json,'$.applied_generation') BETWEEN 1 AND ?")?
                .query_row(params![id,source.run_id,revision],|r|r.get(0)).optional()?.ok_or_else(forbidden)?;
            Ok(zeekagent_domain::strict_json(&raw).map_err(|_|conflict())?["input"]["content_blocks"].clone())
        }
        core_task::SourceKind::UserExcerpt => {
            let(raw,hash):(String,String)=db.prepare_cached(
                "SELECT content_json,content_digest FROM zeek_messages
                 WHERE id=? AND role='user' AND owner_session_id=? AND turn_id=? AND status='completed'
                  AND invocation_id IS NULL AND attempt_id IS NULL")?
               .query_row([id,&lease.session_id,&turn],|r|Ok((r.get(0)?,r.get(1)?)))
               .optional()?.ok_or_else(forbidden)?;
            let blocks = zeekagent_domain::strict_json(&raw).map_err(|_| conflict())?;
            if digest(&blocks) != hash {
                return Err(conflict());
            }
            Ok(blocks)
        }
        _ => Err(forbidden()),
    }
}

// Use only the admitted user passage, never a planner title or a model's
// proposed path. Unrelated turns and later steering retain their full text.
fn addressed_body<'a>(lease: &Lease, source: &core_task::Source, text: &'a str) -> &'a str {
    let limit = &lease.run["execution_limit"];
    let mandate = &lease.configuration["mandate"];
    if source.kind == core_task::SourceKind::UserExcerpt
        && source.run_id == lease.run_id
        && limit["source_passages_verified"] == true
        && limit["mandate_id"] == mandate["id"]
        && limit["work_item_id"] == mandate["task_id"]
        && mandate["workspace_id"] == lease.configuration["workspace_id"]
        && let Some(first) = mandate["source_passages"]
            .as_array()
            .and_then(|a| a.first())
        && first["start"] == 0
        && first["owner"] == true
        && first["local"].is_null()
        && first["text"]
            .as_str()
            .is_some_and(|s| !s.is_empty() && text.starts_with(s))
        && let Some([owner]) = first["participants"].as_array().map(Vec::as_slice)
        && owner["task_id"] == mandate["task_id"]
        && owner["workspace_id"] == mandate["workspace_id"]
        && let Some(name) = owner["workspace_name"].as_str()
    {
        return zeekagent_coordination::file_instructions(text, name);
    }
    text
}

pub fn pending_sources(
    db: &Connection,
    lease: &Lease,
    prior: &Constraints,
) -> Result<std::collections::BTreeMap<String, String>> {
    if prior.scope_id != identity(lease) || prior != &constraints(db, lease)? {
        return Err(forbidden());
    }
    let mut sources = std::collections::BTreeMap::new();
    for entry in prior.inputs.iter().skip(prior.processed as usize) {
        let blocks = original(db, lease, entry)?;
        let mut text = blocks
            .as_array()
            .ok_or_else(conflict)?
            .iter()
            .filter(|b| b["type"] == "text")
            .filter_map(|b| b["text"].as_str())
            .collect::<Vec<_>>()
            .join("\n");
        let address = text.len() - addressed_body(lease, entry, &text).len();
        text.drain(..address);
        if sources.insert(entry.id.clone(), text).is_some() {
            return Err(conflict());
        }
    }
    Ok(sources)
}

/// An object is not a capability. Only a committed call can publish its
/// result, and only the actor that made the call can expose private output.
fn released_by(
    db: &Connection,
    lease: &Lease,
    artifact: &str,
    source: &Value,
) -> Result<Option<String>> {
    if source["session_id"] != lease.session_id
        || source["run_id"] != lease.run_id
        || source["generation"] != lease.generation
        || source["purpose"] != "evidence"
        || source.get("file_state").is_some()
        || source.get("snapshot_id").is_some()
    {
        return Ok(None);
    }
    let Some(operation) = source["operation_id"].as_str() else {
        return Ok(None);
    };
    let output = crate::effects::get(db, operation)?;
    if !matches!(output["status"].as_str(), Some("failed" | "succeeded"))
        || output["run_id"] != lease.run_id
        || output["generation"] != lease.generation
    {
        return Ok(None);
    }
    let actor = field(&output, "invocation_id")?;
    let released = db
        .prepare_cached(
            "SELECT 1 FROM zeek_invocations i JOIN zeek_operations o
             ON o.run_id=i.run_id AND o.generation=i.generation
             AND json_extract(o.snapshot_json,'$.invocation_id')=i.id
          WHERE o.id=? AND i.id=? AND i.run_id=? AND i.generation=?
            AND EXISTS(SELECT 1 FROM json_tree(o.snapshot_json,'$.result')
                WHERE type='text' AND value=?)",
        )?
        .exists(params![
            operation,
            actor,
            lease.run_id,
            lease.generation,
            artifact
        ])?;
    Ok(released.then(|| actor.to_string()))
}

fn accepted_source(
    db: &Connection,
    lease: &Lease,
    parent: &str,
    actor: &str,
) -> Result<Option<String>> {
    Ok(db
        .prepare_cached(
            "SELECT d.id FROM zeek_delegations d JOIN zeek_sessions s ON d.session_id=s.id
           WHERE d.run_id=? AND d.generation=? AND d.parent_id=? AND d.invocation_id=? AND s.id=?
             AND d.permission_revision=s.permission_revision AND d.status='accepted'
             AND json_extract(d.snapshot_json,'$.status')='accepted' AND d.lease_token IS NULL",
        )?
        .query_row(
            params![
                lease.run_id,
                lease.generation,
                parent,
                actor,
                lease.session_id
            ],
            |r| r.get(0),
        )
        .optional()?)
}

fn referenced_input(db: &Connection, lease: &Lease, id: &str) -> Result<bool> {
    Ok(db
        .prepare_cached(
            "SELECT 1 FROM zeek_turns WHERE id=?1 AND session_id=?2 AND effective_run_id=?3 AND (
              EXISTS(SELECT 1 FROM json_each(input_json,'$.attachments') WHERE value=?4)
           OR EXISTS(SELECT 1 FROM json_each(input_json,'$.content_blocks')
                       WHERE json_extract(value,'$.artifact_id')=?4))",
        )?
        .exists(params![lease.turn_id, lease.session_id, lease.run_id, id])?)
}

pub fn artifact_allowed(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    artifact: &str,
) -> Result<bool> {
    let item = crate::artifacts::get_for_session(db, artifact, &lease.session_id)?;
    can_read_artifact(db, lease, actor, artifact, &item)
}

fn can_read_artifact(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    artifact: &str,
    item: &Value,
) -> Result<bool> {
    let invocation = execution::get_invocation(db, actor)?;
    if invocation["run_id"] != lease.run_id
        || invocation["generation"] != lease.generation
        || invocation["status"] != "running"
    {
        return Ok(false);
    }
    if item["status"] != "ready"
        || item["id"] != artifact
        || !configuration::allowed_tools(db, &lease.configuration)?.contains("read_artifact")
    {
        return Ok(false);
    }
    if invocation["kind"] == "subagent" {
        let (task, binding, _) = verified_child(db, lease, actor)?;
        if !binding.tools.contains("read_artifact") {
            return Ok(false);
        }
        let c = &task["contract"];
        if c["input_artifact_ids"]
            .as_array()
            .is_some_and(|ids| ids.iter().any(|id| id == artifact))
            || c["images"]
                .as_array()
                .is_some_and(|images| images.iter().any(|v| v["artifact_id"] == artifact))
        {
            return Ok(true);
        }
        return Ok(released_by(db, lease, artifact, &item["origin"])?.as_deref() == Some(actor));
    }
    guard(db, lease, actor, "read_artifact")?;
    if referenced_input(db, lease, artifact)? {
        return Ok(true);
    }
    let Some(source) = released_by(db, lease, artifact, &item["origin"])? else {
        return Ok(false);
    };
    Ok(source == actor
        || invocation["kind"] == "main_agent"
            && (accepted_source(db, lease, actor, &source)?.is_some()
                || db.prepare_cached("SELECT 1 FROM zeek_workflow_receipts t,json_each(t.result_json,'$.artifact_ids') a
                    WHERE t.run_id=? AND t.generation=? AND t.parent_id=? AND t.invocation_id=?
                      AND json_extract(t.result_json,'$.status')='succeeded' AND a.value=?")?
                .exists(params![lease.run_id,lease.generation,actor,source,artifact])?))
}

/// Do not keep a DB snapshot or write lease open during byte access. A
/// concurrent cancellation or permission change also fences the return.
pub async fn read_artifact(
    store: &crate::Store,
    lease: &std::sync::Arc<Lease>,
    actor: &str,
    artifact: &str,
) -> Result<(Value, Vec<u8>)> {
    let visible = || {
        let owner = lease.clone();
        let (actor, id) = (actor.to_owned(), artifact.to_owned());
        let mut req = Call::new("readArtifact");
        req.epoch = store.epoch().to_owned();
        store.read(move |db| {
            execution::validate_lease(db, &req, &owner)?;
            let item = crate::artifacts::get_for_session(db, &id, &owner.session_id)?;
            if !can_read_artifact(db, &owner, &actor, &id, &item)? {
                return Err(forbidden());
            }
            Ok(item)
        })
    };
    let item = visible().await?;
    let root = store.directory().to_owned();
    let (item, bytes) = tokio::task::spawn_blocking(move || {
        let length = item["byte_length"].as_u64().ok_or_else(conflict)?;
        let limit = if item["origin"]["kind"] == "upload" {
            crate::artifacts::UPLOAD_LIMIT as u64
        } else {
            length
        };
        let bytes = crate::artifacts::load_blob(&root, field(&item, "digest")?, length, limit)?;
        Ok::<_, Error>((item, bytes))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    if visible().await? != item {
        return Err(conflict());
    }
    Ok((item, bytes))
}

fn parent_context(
    db: &Connection,
    lease: &Lease,
    parent: &str,
) -> Result<(BTreeSet<String>, Option<crate::workflows::Delegation>)> {
    let actor = execution::get_invocation(db, parent)?;
    if actor["run_id"] != lease.run_id
        || actor["generation"] != lease.generation
        || actor["status"] != "running"
        || lease.configuration["harness"]["mode"] != "standard"
        || lease.configuration["agent_binding"]["definition"]["delegation"]["enabled"] != true
    {
        return Err(forbidden());
    }
    let mut allowed = configuration::allowed_tools(db, &lease.configuration)?;
    if actor["kind"] == "workflow" && actor["parent_id"].is_string() {
        let node = crate::workflows::delegation(db, lease, parent)?;
        let declared = node.binding["tools"].as_array().ok_or_else(forbidden)?;
        allowed.retain(|name| declared.iter().any(|item| item == name));
        return Ok((allowed, Some(node)));
    }
    if actor["kind"] != "main_agent" || !actor["parent_id"].is_null() {
        return Err(forbidden());
    }
    Ok((allowed, None))
}

pub(super) fn live_parent(
    db: &Connection,
    lease: &Lease,
    parent: &str,
) -> Result<BTreeSet<String>> {
    Ok(parent_context(db, lease, parent)?.0)
}

pub fn workflow_controls(db: &Connection, lease: &Lease, parent: &str) -> Result<BTreeSet<String>> {
    let (mut tools, node) = parent_context(db, lease, parent)?;
    if node.is_none() {
        return Err(forbidden());
    }
    tools.retain(|name| zeekagent_tools::COORDINATION.contains(&name.as_str()));
    Ok(tools)
}

fn admitted_files(
    db: &Connection,
    lease: &Lease,
    parent: &str,
    contract: &TaskContract,
    workflow: bool,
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
        .filter(|item| !workflow && item["type"] == "image")
        .filter_map(|item| item["artifact_id"].as_str().map(String::from))
        .collect::<BTreeSet<_>>();
    let mut available = BTreeSet::new();
    for id in contract.input_artifact_ids.iter().chain(images.iter()) {
        let artifact = crate::artifacts::get_for_session(db, id, &lease.session_id)?;
        let src = &artifact["origin"];
        let mut allowed = images.contains(id)
            || !workflow
                && input["attachments"]
                    .as_array()
                    .is_some_and(|a| a.iter().any(|s| s == id));
        if !allowed && let Some(source) = released_by(db, lease, id, src)? {
            allowed = source == parent
                || accepted_source(db, lease, parent, &source)?
                    .is_some_and(|dependency| contract.depends_on.contains(&dependency));
        }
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
    let (tools, node) = parent_context(db, lease, parent)?;
    if !tools.contains("start_agent_task") {
        return Err(forbidden());
    }
    let definition = &lease.configuration["agent_binding"]["definition"];
    let mut granted = crate::execution::live_permission(db, lease)?;
    let mut root = constraints(db, lease)?
        .restrict(FileScope::default())
        .map_err(translate)?;
    let mut model = field(&lease.configuration, "model_ref")?;
    let mut definition_digest = digest(&lease.configuration["agent_binding"]);
    if let Some(node) = &node {
        if contract.owner_key.is_some() {
            return Err(forbidden());
        }
        granted = granted.min(node.permission);
        root = crate::workflows::guard(db, lease, parent, "start_agent_task", root)?;
        model = field(&node.binding, "model_ref")?;
        definition_digest = digest(&json!([definition_digest, parent, node.binding]));
    }
    for dependency in &contract.depends_on {
        if !db.prepare_cached(
           "SELECT 1 FROM zeek_delegations d LEFT JOIN zeek_invocations i ON i.id=d.parent_id
            WHERE d.id=?1 AND d.development_id=?2 AND d.session_id=?3 AND
             ((?4 AND d.parent_id=?5) OR (NOT ?4 AND coalesce(json_extract(i.snapshot_json,'$.kind'),'')<>'workflow'))"
        )?.exists(params![dependency,identity(lease),lease.session_id,node.is_some(),parent])? {
            return Err(forbidden());
        }
    }
    let template = if let Some(request) = contract.template_ref.as_deref() {
        let id = lease.workspace_id.as_deref();
        let chosen = configuration::bind_template(db, id, request)?;
        let permits = |definition: &Value| {
            definition["delegation"]["template_refs"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|s| s.as_str())
                .any(|key| {
                    configuration::bind_template(db, id, key).is_ok_and(|b| b["id"] == chosen["id"])
                })
        };
        if !permits(definition)
            || node.as_ref().is_some_and(|n| !permits(&n.definition))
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
    let (readable_artifacts, input_images) =
        admitted_files(db, lease, parent, contract, node.is_some())?;
    let policy = Policy {
        standard: true,
        enabled: true,
        parent_depth: 0,
        permission: granted,
        tools,
        template_refs: template.iter().map(|e| e.reference.clone()).collect(),
        model_ref: model.into(),
        definition_digest,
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
    pipeline::require_versions(db, lease, &task, &contract)?;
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
    file_authority(db, lease, invocation, tool, key, false)
}

/// Only the disposable command adapter may request this projection. It
/// retains all read/write restrictions and cannot authorize a live command.
pub(crate) fn scoped_command(
    db: &Connection,
    lease: &Lease,
    invocation: &str,
    key: &str,
) -> Result<FileScope> {
    file_authority(db, lease, invocation, "run_shell", key, true)
}

fn file_authority(
    db: &Connection,
    lease: &Lease,
    invocation: &str,
    tool: &str,
    key: &str,
    scoped: bool,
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
    if actor["kind"] == "workflow" {
        if tool.starts_with("mcp_tool_") && (state.pending() || !state.restrictions.is_empty()) {
            return Err(forbidden());
        }
        limits = crate::workflows::guard(db, lease, invocation, tool, limits)?;
    }
    if actor["kind"] == "command_check" {
        if actor["agent_ref"] == pipeline::REVIEWER {
            return pipeline::limit(db, lease, invocation, tool, limits);
        }
        if crate::verification::workflow::is_reviewer(&actor) {
            let binding = crate::verification::workflow::identity(db, lease, invocation)?;
            if !binding["tools"]
                .as_array()
                .is_some_and(|items| items.iter().any(|v| v == tool))
            {
                return Err(forbidden());
            }
        }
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
    if actor["kind"] != "workflow"
        && (actor["kind"] != "main_agent" || !actor["parent_id"].is_null())
    {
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
    files.extend(pipeline::reserved(db, lease)?);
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
    if (tool == "run_shell" && !scoped
        || matches!(tool, "git_commit" | "git_push" | "git_pull")
        || tool.starts_with("mcp_tool_"))
        && (state.pending() || !state.restrictions.is_empty() || !files.is_empty())
    {
        return Err(forbidden());
    }
    Ok(limits)
}

/// Copying existing bytes is both a read and a mutation. Validate before
/// preflight and again in every live effect grant, including resumed work.
pub fn source_copy_limit(
    db: &Connection,
    lease: &Lease,
    invocation: &str,
    key: &str,
    source: &str,
) -> Result<usize> {
    let allowed = configuration::allowed_tools(db, &lease.configuration)?;
    if !allowed.contains("read_file")
        || !allowed.contains("write_file")
        || PathTarget::file(source).is_err()
        || !guard_keyed(db, lease, invocation, "read_file", key)?.readable(source)
    {
        return Err(forbidden());
    }
    let size = |config: &Value| {
        config["working_copies"]["max_file_bytes"]
            .as_u64()
            .filter(|n| *n > 0)
            .ok_or_else(conflict)
    };
    let limit = size(&lease.configuration)?.min(size(&crate::settings::read(db)?)?);
    Ok(limit.min(zeekagent_sandbox::MAX_FILE_BYTES as u64) as usize)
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
    if let Some((_, name)) = key
        .strip_prefix("verify/")
        .and_then(|id| id.split_once("/project-check/"))
    {
        if tool != "run_validation" {
            return Err(forbidden());
        }
        crate::verification::configured::validate_dispatch(db, lease, invocation, name, args)?;
    }
    match tool {
        "delete_directory" => {
            let path = field(args, "path")?;
            if path == "."
                || target["path"] != path
                || !scope.visible_directory(path)
                || !scope.writable(path, FileEffect::Delete, true)
            {
                return Err(forbidden());
            }
        }
        "git_status" | "git_diff" | "git_log" => {
            let path = args["path"].as_str().unwrap_or(".");
            if target["path"] != path
                || path == "." && !scope.unrestricted_reads()
                || path != "." && !scope.readable(path)
            {
                return Err(forbidden());
            }
        }
        "git_commit" | "git_pull" | "git_push" if scope != FileScope::default() => {
            return Err(forbidden());
        }
        "read_file" | "write_file" | "edit_file" | "delete_file" => {
            let path = field(args, "path")?;
            if target["path"] != path || !scope.readable(path) {
                return Err(forbidden());
            }
            if tool == "write_file"
                && (args.get("source_path").is_some() || args.get("source_digest").is_some())
            {
                let source = field(args, "source_path")?;
                let digest = field(args, "source_digest")?;
                if target["source_path"] != source
                    || source.eq_ignore_ascii_case(path)
                    || !scope.readable(source)
                    || args.get("content").is_some()
                    || args.get("encoding").is_some_and(|v| v != "utf-8")
                    || !digest.strip_prefix("sha256:").is_some_and(|d| {
                        d.len() == 64
                            && d.bytes()
                                .all(|n| n.is_ascii_hexdigit() && !n.is_ascii_uppercase())
                    })
                    || target["source_max_bytes"]
                        != source_copy_limit(db, lease, invocation, key, source)?
                {
                    return Err(forbidden());
                }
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
            if tool == "run_browser" && !args["service"].is_null() {
                let actor = execution::get_invocation(db, invocation)?;
                let allowed = configuration::allowed_tools(db, &lease.configuration)?;
                if !matches!(actor["kind"].as_str(), Some("main_agent" | "command_check"))
                    || actor["agent_ref"] == pipeline::REVIEWER
                    || !allowed.contains("run_validation")
                    || !allowed.contains("run_browser")
                    || guard_keyed(db, lease, invocation, "run_validation", key)? != scope
                {
                    return Err(forbidden());
                }
                let source = &target["service_source"];
                let expected = crate::hyper::handoffs::service_source(
                    db,
                    lease,
                    &args["service"],
                    field(source, "digest")?,
                )?;
                if expected != *source {
                    return Err(forbidden());
                }
            }
            let paths = args["input_paths"]
                .as_array()
                .filter(|v| {
                    !v.is_empty()
                        || tool == "run_validation"
                            && zeekagent_tools::environment_only_validation(args)
                })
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
    if invocation["agent_ref"] == pipeline::REVIEWER {
        pipeline::review_identity(db, lease, actor)?;
    }
    if crate::verification::workflow::is_reviewer(&invocation) {
        crate::verification::workflow::identity(db, lease, actor)?;
    }
    Ok(())
}
