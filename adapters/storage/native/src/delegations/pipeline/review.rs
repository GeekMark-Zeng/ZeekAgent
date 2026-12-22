//! A scoped independent reviewer is a distinct, read-only actor. A resumed
//! check reopens the original invocation only while every source is current.
use super::*;
use crate::execution::InvocationSpec;
use crate::verification;
use zeekagent_verification::Requirements;

#[derive(Clone)]
pub struct Review {
    actor: String,
    parent: String,
    name: String,
    fingerprint: String,
    allowed: BTreeSet<String>,
    instructions: Option<String>,
    command: Option<Value>,
}

impl Review {
    pub fn invocation(&self) -> &str {
        &self.actor
    }
    pub fn parent(&self) -> &str {
        &self.parent
    }
    pub fn command(&self) -> Option<&Value> {
        self.command.as_ref()
    }
    pub fn tools(&self) -> &BTreeSet<String> {
        &self.allowed
    }
    pub fn instructions(&self) -> Option<&str> {
        self.instructions.as_deref()
    }
}

fn obligations(plan: &ModulePlan, s: &CheckScope, owner: &str) -> Result<Requirements> {
    let mut lines = vec![field(&s.check, "instructions")?];
    for key in &s.requirement_ids {
        lines.push(plan.requirements.get(key).ok_or_else(conflict)?.as_str())
    }
    for id in &s.module_ids {
        let module = plan.module(id).map_err(translate)?;
        lines.extend(module.acceptance_criteria.iter().map(String::as_str));
    }
    for id in &s.relationship_ids {
        let link = plan
            .relationships
            .iter()
            .find(|link| link.id == *id)
            .ok_or_else(conflict)?;
        lines.push(link.contract.as_str());
    }
    let mut seen = BTreeSet::new();
    lines.retain(|v| seen.insert(*v));
    let source = format!("module/{}", s.id);
    let mut rules = Requirements::for_turn(
        &source,
        &lines.join("\n"),
        owner,
        s.check["requires_process"] == true || s.check["executor"] == "command",
    )
    .map_err(|_| conflict())?;
    rules.automatic = false;
    rules.requires_independent = true;
    if s.check["outcome_requirements"].is_array() {
        rules.criteria = serde_json::from_value(s.check["outcome_requirements"].clone())?;
    }
    if s.check["coverage_requirements"].is_array() {
        rules.coverage = serde_json::from_value(s.check["coverage_requirements"].clone())?;
    }
    Ok(rules)
}

fn command(s: &CheckScope, image: &Image) -> Result<Option<Value>> {
    if s.check["executor"] != "command" {
        return Ok(None);
    }
    let raw = &s.check["command"];
    // Shell strings are never executed in a closed validation sandbox.
    // An unavailable adapter produces an explicit blocked observation.
    if !raw["program"].is_string()
        || !raw["command"].is_null()
        || raw["shell"].as_str().is_some_and(|v| v != "default")
    {
        return Ok(Some(Value::Null));
    }
    // The module image is the upper bound. A configured command can narrow
    // that view to named inputs, never make every adjacent file available.
    let mut paths = BTreeSet::new();
    let inputs = raw["input_paths"].as_array();
    if inputs.is_none_or(Vec::is_empty) {
        paths.extend(image.files.keys());
    } else {
        for input in inputs.into_iter().flatten() {
            let Some(base) = input.as_str() else {
                return Ok(Some(Value::Null));
            };
            let mut matches = image
                .files
                .keys()
                .filter(|p| {
                    base == "."
                        || p.as_str() == base
                        || p.strip_prefix(base).is_some_and(|s| s.starts_with('/'))
                })
                .peekable();
            if matches.peek().is_none() {
                return Ok(Some(Value::Null));
            }
            paths.extend(matches);
        }
    }
    let mut result = json!({"program":raw["program"],"argv":raw.get("argv").cloned().unwrap_or_else(||json!([])),
        "cwd":raw["cwd"].as_str().unwrap_or("."),"input_paths":paths});
    if raw["timeout_seconds"].is_number() {
        result["timeout_seconds"] = raw["timeout_seconds"].clone();
    }
    Ok(Some(result))
}

fn binding(
    db: &Connection,
    lease: &Lease,
    parent: &str,
    state: &Pipeline,
    s: &CheckScope,
    view: &View,
) -> Result<Option<Value>> {
    let Some(versions) = state.scope_versions(s).map_err(translate)? else {
        return Ok(None);
    };
    let paths = state.plan.paths(s).map_err(translate)?;
    if paths.iter().any(|key| !view.files.contains_key(key)) {
        return Ok(None);
    }
    let snapshot = view.image(&paths)?;
    let rules = obligations(
        &state.plan,
        s,
        lease.workspace_id.as_deref().ok_or_else(conflict)?,
    )?;
    let (tools, template, instructions) = admission::tools(db, lease, parent, s)?;
    let input = state::revision(db, &lease.run_id)?;
    let permission = execution::permission_revision(db, &lease.session_id)?;
    let policy = state::policy(db, lease)?;
    let command = command(s, &snapshot)?;
    let fingerprint = digest(&json!([
        "module-check/1",
        lease.run_id,
        lease.generation,
        lease.working_copy_id,
        parent,
        s,
        rules,
        versions,
        snapshot.digest,
        tools,
        template,
        input,
        permission,
        policy,
        view.capture.environment_digest,
        view.capture.policy_digest,
        view.capture.capture_digest
    ]));
    Ok(Some(
        json!({"scope_id":s.id,"fingerprint":fingerprint,"module_versions":versions,
        "snapshot":snapshot,"template":template,"instructions":instructions,"tools":tools,
        "rule":s.check,"requirements":rules,"command":command,"policy":policy,"permission":permission,
        "input":input,"capture":view.capture,"parent":parent}),
    ))
}

fn descriptor(parent: &str, id: &str, data: &Value) -> Result<Review> {
    Ok(Review {
        actor: id.into(),
        parent: parent.into(),
        name: field(data, "scope_id")?.into(),
        fingerprint: field(data, "fingerprint")?.into(),
        allowed: serde_json::from_value(data["tools"].clone())?,
        instructions: data["instructions"].as_str().map(String::from),
        command: (data["rule"]["executor"] == "command").then(|| data["command"].clone()),
    })
}

fn cancel_superseded(db: &Connection, req: &Call, lease: &Lease, id: &str) -> Result<()> {
    let running:bool=db.prepare_cached(
      "SELECT 1 FROM zeek_module_reviews WHERE invocation_id=? AND run_id=? AND generation=? AND status='queued'"
    )?.exists(params![id,lease.run_id,lease.generation])?;
    if running {
        crate::effects::ensure_settled(db, Some(&lease.run_id), None)?;
        if execution::get_invocation(db, id)?["status"] == "running" {
            execution::finish_invocation(
                db,
                req,
                lease,
                id,
                "cancelled",
                Some("The review inputs changed."),
                None,
            )?;
        }
        db.execute("UPDATE zeek_module_reviews SET status='stale' WHERE invocation_id=? AND status='queued'",[id])?;
    }
    Ok(())
}

/// Start at most one check per transaction. The host decides when to request
/// the next, leaving queued work durable if interrupted between callbacks.
pub fn next(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    view: &View,
    parent: &str,
) -> Result<Option<Review>> {
    transaction(db, req)?;
    view.verify(db, req, lease, parent)?;
    if view.child.is_some()
        || !authority::live_parent(db, lease, parent)?.contains("get_module_pipeline")
    {
        return Err(forbidden());
    }
    let Some(mut state) = state::current(db, lease)? else {
        return Ok(None);
    };
    let rev = state.revision;
    state.reconcile(&view.files).map_err(translate)?;
    let mut selected = None;
    for s in &state.plan.scopes {
        if !s.enabled() {
            continue;
        }
        let prior = state.checks.get(&s.id);
        let candidate = binding(db, lease, parent, &state, s, view)?;
        if let Some(previous) = prior {
            let same = candidate
                .as_ref()
                .is_some_and(|v| v["fingerprint"] == previous.fingerprint);
            if same && previous.status != CheckStatus::Stale {
                if previous.status == CheckStatus::Queued {
                    let actor = previous.task_id.as_deref().ok_or_else(conflict)?;
                    let status = execution::get_invocation(db, actor)?;
                    if status["status"] == "running" {
                        let bound = access(db, lease, actor)?;
                        selected = Some(descriptor(parent, actor, &bound)?);
                        break;
                    }
                } else {
                    continue;
                }
            }
            if let Some(actor) = &previous.task_id {
                cancel_superseded(db, req, lease, actor)?;
            }
        }
        let Some(body) = candidate else {
            continue;
        };
        let attempts = prior
            .map(|v| v.attempts)
            .unwrap_or(0)
            .checked_add(1)
            .ok_or_else(conflict)?;
        let fingerprint = field(&body, "fingerprint")?;
        let instance = execution::begin_invocation(
            db,
            req,
            lease,
            &InvocationSpec {
                execution_key: format!(
                    "module/{}/{}/{}",
                    lease.generation,
                    &fingerprint[7..],
                    attempts
                ),
                kind: "command_check".into(),
                agent_ref: Some(REVIEWER.into()),
                model_ref: Some(field(&lease.configuration, "model_ref")?.into()),
                parent_id: Some(parent.into()),
                task_id: None,
                title: Some(format!("Module verification: {}", s.id)),
            },
        )?;
        if !instance.created {
            return Err(conflict());
        }
        let id = field(&instance.snapshot, "id")?;
        let snapshot: Image = serde_json::from_value(body["snapshot"].clone())?;
        db.execute(
          "INSERT INTO zeek_module_reviews(invocation_id,parent_id,run_id,generation,development_id,
             working_copy_id,candidate_id,permission_revision,input_revision,policy_digest,scope_id,fingerprint,
             attempt,status,inputs_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'queued',?)",
          params![id,parent,lease.run_id,lease.generation,authority::identity(lease),lease.working_copy_id,
              snapshot.source_task_id,body["permission"].as_u64(),body["input"].as_u64(),body["policy"].as_str(),
              s.id,fingerprint,attempts,body.to_string()])?;
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
                VALUES('snapshot',?,'review',?,'Module review inputs')",
            [&snapshot.snapshot_id, id],
        )?;
        state.checks.insert(
            s.id.clone(),
            Check {
                scope_id: s.id.clone(),
                fingerprint: fingerprint.into(),
                snapshot,
                module_versions: serde_json::from_value(body["module_versions"].clone())?,
                status: CheckStatus::Queued,
                task_id: Some(id.into()),
                observed_task_revision: 0,
                run_id: lease.run_id.clone(),
                report: None,
                receipts: vec![],
                attempts,
                recovery_context_digest: None,
                retained_process_ids: vec![],
                policy_blocked: false,
            },
        );
        state.changed().map_err(translate)?;
        selected = Some(descriptor(parent, id, &body)?);
        break;
    }
    if state.revision != rev {
        state::save(db, req, lease, Some(rev), &state)?;
    }
    if selected.is_none() {
        state::seal(db, lease, view, &state)?;
    }
    Ok(selected)
}

pub fn material(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    work: &Review,
) -> Result<verification::module::Frozen> {
    let body = access(db, lease, &work.actor)?;
    if body["fingerprint"] != work.fingerprint
        || body["scope_id"] != work.name
        || body["parent"] != work.parent
    {
        return Err(conflict());
    }
    verification::module::prepare(db, req, lease, &work.actor, &body)
}

pub fn settle(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    view: &View,
    work: &Review,
    evaluation: verification::module::Evaluation,
) -> Result<Value> {
    transaction(db, req)?;
    view.verify(db, req, lease, &work.parent)?;
    let current = material(db, req, lease, work)?;
    let mut state = state::current(db, lease)?.ok_or_else(conflict)?;
    let s = state.plan.scope(&work.name).map_err(translate)?;
    let observed = binding(db, lease, &work.parent, &state, s, view)?;
    let before = state.revision;
    let record = state.checks.get_mut(&work.name).ok_or_else(conflict)?;
    if !evaluation.matches(&current)
        || record.fingerprint != work.fingerprint
        || record.status != CheckStatus::Queued
        || record.task_id.as_ref() != Some(&work.actor)
    {
        return Err(stale());
    }
    let (status, report, receipts) = evaluation.into_parts();
    record.status = if observed
        .as_ref()
        .is_some_and(|v| v["fingerprint"] == work.fingerprint)
    {
        status
    } else {
        CheckStatus::Stale
    };
    record.report = report;
    record.receipts = receipts;
    let stored = json!(record);
    let passed = record.status == CheckStatus::Passed;
    if db.execute(
        "UPDATE zeek_module_reviews SET status=?,result_json=?,result_digest=?
        WHERE invocation_id=? AND run_id=? AND generation=? AND status='queued' AND fingerprint=?",
        params![
            stored["status"].as_str(),
            stored.to_string(),
            digest(&stored),
            work.actor,
            lease.run_id,
            lease.generation,
            work.fingerprint
        ],
    )? != 1
    {
        return Err(conflict());
    }
    let summary =
        json!({"scope_id":work.name,"status":stored["status"],"fingerprint":work.fingerprint});
    execution::finish_invocation(
        db,
        req,
        lease,
        &work.actor,
        if passed { "succeeded" } else { "failed" },
        None,
        Some(summary.clone()),
    )?;
    state.changed().map_err(translate)?;
    state::save(db, req, lease, Some(before), &state)?;
    state::seal(db, lease, view, &state)?;
    Ok(summary)
}
