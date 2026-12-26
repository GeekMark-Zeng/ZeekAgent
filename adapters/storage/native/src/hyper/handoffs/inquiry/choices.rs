//! Decision options come from registered participants and user instructions.
//! Neither a name in a report nor a returned identifier can add an option.
use super::*;
use serde::{Deserialize, Serialize};

mod dependencies;

#[derive(Serialize)]
struct Member {
    participant: Value,
    revision: i64,
    control: i64,
    binding: String,
    unissued: bool,
    continuation: Option<Value>,
    workspace_epoch: i64,
}

impl Member {
    fn id(&self) -> &str {
        self.participant["task_id"].as_str().expect("task ID")
    }

    fn prompt(&self) -> Value {
        json!({"task_id":self.id(),"workspace":self.participant["workspace_name"],
            "outcome":self.participant["outcome"]})
    }
}

type Members = BTreeMap<String, Member>;

fn registered(db: &Connection, policy: &Value) -> Result<Members> {
    let mut q = db.prepare_cached(
        "SELECT t.id,t.workspace_id,t.detail_json,t.version,t.run_id,w.location_epoch
           FROM zeek_hyper_work_items t
           JOIN zeek_hyper_targets a ON a.work_item_id=t.id AND a.objective_id=t.objective_id
             AND a.input_id=t.source_input_id AND a.proposal_index=t.proposal_index
             AND json_extract(a.detail_json,'$.state')='registered'
             AND json_extract(a.detail_json,'$.workspace.id')=t.workspace_id
           JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.deleted_at IS NULL AND w.archived_at IS NULL
             AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
           LEFT JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=t.session_id
           LEFT JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=t.workspace_id
          WHERE t.objective_id=? AND t.source_input_id=? AND t.input_revision=?
            AND t.intent='active' AND t.management_state='managed'
            AND json_extract(t.detail_json,'$.model_change_status') IS NULL
            AND ((t.run_id IS NULL AND t.session_id IS NULL AND t.state IN ('ready','waiting_dependency'))
              OR (t.state='dispatched' AND s.id IS NOT NULL AND s.archived_at IS NULL AND s.deleted_at IS NULL
                   AND r.status IN ('queued','running','waiting_input','waiting_approval','paused','succeeded')
                   AND s.permission_revision=json_extract(r.snapshot_json,'$.execution_limit.permission_epoch')
                   AND t.id=json_extract(r.snapshot_json,'$.execution_limit.work_item_id')))"
    )?;
    let mut rows = q.query(params![
        field(policy, "objective_id")?,
        field(policy, "source_input")?,
        policy["input_revision"].as_i64()
    ])?;
    let mut result = Members::new();
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let workspace: String = row.get(1)?;
        let detail: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let run: Option<String> = row.get(4)?;
        let selected = if let Some(run) = run.as_deref() {
            access::source_binding(db, run)
        } else {
            preferences::validate_route(db, &workspace, None, &detail["requested_settings"])
                .and_then(|name| providers::load_binding(db, Some(&workspace), &name))
        };
        let Ok(model) = selected else { continue };
        if !access::permits(&policy["routes"], &access::routes(&model)?) {
            continue;
        }
        result.insert(id.clone(), Member {
            participant:json!({"task_id":id,"workspace_id":workspace,"workspace_name":detail["workspace_name"],
                "outcome":detail["outcome"]}),
            revision:row.get(3)?, control:detail["control_epoch"].as_i64().ok_or_else(denied)?,
            binding:hex::encode(model.fingerprint()), unissued:run.is_none(), workspace_epoch:row.get(5)?,
            continuation:if run.is_some() { acceptance::binding(db, &id)? } else { None },
        });
    }
    Ok(result)
}

#[derive(Default, Serialize)]
pub(super) struct Options {
    members: Members,
    outcomes: BTreeMap<String, Value>,
    dependencies: BTreeMap<String, dependencies::OptionRow>,
}

fn owner_options(
    db: &Connection,
    policy: &Value,
    members: &Members,
    reporters: &BTreeSet<&str>,
) -> Result<BTreeMap<String, Value>> {
    let mut q = db.prepare_cached(
        "SELECT a.id,a.owner_task_id,a.detail_json FROM zeek_hyper_requirements a
          JOIN zeek_hyper_inputs i ON i.id=a.source_input_id AND i.objective_id=a.objective_id
            AND i.input_revision=a.input_revision AND i.issuer_kind='user'
         WHERE a.objective_id=? AND a.source_input_id=? AND a.required=1 AND a.owner_task_id IS NOT NULL
           AND a.state IN ('awaiting_evidence','joint_evidence_required')
           AND substr(i.text,a.start+1,a.end-a.start)=json_extract(a.detail_json,'$.text')
           AND json_array_length(a.detail_json,'$.participants')>1
           AND coalesce(json_extract(a.detail_json,'$.separate_acceptance'),0)=0
           AND json_extract(a.detail_json,'$.evidence') IS NULL
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_local_checks x WHERE x.requirement_id=a.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_joint_attempts x WHERE x.requirement_id=a.id)"
    )?;
    let mut rows = q.query([
        field(policy, "objective_id")?,
        field(policy, "source_input")?,
    ])?;
    let mut options = BTreeMap::new();
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let owner: String = row.get(1)?;
        let detail: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let team = detail["participants"].as_array().ok_or_else(denied)?;
        let mut ids = BTreeSet::new();
        let mut waiting = Vec::new();
        for participant in team {
            let Some(member) = members.get(field(participant, "task_id")?) else {
                break;
            };
            if *participant != member.participant || !ids.insert(member.id()) {
                break;
            }
            if (member.unissued || member.continuation.is_some()) && member.id() != owner {
                waiting.push(member.id());
            }
        }
        if ids.len() != team.len()
            || !ids.contains(owner.as_str())
            || ids.is_disjoint(reporters)
            || waiting.is_empty()
        {
            continue;
        }
        options.insert(id.clone(),json!({"id":id,"text":detail["text"],"joint_required":true,
            "current_owner_task_id":owner,"previous_participants":ids,"eligible_owner_task_ids":waiting}));
    }
    Ok(options)
}

pub(super) fn offered(db: &Connection, p: &Value) -> Result<Options> {
    let policy = &p["policy"];
    let reporters = p["sources"]
        .as_array()
        .ok_or_else(denied)?
        .iter()
        .filter(|r| r["kind"] == "needs_decision")
        .map(|r| field(r, "task_id"))
        .collect::<Result<BTreeSet<_>>>()?;
    if reporters.is_empty()
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_hyper_objectives g WHERE g.id=? AND g.closure='open'
           AND (EXISTS(SELECT 1 FROM zeek_hyper_file_rules WHERE input_id=?2 AND status='active')
           OR EXISTS(SELECT 1 FROM zeek_hyper_requirements WHERE source_input_id=?2
               AND json_array_length(detail_json,'$.participants')>1))",
            )?
            .exists([field(p, "objective_id")?, field(policy, "source_input")?])?
    {
        return Ok(Options::default());
    }
    let mut members = registered(db, policy)?;
    let outcomes = owner_options(db, policy, &members, &reporters)?;
    let dependencies = dependencies::options(db, policy, &members, &reporters)?;
    members.retain(|id, _| {
        outcomes.values().any(|item| includes(item, id))
            || dependencies.values().any(|choice| choice.involves(id))
    });
    Ok(Options {
        members,
        outcomes,
        dependencies,
    })
}

fn includes(option: &Value, id: &str) -> bool {
    option["previous_participants"]
        .as_array()
        .is_some_and(|v| v.iter().any(|s| s == id))
}

impl Options {
    pub(super) fn signature(&self) -> Result<Value> {
        if self.dependencies.is_empty() && self.outcomes.is_empty() {
            return Ok(Value::Null);
        }
        let rules = self
            .dependencies
            .values()
            .map(|item| (&item.rule, item.version))
            .collect::<BTreeMap<_, _>>();
        Ok(
            json!({"owners":!self.outcomes.is_empty(),"dependencies":!self.dependencies.is_empty(),
            "digest":digest(&serde_json::to_value(self)?),"rules":rules}),
        )
    }

    pub(super) fn prepare(&self, policy: &Value, prompt: &mut Value, sources: &mut Vec<Value>) {
        if !self.outcomes.is_empty() {
            let teams = self
                .members
                .values()
                .filter(|t| self.outcomes.values().any(|o| includes(o, t.id())))
                .map(Member::prompt)
                .collect::<Vec<_>>();
            prompt["assignment_options"] = json!({"outcomes":self.outcomes.values().collect::<Vec<_>>(),
                "work_items":teams});
            for (key, item) in &self.outcomes {
                sources.push(json!({"kind":"requirement","resource_id":key,"version":policy["requirements_revision"],
                    "policy_revision":policy["requirements_revision"],"included":true,"digest":digest(item)}));
            }
        }
        if !self.dependencies.is_empty() {
            prompt["dependency_options"] = json!(
                self.dependencies
                    .values()
                    .map(|opt| &opt.prompt)
                    .collect::<Vec<_>>()
            );
            let mut seen = BTreeSet::new();
            for entry in self.dependencies.values() {
                if seen.insert(&entry.rule) {
                    sources.push(json!({"kind":"file_handoff","resource_id":entry.rule,"version":entry.version,
                        "policy_revision":entry.version,"included":true,"digest":digest(&entry.prompt["file"])}));
                }
            }
        }
        for member in self.members.values() {
            sources.push(json!({"kind":"work_item","resource_id":member.id(),"version":member.revision,
                "policy_revision":member.control,"included":true,"digest":digest(&member.prompt())}));
        }
    }
}

pub(super) fn rules_available(db: &Connection, p: &Value) -> Result<bool> {
    let Some(versions) = p["choices"]["rules"].as_object() else {
        return Ok(p["choices"]["dependencies"] != true);
    };
    let mut statement = db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_file_rules WHERE id=? AND version=? AND status='active'
             AND input_id=? AND objective_id=? AND origin_epoch=(SELECT epoch FROM native_profile WHERE id=1)"
    )?;
    for (id, revision) in versions {
        if !statement.exists(params![
            id,
            revision.as_i64(),
            field(&p["policy"], "source_input")?,
            field(p, "objective_id")?
        ])? {
            return Ok(false);
        }
    }
    Ok(true)
}

pub(super) fn verify(db: &Connection, p: &Value) -> Result<Options> {
    if !p["choices"].is_object() {
        return Ok(Options::default());
    }
    let candidate = offered(db, p)?;
    if candidate.signature()? != p["choices"] {
        return Err(conflict(if p["choices"]["dependencies"] == true {
            "dependency_scope_changed"
        } else {
            "assignment_scope_changed"
        }));
    }
    Ok(candidate)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Transfer {
    requirement_id: String,
    owner_task_id: String,
    participant_task_ids: Vec<String>,
    source_number: usize,
}

fn report(p: &Value, number: usize) -> Option<&Value> {
    let source = p["sources"].as_array()?.get(number.checked_sub(1)?)?;
    (source["kind"] == "needs_decision"
        && p["required_sources"].as_array()?.contains(&json!(number)))
    .then_some(source)
}

fn bad_transfer() -> Error {
    invalid("invalid_acceptance_assignment")
}

#[derive(Default)]
pub(super) struct Changes {
    assignments: Vec<Transfer>,
    dependencies: Vec<dependencies::Change>,
}

pub(super) fn take(p: &Value, raw: &mut Value) -> Result<Changes> {
    let object = raw
        .as_object_mut()
        .ok_or_else(|| invalid("invalid_report_review"))?;
    let mut proposed = Changes::default();
    if let Some(owners) = object.remove("assignments") {
        if p["choices"]["owners"] != true {
            return Err(bad_transfer());
        }
        proposed.assignments = serde_json::from_value(owners).map_err(|_| bad_transfer())?;
    }
    if let Some(edits) = object.remove("dependency_changes") {
        if p["choices"]["dependencies"] != true {
            return Err(dependencies::invalid_change());
        }
        proposed.dependencies =
            serde_json::from_value(edits).map_err(|_| dependencies::invalid_change())?;
    }
    Ok(proposed)
}

impl Changes {
    pub(super) fn apply(
        &self,
        db: &Connection,
        req: &Call,
        p: &Value,
        saved: &mut Value,
    ) -> Result<()> {
        if self.assignments.is_empty() && self.dependencies.is_empty() {
            return Ok(());
        }
        let options = verify(db, p)?;
        let goal = field(p, "objective_id")?;
        if db.execute("UPDATE zeek_hyper_objectives SET requirements_revision=requirements_revision+1
             WHERE id=? AND requirements_revision=? AND closure='open' AND intent='active' AND review_required=0",
             params![goal,p["requirements_revision"].as_i64()])? != 1 {
            return Err(conflict("assignment_scope_changed"));
        }
        if !self.dependencies.is_empty() {
            saved["dependency_changes"] =
                dependencies::apply(db, req, p, &options, &self.dependencies)?;
        }
        let mut transferred = vec![];
        let mut seen = BTreeSet::new();
        let mut pending = BTreeSet::new();
        for change in &self.assignments {
            let key = &change.requirement_id;
            let option = options.outcomes.get(key).ok_or_else(bad_transfer)?;
            let source = report(p, change.source_number).ok_or_else(bad_transfer)?;
            let prior = field(option, "current_owner_task_id")?;
            let to = options
                .members
                .get(&change.owner_task_id)
                .ok_or_else(bad_transfer)?;
            let participants = change.participant_task_ids.iter().collect::<BTreeSet<_>>();
            if !seen.insert(key)
                || !(to.unissued || to.continuation.is_some())
                || to.id() == prior
                || !participants.contains(&change.owner_task_id)
                || participants.len() != change.participant_task_ids.len()
                || json!(participants) != option["previous_participants"]
                || !includes(option, field(source, "task_id")?)
            {
                return Err(bad_transfer());
            }
            if db.execute("UPDATE zeek_hyper_requirements SET owner_task_id=?,state='joint_evidence_required'
                WHERE id=? AND objective_id=? AND owner_task_id=? AND state IN ('awaiting_evidence','joint_evidence_required')
                  AND json_extract(detail_json,'$.evidence') IS NULL", [to.id(),key,goal,prior])? != 1 {
                return Err(conflict("assignment_scope_changed"));
            }
            for id in [prior, to.id()] {
                db.execute(
                    "UPDATE zeek_hyper_work_items SET version=version+1 WHERE id=?",
                    [id],
                )?;
                event(
                    db,
                    req,
                    "hyper.task.changed",
                    json!({"objective_id":goal,"task_id":id}),
                )?;
            }
            acceptance::relinquish(db, prior, key)?;
            if let Some(pin) = &to.continuation {
                acceptance::queue(db, pin, field(p, "review_id")?, key)?;
                pending.insert(to.id());
            }
            transferred.push(json!({"requirement_id":key,"text":option["text"],"owner_task_id":to.id(),
                "owner_outcome":to.participant["outcome"],"owner_workspace_name":to.participant["workspace_name"],
                "participant_task_ids":option["previous_participants"],"source_report_id":source["id"],
                "previous_owner":options.members[prior].participant}));
        }
        if !transferred.is_empty() {
            saved["assignments"] = json!(transferred)
        }
        for task in pending {
            acceptance::advance(db, req, task)?;
        }
        objectives::changed(db, req, goal)?;
        if !self.dependencies.is_empty() {
            issue::reconcile(db, req, goal)?
        }
        Ok(())
    }
}

/// Never count a former owner's in-flight verification for its successor.
/// The immutable original mandate remains valid for its other passages.
pub(in crate::hyper) fn released(
    db: &Connection,
    task: &Value,
    requirement: &str,
    owner: &str,
) -> Result<bool> {
    let mut q = db.prepare_cached(
        "SELECT r.snapshot_json,r.digest FROM zeek_hyper_report_reviews r
          JOIN zeek_jobs j ON j.id=r.job_id AND j.status='succeeded' AND j.kind='hyper_review'
          JOIN json_each(r.snapshot_json,'$.assignments') a
         WHERE r.objective_id=? AND r.input_id IS NULL AND json_extract(r.snapshot_json,'$.status')='answered'
           AND json_extract(j.payload_json,'$.policy.source_input')=?
           AND json_extract(a.value,'$.requirement_id')=? AND json_extract(a.value,'$.owner_task_id')=?
           AND json_extract(a.value,'$.previous_owner.task_id')=?"
    )?;
    let mut rows = q.query([
        field(task, "objective_id")?,
        field(task, "source_input_id")?,
        requirement,
        owner,
        field(task, "id")?,
    ])?;
    if let Some(row) = rows.next()? {
        let saved: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        return Ok(digest(&saved) == row.get::<_, String>(1)?);
    }
    Ok(false)
}
