//! A workflow output belongs to one pending node. Review it against that
//! node's own edits, without importing or replacing the main turn's verdict.
use super::{
    Evaluated, FrozenReview, Requirements, ReviewRequest, configured::Checks, conflict, digest,
    evidence, field, input_revision, prepare,
};
use crate::{
    Call, Error, Result,
    execution::{self, InvocationSpec, Lease},
    workflows::{self, Work},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use zeekagent_verification::{Actor, Role, Status};
use zeekagent_workflows::{Action, Answer};

pub(crate) const REVIEWER: &str = "zeekagent:workflow-review";

pub(crate) fn is_reviewer(actor: &Value) -> bool {
    actor["kind"] == "command_check" && actor["agent_ref"] == REVIEWER
}

/// Validate the active parent before resolving its frozen provider. A check
/// cannot be rebound to the primary model or to another node of the graph.
fn binding(db: &Connection, lease: &Lease, parent: &str, task: &str) -> Result<(String, Value)> {
    let request: String = db.prepare_cached(
        "SELECT n.request_digest FROM zeek_workflow_nodes n
         JOIN zeek_invocations i ON i.id=n.invocation_id AND i.run_id=n.run_id AND i.generation=n.generation
         JOIN zeek_workflow_runs w ON w.run_id=n.run_id AND w.generation=n.generation
         WHERE i.id=?1 AND n.run_id=?2 AND n.generation=?3 AND i.status='running'
           AND json_extract(i.snapshot_json,'$.kind')='workflow' AND n.resolution_json IS NULL
           AND json_extract(w.control_json,'$.pending.digest')=n.request_digest
           AND json_extract(w.control_json,'$.pending.key')=n.actor_key
           AND json_extract(w.control_json,'$.root')=i.parent_id AND i.execution_key=n.actor_key
           AND NOT EXISTS(SELECT 1 FROM zeek_run_inputs WHERE run_id=?2 AND status='pending')"
    )?.query_row(params![parent,lease.run_id,lease.generation],|r| r.get(0)).optional()?.ok_or_else(conflict)?;
    let model = workflows::actor_binding(db, lease, parent)?.ok_or_else(conflict)?;
    let key = digest(&json!([
        "workflow-check/1",
        lease.run_id,
        lease.generation,
        lease.working_copy_id,
        parent,
        request,
        task,
        execution::permission_revision(db, &lease.session_id)?,
        super::live_policy(db, lease)?,
        input_revision(db, &lease.run_id)?
    ]));
    Ok((format!("review/{key}"), model))
}

pub(crate) fn validate_spec(db: &Connection, lease: &Lease, spec: &InvocationSpec) -> Result<bool> {
    let (key, model) = binding(
        db,
        lease,
        spec.parent_id.as_deref().ok_or_else(conflict)?,
        spec.task_id.as_deref().ok_or_else(conflict)?,
    )?;
    Ok(spec.execution_key == key && spec.model_ref.as_deref() == Some(field(&model, "model_ref")?))
}

pub(crate) fn identity(db: &Connection, lease: &Lease, id: &str) -> Result<Value> {
    let actor = execution::get_invocation(db, id)?;
    if !is_reviewer(&actor)
        || actor["status"] != "running"
        || actor["run_id"] != lease.run_id
        || actor["generation"] != lease.generation
        || actor["id"] != id
    {
        return Err(conflict());
    }
    let parent = field(&actor, "parent_id")?;
    let (key, model) = binding(db, lease, parent, field(&actor, "task_id")?)?;
    if actor["model_ref"] != model["model_ref"] || !db.prepare_cached(
        "SELECT 1 FROM zeek_invocations WHERE id=? AND parent_id=? AND execution_key=?
          AND status='running' AND run_id=? AND generation=? AND version=json_extract(snapshot_json,'$.version')"
    )?.exists(params![id,parent,key,lease.run_id,lease.generation])? {
        return Err(conflict());
    }
    Ok(model)
}

#[derive(Clone)]
pub struct Assignment {
    pub(super) binding: String,
    pub(super) tools: BTreeSet<String>,
    pub(super) changes_from: Vec<String>,
    parent: String,
    observer: String,
    requirements: Requirements,
}

impl Assignment {
    pub fn invocation(&self) -> &str {
        &self.observer
    }
    pub fn requirements(&self) -> &Requirements {
        &self.requirements
    }

    pub(super) fn actors(
        &self,
        db: &Connection,
        lease: &Lease,
        request: &ReviewRequest,
    ) -> Result<(Actor, Actor)> {
        let row = execution::get_invocation(db, &self.observer)?;
        if row["parent_id"] != self.parent
            || row["task_id"] != self.binding
            || !is_reviewer(&row)
            || request.invocation_id != self.observer
            || json!(request.requirements) != json!(self.requirements)
        {
            return Err(conflict());
        }
        let observer = evidence::actor(db, lease, &self.observer, true)?;
        let developer = Actor {
            actor_id: self.parent.clone(),
            invocation_id: self.parent.clone(),
            role: Role::Developer,
            read_only: false,
        };
        if !observer.independent_of(&developer) {
            return Err(conflict());
        }
        Ok((developer, observer))
    }

    pub fn prepare(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        request: &ReviewRequest,
    ) -> Result<FrozenReview> {
        prepare::freeze(db, req, lease, request, Some(self))
    }
}

fn select(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    work: &Work,
    output: &Value,
) -> Result<Option<Assignment>> {
    if work.step.action != Action::Agent {
        return Ok(None);
    }
    work.validate_pending(db, lease)?;
    let changes_from = work.review_actors(db, lease)?;
    let changes = execution::invocation_changes(db, &lease.run_id, &changes_from)?;
    if changes["active_operations"] != 0 || changes["unknown_operations"] != 0 {
        return Err(Error::outstanding());
    }
    let paths = changes["files"]
        .as_array()
        .ok_or_else(conflict)?
        .iter()
        .map(|v| field(v, "path").map(String::from))
        .collect::<Result<BTreeSet<_>>>()?;
    if workflows::agent_read_only(db, lease, &work.invocation)? {
        return if paths.is_empty() {
            Ok(None)
        } else {
            Err(conflict())
        };
    }
    let (scope, strategy, input) = prepare::scope(db, req, lease)?;
    if !super::effective::enabled(&lease.configuration)
        && !super::effective::enabled(&crate::settings::read(db)?)
    {
        return Ok(None);
    }
    let instruction = format!(
        "{}\n{}",
        work.step.prompt.as_deref().unwrap_or_default(),
        work.step.input
    );
    let executable = paths.iter().any(|path| prepare::executable(path))
        || paths.is_empty()
            && super::effective::automatic(&lease.configuration)
            && lease.configuration["pipeline"]["verification"]["checks"]
                .as_array()
                .is_none_or(Vec::is_empty)
        || Requirements::requests_execution(&instruction);
    let mut requirements = Requirements::for_turn(
        &work.invocation,
        &instruction,
        &scope.workspace_id,
        executable,
    )
    .map_err(|_| conflict())?;
    requirements.select_entry(&paths);
    let project = Checks::select(db, lease, &changes, &requirements, None)?;
    if !project.workflow_required() {
        return Ok(None);
    }
    let binding = digest(&json!([
        "workflow-output/1",
        scope,
        strategy,
        input,
        work.invocation,
        work.key,
        work.step,
        changes_from,
        changes["revision"],
        project.fingerprint,
        output
    ]));
    Ok(Some(Assignment {
        binding,
        changes_from,
        tools: serde_json::from_value(work.binding["tools"].clone())?,
        parent: work.invocation.clone(),
        observer: String::new(),
        requirements,
    }))
}

pub fn admit(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    work: &Work,
    output: &Value,
) -> Result<Option<Assignment>> {
    execution::validate_lease(db, req, lease)?;
    let Some(mut task) = select(db, req, lease, work, output)? else {
        return Ok(None);
    };
    let (key, model) = binding(db, lease, &task.parent, &task.binding)?;
    let actor = execution::begin_invocation(
        db,
        req,
        lease,
        &InvocationSpec {
            execution_key: key,
            kind: "command_check".into(),
            parent_id: Some(task.parent.clone()),
            agent_ref: Some(REVIEWER.into()),
            model_ref: Some(field(&model, "model_ref")?.into()),
            task_id: Some(task.binding.clone()),
            title: Some(format!("Verify {}", work.step.node)),
        },
    )?;
    if !actor.created {
        return Err(Error::outstanding());
    }
    task.observer = field(&actor.snapshot, "id")?.into();
    Ok(Some(task))
}

/// Reopen the exact admission and receipts in the same transaction that
/// resolves the node. A proposal alone can never advance a checked output.
pub(crate) fn settle(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    work: &Work,
    answer: &Answer,
    proof: Option<Evaluated>,
) -> Result<Option<Value>> {
    let selected = match answer {
        Answer::Output(output) => select(db, req, lease, work, output)?,
        _ => None,
    };
    let (mut task, proof) = match (selected, proof) {
        (None, None) => return Ok(None),
        (Some(task), Some(proof)) => (task, proof),
        _ => return Err(conflict()),
    };
    task.observer = proof.request.invocation_id.clone();
    let latest = task.prepare(db, req, lease, &proof.request)?;
    if latest.key != proof.admission
        || latest.input_revision != proof.revision
        || !proof.assessment.matches(&proof.plan)
        || proof.plan.observer != latest.observer
    {
        return Err(conflict());
    }
    let receipts = latest
        .evidence
        .iter()
        .map(|e| json!({"operation_id":e.operation["id"],"digest":e.hash}))
        .collect::<Vec<_>>();
    let result = proof.assessment;
    if result.status == Status::Passed && receipts.is_empty() {
        return Err(conflict());
    }
    let passed = result.status == Status::Passed;
    let mut report = json!({
        "status":result.status,"invocation_id":task.observer,"version":result.version,
        "evidence_version":result.evidence_version,"snapshot_id":proof.request.snapshot_id,
        "changes_revision":latest.changes["revision"],"checks":latest.project.selected,
        "issues":result.reasons(),"receipts":receipts
    });
    let reviewer = execution::finish_invocation(
        db,
        req,
        lease,
        &task.observer,
        if passed { "succeeded" } else { "failed" },
        None,
        Some(json!({"verification":report,"assessment":result})),
    )?;
    report["usage"] = reviewer["usage"].clone();
    Ok(Some(report))
}
