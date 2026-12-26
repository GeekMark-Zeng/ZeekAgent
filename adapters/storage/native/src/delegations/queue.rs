//! Admission and ownership are transactional. Children have a distinct worker
//! token and execution epoch under one run lease; a parent waiting for them
//! never has to acquire another run slot.
use super::*;
use crate::execution::{InvocationSpec, verify_current_capture};
use core_task::{Mandate, Pending, Purpose};
use std::collections::BTreeSet;

pub struct Child {
    task_id: String,
    invocation: String,
    token: String,
    epoch: u64,
    binding: Mandate,
    snapshot: Value,
}

impl Child {
    pub fn id(&self) -> &str {
        &self.task_id
    }
    pub fn invocation(&self) -> &str {
        &self.invocation
    }
    pub fn mandate(&self) -> &Mandate {
        &self.binding
    }
    pub fn snapshot(&self) -> &Value {
        &self.snapshot
    }
    pub fn epoch(&self) -> u64 {
        self.epoch
    }
}

pub(super) fn rows(db: &Connection, development: &str) -> Result<Vec<Value>> {
    let mut q = db.prepare_cached(
        "SELECT id FROM zeek_delegations WHERE development_id=? ORDER BY ordinal",
    )?;
    let mut out = vec![];
    for row in q.query_map([development], |r| r.get::<_, String>(0))? {
        out.push(get(db, &row?)?);
        if out.len() > 4096 {
            return Err(conflict());
        }
    }
    Ok(out)
}

pub(super) fn validate_ownership(
    tasks: &[Value],
    contract: &TaskContract,
    except: Option<&str>,
) -> Result<()> {
    let mut dependencies = contract.depends_on.iter().collect::<BTreeSet<_>>();
    for task in tasks {
        let id = field(task, "id")?;
        if Some(id) == except {
            continue;
        }
        let previous: TaskContract = serde_json::from_value(task["contract"].clone())?;
        if contract.writable_paths.iter().any(|key| {
            previous
                .writable_paths
                .iter()
                .any(|path| core_task::intersects(key, path))
        }) {
            return Err(conflict());
        }
        if contract.owner_key.is_some() && contract.owner_key == previous.owner_key {
            return Err(conflict());
        }
        if task["result"]["steering_retired"] != true {
            dependencies.remove(&id.to_owned());
        }
    }
    if !dependencies.is_empty() {
        return Err(conflict());
    }
    Ok(())
}

pub fn start(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    parent: &str,
    key: &str,
    mut contract: TaskContract,
) -> Result<Value> {
    execution::validate_lease(db, req, lease)?;
    let development = authority::identity(lease);
    if key.trim().is_empty() || key.chars().count() > 1024 {
        return Err(Error::invalid("A task idempotency key is required."));
    }
    let preview = lease.workspace_id.is_none();
    // A workflow may ask for analysis of the supplied task alone. Without a
    // workspace an omitted selector grants no file or tool authority.
    if preview
        && contract.purpose == Purpose::Analysis
        && execution::get_invocation(db, parent)?["kind"] == "workflow"
    {
        contract.read_paths.get_or_insert_default();
        contract.requested_capabilities.get_or_insert_default();
    }
    if preview
        && !(contract.purpose == Purpose::Analysis
            && contract.read_paths.as_ref().is_some_and(Vec::is_empty)
            && contract
                .requested_capabilities
                .as_ref()
                .is_some_and(Vec::is_empty)
            && contract.depends_on.is_empty()
            && contract.owner_key.is_none())
    {
        return Err(forbidden());
    }
    let (binding, _) = authority::mandate(db, lease, parent, &contract)?;
    let hash = digest(&json!(binding));
    let prior:Option<(String,String,String)>=db.prepare_cached(
        "SELECT id,parent_id,admitted_digest FROM zeek_delegations WHERE development_id=? AND original_run_id=?
             AND logical_key=?")?.query_row(params![development,lease.run_id,key],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))
         .optional()?;
    if let Some((id, caller, old)) = prior {
        if old != hash || caller != parent {
            return Err(Error::new(
                409,
                "idempotency_conflict",
                "The task key already has different inputs.",
            ));
        }
        return get(db, &id);
    }
    let existing = rows(db, &development)?;
    if existing.len() >= 4096 {
        return Err(conflict());
    }
    validate_ownership(&existing, &contract, None)?;
    let id = new_id("task");
    pipeline::bind(db, req, lease, &id, &contract)?;
    let revision = execution::permission_revision(db, &lease.session_id)?;
    let task = json!({
        "id":id,"run_id":lease.run_id,"development_id":development,"generation":lease.generation,
        "logical_key":key,"contract":contract,"admission_digest":hash,"status":"queued",
        "verification_strategy":lease.configuration["verification_policy"]["strategy"],
        "revision":1,"execution_epoch":0,"baseline_snapshot_id":null,"invocation_id":null,
        "message":"","result":{},"module_inputs":{}
    });
    db.execute("INSERT INTO zeek_delegations(id,development_id,original_run_id,logical_key,run_id,generation,session_id,
        workspace_id,working_copy_id,parent_id,revision,status,permission_revision,admitted_digest,mandate_json,snapshot_json)
        VALUES(?1,?2,?3,?4,?3,?5,?6,?7,?8,?9,1,'queued',?10,?11,?12,?13)",
        params![id,development,lease.run_id,key,lease.generation,lease.session_id,lease.workspace_id,
           lease.working_copy_id,parent,revision,hash,serde_json::to_string(&binding)?,task.to_string()])?;
    store_event(db, &task)?;
    Ok(task)
}

pub(super) fn available(
    db: &Connection,
    lease: &Lease,
    parent: &str,
    tasks: &[Value],
) -> Result<Vec<usize>> {
    let running = tasks
        .iter()
        .filter(|task| {
            matches!(
                task["status"].as_str(),
                Some("running" | "cancelling" | "unknown")
            )
        })
        .count();
    let cap = lease.configuration["limits"]["subagents_per_run"]
        .as_u64()
        .ok_or_else(conflict)?
        .min(
            crate::settings::read(db)?["limits"]["subagents_per_run"]
                .as_u64()
                .ok_or_else(conflict)?,
        );
    if running as u64 >= cap {
        return Ok(vec![]);
    }
    let mut metadata = Vec::new();
    let mut query = db.prepare_cached(
        "SELECT parent_id,deferrals,permission_revision FROM zeek_delegations WHERE id=?",
    )?;
    let auth = execution::permission_revision(db, &lease.session_id)?;
    for row in tasks {
        let contract: TaskContract = serde_json::from_value(row["contract"].clone())?;
        let (creator, deferrals, rev): (Option<String>, u32, u64) = query
            .query_row([field(row, "id")?], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?))
            })?;
        metadata.push((contract, creator, deferrals, rev))
    }
    let mut candidates = Vec::new();
    for (task, (contract, creator, deferrals, rev)) in tasks.iter().zip(metadata.iter()) {
        let allowed = task["run_id"] == lease.run_id
            && task["generation"] == lease.generation
            && creator.as_deref() == Some(parent)
            && *rev == auth
            && pipeline::input_versions(db, lease, contract)?.is_some()
            && task["result"]["steering_retired"] != true;
        candidates.push(Pending {
            id: field(task, "id")?,
            status: serde_json::from_value(task["status"].clone())?,
            dependencies: &contract.depends_on,
            writable_paths: &contract.writable_paths,
            deferrals: *deferrals,
            allowed,
        })
    }
    core_task::choose(&candidates).map_err(translate)
}

pub fn claim(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    parent: &str,
    baseline: Option<&str>,
) -> Result<Option<Child>> {
    execution::validate_lease(db, req, lease)?;
    authority::live_parent(db, lease, parent)?;
    let mut tasks = rows(db, &authority::identity(lease))?;
    let ready = available(db, lease, parent, &tasks)?;
    let Some((&selected, waiting)) = ready.split_first() else {
        return Ok(None);
    };
    if let Some(id) = baseline {
        verify_current_capture(db, req, crate::effects::Owner::Run(lease), id)?;
        require_published_capture(db, id)?;
    } else if lease.workspace_id.is_some() {
        return Err(conflict());
    }
    let mut task = tasks[selected].take();
    let contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
    let (active, _) = authority::mandate(db, lease, parent, &contract)?;
    let identity = digest(&json!(active));
    if identity != task["admission_digest"] {
        return Err(forbidden());
    }
    let id = field(&task, "id")?.to_owned();
    let mut versions = json!({});
    for key in &contract.depends_on {
        let source = get(db, key)?;
        if source["status"] != "accepted" || source["development_id"] != task["development_id"] {
            return Err(conflict());
        }
        versions[key] = source["revision"].clone();
    }
    let epoch = task["execution_epoch"]
        .as_u64()
        .ok_or_else(conflict)?
        .checked_add(1)
        .ok_or_else(conflict)?;
    let invocation = execution::begin_invocation(
        db,
        req,
        lease,
        &InvocationSpec {
            execution_key: format!("child/{id}/{epoch}"),
            kind: "subagent".into(),
            agent_ref: contract.template_ref.clone(),
            model_ref: Some(active.model_ref.clone()),
            parent_id: Some(parent.into()),
            task_id: Some(id.clone()),
            title: Some(contract.title.clone()),
        },
    )?;
    if !invocation.created {
        return Err(conflict());
    }
    let actor = field(&invocation.snapshot, "id")?.to_owned();
    let token = new_id("worker");
    task["invocation_id"] = json!(actor);
    task["baseline_snapshot_id"] = json!(baseline);
    task["module_inputs"] =
        json!(pipeline::input_versions(db, lease, &contract)?.ok_or_else(conflict)?);
    task["execution_epoch"] = json!(epoch);
    task["result"]["dependencies"] = versions;
    save(db, &mut task, Transition::Claim)?;
    if db.execute(
        "UPDATE zeek_delegations SET lease_token=?,lease_epoch=?,deferrals=0 WHERE id=? AND lease_epoch=? AND lease_token IS NULL",
        params![token,epoch,id,epoch-1])?!=1{return Err(conflict())}
    for &pos in waiting {
        db.execute(
            "UPDATE zeek_delegations SET deferrals=min(3,deferrals+1) WHERE id=?",
            [field(&tasks[pos], "id")?],
        )?;
    }
    if let Some(snapshot) = baseline {
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
            VALUES('snapshot',?,'child',?,'Admitted input snapshot') ON CONFLICT DO NOTHING",
            [snapshot, &id],
        )?;
    }
    let mut audience = scope(db, &task)?;
    audience["invocation_id"] = json!(actor);
    emit(
        db,
        req,
        "subagent.event",
        json!({"kind":"invocation","invocation_id":actor,
        "parent_invocation_id":parent,"agent_name":contract.template_ref,"status":"running","summary":null,
        "context_url":format!("/api/v1/invocations/{actor}/context")}),
        audience,
    )?;
    Ok(Some(Child {
        task_id: id,
        invocation: actor,
        token,
        epoch,
        binding: active,
        snapshot: task,
    }))
}

pub(super) fn owns(db: &Connection, lease: &Lease, child: &Child) -> Result<Value> {
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_delegations d JOIN zeek_runs r ON r.id=d.run_id AND r.generation=d.generation
         WHERE d.id=? AND d.run_id=? AND d.generation=? AND d.lease_token=? AND d.lease_epoch=?
          AND d.invocation_id=? AND r.worker_owner=? AND d.status IN ('running','cancelling')"
    )?.exists(params![child.id(),lease.run_id,lease.generation,child.token,child.epoch,
        child.invocation(),lease.token])? {return Err(stale())}
    get(db, child.id())
}

/// Progress saved by the child after it has consumed a complete input group.
pub fn child_checkpoint(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    child: &Child,
    state: Value,
    through: u64,
) -> Result<()> {
    execution::validate_lease(db, req, lease)?;
    let task = owns(db, lease, child)?;
    let (_, binding, _) = authority::verified_child(db, lease, child.invocation())?;
    if binding != child.binding || !state.is_object() {
        return Err(conflict());
    }
    let body = json!({"run_id":lease.run_id,"generation":lease.generation,"invocation_id":child.invocation(),
        "task_id":child.id(),"execution_epoch":child.epoch,"message_cursor":through,"state":state});
    let sealed = json!({"body":body,"digest":digest(&body)});
    db.execute(
        "UPDATE zeek_delegations SET context_json=? WHERE id=?",
        params![sealed.to_string(), child.id()],
    )?;
    mailbox::confirm(db, req, &task, through)
}

pub fn child_messages(db: &Connection, lease: &Lease, child: &Child) -> Result<Value> {
    let task = owns(db, lease, child)?;
    if task["status"] != "running" {
        return Err(conflict());
    }
    let position: Option<u64> = db
        .prepare_cached("SELECT cursor FROM zeek_delegation_receipts WHERE task_id=?")?
        .query_row([child.id()], |r| r.get(0))
        .optional()?;
    mailbox::page(db, child.id(), position.unwrap_or(0), 100)
}

pub enum Outcome {
    Succeeded(Value),
    Blocked(String),
    Failed(String),
    Cancelled,
    Unknown,
}

pub fn settle(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    child: &Child,
    completion: Outcome,
) -> Result<Value> {
    crate::effects::Owner::Run(lease).validate(db, req, true)?;
    let mut task = owns(db, lease, child)?;
    let uncertain=db.prepare_cached(
        "SELECT 1 FROM zeek_operations WHERE run_id=? AND json_extract(snapshot_json,'$.invocation_id')=?
         AND status IN ('unknown','running')"
    )?.exists([&lease.run_id,&child.invocation])?;
    let pending = db
        .prepare_cached(
            "SELECT 1 FROM zeek_delegation_messages WHERE task_id=?1 AND sequence>
             coalesce((SELECT cursor FROM zeek_delegation_receipts WHERE task_id=?1),0)",
        )?
        .exists([child.id()])?;
    let stopped = task["status"] == "cancelling";
    let action = if uncertain {
        Outcome::Unknown
    } else if stopped {
        Outcome::Cancelled
    } else if pending && matches!(completion, Outcome::Succeeded(_)) {
        Outcome::Blocked("A user message has not yet been applied.".into())
    } else {
        completion
    };
    let (transition, status, text, body) = match action {
        Outcome::Unknown => (
            Transition::Interrupted,
            "failed",
            "An action needs reconciliation.".into(),
            Value::Null,
        ),
        Outcome::Cancelled => {
            if !stopped {
                save(db, &mut task, Transition::Cancel)?;
            }
            (
                Transition::StopConfirmed,
                "cancelled",
                "Task stopped.".into(),
                Value::Null,
            )
        }
        Outcome::Blocked(reason) => (Transition::Block, "succeeded", reason, Value::Null),
        Outcome::Failed(reason) => (Transition::Fail, "failed", reason, Value::Null),
        Outcome::Succeeded(result) => {
            if !result.is_object()
                || result["summary"]
                    .as_str()
                    .is_none_or(|s| s.trim().is_empty())
            {
                return Err(Error::invalid("A child result needs a summary."));
            }
            let (_, binding, _) = authority::verified_child(db, lease, child.invocation())?;
            if binding != child.binding {
                return Err(forbidden());
            }
            (
                Transition::Succeed,
                "succeeded",
                field(&result, "summary")?.to_owned(),
                result,
            )
        }
    };
    let text: String = text.chars().take(32_768).collect();
    let proof = (!body.is_null()).then_some(body.clone());
    execution::finish_invocation(
        db,
        req,
        lease,
        child.invocation(),
        status,
        Some(&text),
        proof,
    )?;
    task["message"] = json!(text);
    task["result"]["delivery"] = body;
    save(db, &mut task, transition)?;
    let mut audience = scope(db, &task)?;
    audience["invocation_id"] = json!(child.invocation());
    emit(
        db,
        req,
        "subagent.event",
        json!({"kind":"invocation","invocation_id":child.invocation(),
        "parent_invocation_id":field(&execution::get_invocation(db,child.invocation())?,"parent_id")?,
        "agent_name":task["contract"]["template_ref"],"status":status,
        "summary":text,"context_url":format!("/api/v1/invocations/{}/context",child.invocation())}),
        audience,
    )?;
    Ok(task)
}

/// A dead child owner cannot publish effects or be restarted implicitly. Only
/// confirmed local completion allows explicit parent-directed continuation.
pub fn recover(db: &Connection, run: &str, generation: i64) -> Result<()> {
    let rows = db
        .prepare_cached(
            "SELECT d.id,EXISTS(SELECT 1 FROM zeek_operations o WHERE o.run_id=d.run_id
            AND json_extract(o.snapshot_json,'$.invocation_id')=d.invocation_id
            AND o.status IN ('unknown','running'))
        FROM zeek_delegations d JOIN zeek_invocations i ON i.id=d.invocation_id
        WHERE d.run_id=? AND d.generation=? AND d.status IN ('running','cancelling')
          AND i.status IN ('failed','cancelled')",
        )?
        .query_map(params![run, generation], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, bool>(1)?))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (id, uncertain) in rows {
        let mut task = get(db, &id)?;
        task["message"] = json!("The child executor stopped before reporting its result.");
        let transition = if uncertain {
            Transition::Interrupted
        } else if task["status"] == "cancelling" {
            Transition::StopConfirmed
        } else {
            Transition::Fail
        };
        save(db, &mut task, transition)?;
    }
    Ok(())
}

pub fn child_active(db: &Connection, lease: &Lease, child: &Child) -> Result<bool> {
    let task = owns(db, lease, child)?;
    Ok(task["status"] == "running")
}

/// Domain input for a single model exchange. Siblings are visible only when
/// explicitly declared dependencies at the accepted revision.
pub fn child_input(db: &Connection, req: &Call, lease: &Lease, child: &Child) -> Result<Value> {
    execution::validate_lease(db, req, lease)?;
    let task = owns(db, lease, child)?;
    let (_, binding, _) = authority::verified_child(db, lease, child.invocation())?;
    if binding != child.binding {
        return Err(forbidden());
    }
    let template = if let Some(reference) = task["contract"]["template_ref"].as_str() {
        let selected =
            crate::configuration::bind_template(db, lease.workspace_id.as_deref(), reference)?;
        selected["definition"]["system_prompt"].clone()
    } else {
        Value::Null
    };
    let mut dependencies = json!({});
    if let Some(references) = task["result"]["dependencies"].as_object() {
        for (id, revision) in references {
            let prior = get(db, id)?;
            if prior["revision"] != *revision
                || prior["status"] != "accepted"
                || prior["development_id"] != task["development_id"]
            {
                return Err(conflict());
            }
            dependencies[id] = json!({"summary":prior["message"],"revision":revision});
        }
    }
    let mut result =
        json!({"template":template,"assignment":task["contract"],"dependencies":dependencies});
    if task["contract"]["owner_key"].is_string() {
        result["module_pipeline"] = pipeline::assignment(db, lease, &task)?;
    }
    Ok(result)
}
