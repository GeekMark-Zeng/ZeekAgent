//! Capture the authoritative row identities and authorization scope in one
//! short transaction. Immutable object bytes are verified by FrozenReview.
use super::{
    Requirements, conflict, digest,
    evidence::{self, Trusted},
    field, input_revision,
};
use crate::{
    Call, Error, Result, effects,
    execution::{self, Lease},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_security::PermissionLevel;
use zeekagent_verification::{Actor, Role, RunScope, Strategy};

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewRequest {
    pub invocation_id: String,
    pub snapshot_id: String,
    pub environment_digest: String,
    pub policy_digest: String,
    pub capture_digest: String,
    pub readable: BTreeSet<String>,
    pub requirements: Requirements,
}

pub struct FrozenReview {
    pub(super) follow_up: Option<super::feedback::FollowUp>,
    pub(super) project: super::configured::Checks,
    pub(super) abbreviate: bool,
    pub(super) infer_entry: bool,
    pub(super) epoch: String,
    pub(super) key: String,
    pub(super) input_revision: u64,
    pub(super) request: ReviewRequest,
    pub(super) developer: Actor,
    pub(super) observer: Actor,
    pub(super) scope: RunScope,
    pub(super) strategy: Strategy,
    pub(super) metadata: Value,
    pub(super) changes: Value,
    pub(super) removal_sources: BTreeMap<String, u64>,
    pub(super) evidence: Vec<Trusted>,
    pub(super) failures: BTreeSet<String>,
    pub(super) closed_manifest: Option<zeekagent_verification::Manifest>,
}

fn message_texts(db: &Connection, lease: &Lease) -> Result<Vec<(String, String)>> {
    let related = if lease.run["execution_limit"]["work_item_id"].is_string() {
        crate::hyper::earlier_instructions(db, &lease.run_id, &lease.session_id)?
    } else {
        vec![]
    };
    let mut query = db.prepare_cached(
        "SELECT id,content_json,content_digest FROM zeek_messages WHERE owner_session_id=?1 AND
         (turn_id=?2 OR id IN (SELECT message_id FROM zeek_hyper_instructions
             WHERE session_id=?1 AND run_id=?3) OR id IN (SELECT json_extract(value,'$.message_id') FROM json_each(?4)))
         AND role IN ('user','coordinator') AND status='completed' ORDER BY created_at,rowid",
    )?;
    let mut originals = Vec::new();
    for row in query.query_map(
        params![
            lease.session_id,
            lease.turn_id,
            lease.run_id,
            serde_json::to_string(&related)?
        ],
        |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
            ))
        },
    )? {
        let (id, raw, hash) = row?;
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
        if !text.trim().is_empty() {
            originals.push((id, text))
        }
    }
    Ok(originals)
}

pub(super) fn original_messages(db: &Connection, lease: &Lease) -> Result<Vec<(String, String)>> {
    let originals = message_texts(db, lease)?;
    if originals.is_empty() {
        return Err(conflict());
    }
    Ok(originals)
}

/// An attachment-only turn need not request a check. A selected formal
/// review still requires non-empty source passages via original_messages.
pub fn requested_at_open(db: &Connection, lease: &Lease) -> Result<bool> {
    Ok(message_texts(db, lease)?
        .iter()
        .any(|(_, text)| Requirements::requests_evidence(text)))
}

/// Derive the immutable source passages from this turn, including applied
/// user follow-ups. The model has no way to supply replacement input ids.
pub fn requirements(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    requires_process: bool,
) -> Result<Requirements> {
    execution::validate_lease(db, req, lease)?;
    let originals = original_messages(db, lease)?;
    let mut policy = Requirements::default();
    for (id, text) in originals {
        if policy.original.is_empty() {
            policy = Requirements::for_turn(
                &id,
                &text,
                lease.workspace_id.as_deref().ok_or_else(conflict)?,
                requires_process,
            )
            .map_err(|_| conflict())?;
        } else {
            policy
                .extend_turn(&id, &text, requires_process)
                .map_err(|_| conflict())?;
        }
    }
    if let Some(task) = lease.run["execution_limit"]["work_item_id"].as_str() {
        for passage in &mut policy.passages {
            passage.work_item_id = Some(task.into());
        }
    }
    Ok(policy)
}

fn strategy(db: &Connection, lease: &Lease) -> Result<(Strategy, u64)> {
    let policy = &super::live_policy(db, lease)?;
    let version = policy["revision"]
        .as_u64()
        .filter(|&rev| rev > 0)
        .ok_or_else(conflict)?;
    if let Some(id) = lease.configuration["development_id"].as_str() {
        let raw: String = db
            .prepare_cached(
                "SELECT snapshot_json FROM zeek_developments WHERE id=? AND session_id=?",
            )?
            .query_row(params![id, lease.session_id], |r| r.get(0))
            .optional()?
            .ok_or_else(conflict)?;
        let current: Value = serde_json::from_str(&raw)?;
        if current["verification_policy"] != *policy
            || current["execution_epoch"] != lease.configuration["development_epoch"]
            || current["id"] != id
            || current["session_id"] != lease.session_id
        {
            return Err(conflict());
        }
    }
    Ok((serde_json::from_value(policy["strategy"].clone())?, version))
}

pub(super) fn scope(
    db: &Connection,
    req: &Call,
    lease: &Lease,
) -> Result<(RunScope, Strategy, u64)> {
    execution::validate_lease(db, req, lease)?;
    effects::ensure_settled(db, Some(&lease.run_id), None)?;
    if db
        .prepare_cached("SELECT 1 FROM zeek_run_inputs WHERE run_id=? AND status='pending'")?
        .exists([&lease.run_id])?
    {
        return Err(conflict());
    }
    let (strategy, policy_revision) = strategy(db, lease)?;
    let scope = RunScope {
        workspace_id: lease.workspace_id.clone().ok_or_else(conflict)?,
        working_copy_id: lease.working_copy_id.clone().ok_or_else(conflict)?,
        session_id: lease.session_id.clone(),
        run_id: lease.run_id.clone(),
        generation: lease.generation.try_into().map_err(|_| conflict())?,
        development_id: lease.configuration["development_id"]
            .as_str()
            .map(String::from),
        permission_revision: execution::permission_revision(db, &lease.session_id)?,
        policy_revision,
    };
    Ok((scope, strategy, input_revision(db, &lease.run_id)?))
}

pub(super) fn validation_actor(
    db: &Connection,
    lease: &Lease,
    id: &str,
    read_only: bool,
) -> Result<(Actor, Actor)> {
    let observer = evidence::actor(db, lease, id, read_only)?;
    let current = execution::get_invocation(db, id)?;
    if current["status"] != "running"
        || current["agent_ref"] == crate::delegations::pipeline::REVIEWER
    {
        return Err(conflict());
    }
    let developer = if observer.role == Role::Developer {
        observer.clone()
    } else {
        let parent = field(&current, "parent_id")?;
        let developer = evidence::actor(db, lease, parent, read_only)?;
        if developer.role != Role::Developer || !observer.independent_of(&developer) {
            return Err(conflict());
        }
        developer
    };
    Ok((developer, observer))
}

pub(super) fn executable(path: &str) -> bool {
    let lower = path.to_ascii_lowercase();
    ![".md", ".rst", ".txt"]
        .iter()
        .any(|suffix| lower.ends_with(suffix))
}

pub(super) fn closing_allowed(lease: &Lease, changes: &Value) -> bool {
    let config = &lease.configuration;
    config["task_scope_required"] != false
        && [
            "workflow",
            "workflow_parent",
            "replay_preview_id",
            "historical_boundary",
        ]
        .iter()
        .all(|key| config[*key].is_null())
        && changes["files"].as_array().is_some_and(|files| {
            files
                .iter()
                .any(|entry| entry["path"].as_str().is_some_and(executable))
        })
}

pub(super) fn snapshot_metadata(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    scope: &RunScope,
    snapshot_id: &str,
) -> Result<Value> {
    execution::verify_current_capture(db, req, effects::Owner::Run(lease), snapshot_id)?;
    crate::delegations::require_published_capture(db, snapshot_id)?;
    let raw: String = db
        .prepare_cached("SELECT snapshot_json FROM zeek_snapshots WHERE id=? AND workspace_id=?")?
        .query_row(params![snapshot_id, scope.workspace_id], |r| r.get(0))
        .optional()?
        .ok_or_else(conflict)?;
    let metadata: Value = serde_json::from_str(&raw)?;
    Ok(metadata)
}

pub fn prepare(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    request: &ReviewRequest,
) -> Result<FrozenReview> {
    freeze(db, req, lease, request, None)
}

pub(super) fn freeze(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    request: &ReviewRequest,
    workflow: Option<&super::workflow::Assignment>,
) -> Result<FrozenReview> {
    let (scope, strategy, input) = scope(db, req, lease)?;
    let only = execution::effective_permission(db, req, lease)?
        == PermissionLevel::WorkspaceReadonly
        || workflow.is_some();
    let (developer, observer) = if let Some(task) = workflow {
        task.actors(db, lease, request)?
    } else {
        validation_actor(db, lease, &request.invocation_id, only)?
    };
    let metadata = snapshot_metadata(db, req, lease, &scope, &request.snapshot_id)?;
    if request.requirements.owner != scope.workspace_id
        || workflow.is_none()
            && request.requirements.original != original_messages(db, lease)?.into_iter().collect()
        || request.requirements.passages.is_empty()
        || !request.requirements.complete_originals()
    {
        return Err(conflict());
    }
    let changes = if let Some(task) = workflow {
        execution::invocation_changes(db, &scope.run_id, &task.changes_from)?
    } else {
        execution::recorded_changes(db, &scope.run_id)?
    };
    if changes["active_operations"] != 0 || changes["unknown_operations"] != 0 {
        return Err(Error::outstanding());
    }
    // A deleted leaf no longer appears in the current manifest. Its earlier
    // version is still private and must pass the same live read boundary.
    let grants = crate::delegations::constraints(db, lease)?
        .restrict(zeekagent_security::FileScope::default())
        .map_err(|_| conflict())?;
    for file in changes["files"].as_array().ok_or_else(conflict)? {
        let path = field(file, "path")?;
        let leaf = zeekagent_security::PathTarget::file(path).map_err(|_| conflict())?;
        if !grants.allows_input(&leaf)
            || file["before_hash"].is_string()
                && file["after_hash"].is_string()
                && !request.readable.contains(path)
        {
            return Err(conflict());
        }
    }
    let records = evidence::load(
        db,
        lease,
        input,
        scope.permission_revision,
        only,
        workflow.map(|_| request.invocation_id.as_str()),
    )?;
    let mut failures = BTreeSet::new();
    let prior = if workflow.is_some() {
        None
    } else {
        super::current(db, &lease.run_id)?
    };
    if let Some(last) = &prior {
        if last["status"] == "failed"
            && last["harness_only"] == false
            && last["snapshot_digest"] == metadata["manifest"]["digest"]
        {
            failures.insert(field(last, "version")?.to_owned());
        }
        if last["requirement_key"] != digest(&json!(request.requirements)) {
            return Err(conflict());
        }
    }
    let mut project = super::configured::Checks::select(
        db,
        lease,
        &changes,
        &request.requirements,
        prior.as_ref(),
    )?;
    if let Some(task) = workflow {
        project.restrict_tools(&task.tools);
    }
    if observer.role == Role::FinalReviewer {
        // The extra reader owns only the developer's admitted frozen inputs.
        // Recheck them before asking and again when committing its findings.
        let source = prior.as_ref().ok_or_else(conflict)?;
        if strategy != Strategy::Standard
            || !request.requirements.automatic
            || !closing_allowed(lease, &changes)
            || project.fingerprint.is_some()
            || source["decision"]["next"] != "final_read_only_review"
            || source["attempt"]["scope"] != json!(scope)
            || source["attempt"]["actor"] != json!(developer)
            || source["snapshot_digest"] != metadata["manifest"]["digest"]
            || source["changes_revision"] != changes["revision"]
            || source["attempt"]["policy_digest"] != request.policy_digest
            || source["attempt"]["capture_digest"] != request.capture_digest
            || source["environment_digest"] != request.environment_digest
        {
            return Err(conflict());
        }
    }
    let keys = records
        .iter()
        .map(|p| (&p.hash, p.sequence))
        .collect::<Vec<_>>();
    let key = digest(&json!([
        "admission/1",
        req.epoch,
        lease.token,
        scope,
        input,
        developer,
        observer,
        request,
        keys,
        changes["revision"],
        metadata["manifest"]
    ]));
    let key = project.bind(key);
    let key = if let Some(task) = workflow {
        digest(&json!(["workflow-review/1", task.binding, key]))
    } else {
        key
    };
    let mut review = FrozenReview {
        follow_up: None,
        // An authorized repair may provide the first launch. It cannot
        // replace an entry, reassign an earlier reviewer or reopen a pass.
        infer_entry: workflow.is_none()
            && observer == developer
            && request.requirements.cli_entry.is_none()
            && project.fingerprint.is_none()
            && prior.as_ref().is_none_or(|doc| {
                doc["status"] != "passed"
                    && doc["parent"] == json!(developer)
                    && doc["attempt"]["scope"] == json!(scope)
            }),
        project,
        abbreviate: super::abbreviations(lease),
        epoch: req.epoch.clone(),
        key,
        input_revision: input,
        request: request.clone(),
        developer,
        observer,
        scope,
        strategy,
        metadata,
        changes,
        removal_sources: BTreeMap::new(),
        evidence: records,
        failures,
        closed_manifest: None,
    };
    if let Some(source) = prior {
        review.follow_up = super::feedback::admitted(db, &review, &source)?;
    }
    review.removal_sources = super::revisions::removal_sources(db, &review)?;
    if !review.removal_sources.is_empty() {
        review.key = digest(&json!([
            "removal-inputs/1",
            review.key,
            review.removal_sources
        ]));
    }
    Ok(review)
}

/// Freeze the assignment on the original texts, never on a model summary.
pub fn required_for_run(db: &Connection, req: &Call, lease: &Lease) -> Result<Requirements> {
    execution::validate_lease(db, req, lease)?;
    let changed = execution::recorded_changes(db, &lease.run_id)?;
    let keys = changed["files"]
        .as_array()
        .ok_or_else(conflict)?
        .iter()
        .map(|v| field(v, "path").map(String::from))
        .collect::<Result<BTreeSet<_>>>()?;
    let executable = keys.iter().any(|path| executable(path));
    let process=db.prepare_cached(
        "SELECT 1 FROM zeek_verification_evidence v WHERE run_id=? AND generation=? AND input_revision=?
         AND process_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM zeek_invocations i WHERE i.id=v.invocation_id
             AND json_extract(i.snapshot_json,'$.agent_ref')=?) LIMIT 1"
    )?.exists(params![lease.run_id,lease.generation,input_revision(db,&lease.run_id)?,super::workflow::REVIEWER])?;
    let needs = executable
        || process
        || original_messages(db, lease)?
            .iter()
            .any(|(_, text)| Requirements::requests_execution(text));
    let mut selected = requirements(db, req, lease, needs)?;
    super::effective::Repairs::load(db, lease)?.apply(&mut selected);
    selected.select_entry(&keys);
    if let Some(current) = super::current(db, &lease.run_id)? {
        let prior: Requirements = serde_json::from_value(current["requirements"].clone())?;
        if prior.original != selected.original || prior.owner != selected.owner {
            return Err(conflict());
        }
        if !prior.requires_process && executable {
            return Err(conflict());
        }
        return Ok(prior);
    }
    Ok(selected)
}
