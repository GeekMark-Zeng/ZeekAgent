//! Parent commands are accepted only on the current generation and revision.
//! A retry after committing a command returns the original observation.
use super::*;
use core_task::{Pending, Target};
use std::collections::BTreeSet;

pub struct Command<'a> {
    pub parent: &'a str,
    pub name: &'a str,
    pub arguments: &'a Value,
    pub key: &'a str,
}

impl Command<'_> {
    fn fingerprint(&self) -> String {
        digest(&json!([self.parent, self.name, self.arguments]))
    }

    fn authorize(&self, db: &Connection, req: &Call, lease: &Lease) -> Result<bool> {
        let (_, steered) = execution::proposal_access(db, req, lease)?;
        if self.name == "publish_module_delivery"
            && execution::get_invocation(db, self.parent)?["kind"] == "subagent"
        {
            let (_, binding, _) = authority::verified_child(db, lease, self.parent)?;
            if !self.arguments.is_object()
                || self.key.trim().is_empty()
                || self.key.len() > 1024
                || !binding.tools.contains(self.name)
            {
                return Err(forbidden());
            }
            return Ok(steered);
        }
        if !(zeekagent_tools::COORDINATION.contains(&self.name)
            || zeekagent_tools::MODULE_TOOLS.contains(&self.name))
            || self.key.trim().is_empty()
            || self.key.len() > 1024
            || !self.arguments.is_object()
            || !authority::live_parent(db, lease, self.parent)?.contains(self.name)
        {
            return Err(forbidden());
        }
        Ok(steered)
    }
}

pub fn prior(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    command: &Command<'_>,
) -> Result<Option<Value>> {
    let steered = command.authorize(db, req, lease)?;
    let row: Option<(String, String)> = db
        .prepare_cached(
            "SELECT request_digest,response_json FROM zeek_delegation_commands
         WHERE run_id=? AND generation=? AND actor=? AND logical_key=?",
        )?
        .query_row(
            params![lease.run_id, lease.generation, command.parent, command.key],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?;
    match row {
        Some((expected, raw)) if expected == command.fingerprint() => {
            Ok(Some(serde_json::from_str(&raw)?))
        }
        Some(_) => Err(Error::new(
            409,
            "idempotency_conflict",
            "The task command has different inputs.",
        )),
        None if steered => Err(conflict()),
        None => Ok(None),
    }
}

pub(super) fn record(
    db: &Connection,
    lease: &Lease,
    command: &Command<'_>,
    value: Value,
) -> Result<Value> {
    db.execute(
        "INSERT INTO zeek_delegation_commands(run_id,generation,actor,logical_key,request_digest,response_json)
         VALUES(?,?,?,?,?,?)",params![lease.run_id,lease.generation,command.parent,
            command.key,command.fingerprint(),value.to_string()]
    )?;
    Ok(value)
}

pub fn record_accept(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    command: &Command<'_>,
    plan: Publication,
) -> Result<Value> {
    if let Some(prior) = prior(db, req, lease, command)? {
        return Ok(prior);
    }
    let args = command.arguments;
    if command.parent != plan.parent
        || command.name != "reply_agent_task"
        || args["task_id"] != plan.task
        || args["expected_revision"] != plan.revision
        || args["action"] != if plan.takeover { "takeover" } else { "accept" }
        || !args["contract_update"].is_null()
        || args["writable_paths"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
    {
        return Err(forbidden());
    }
    record(db, lease, command, accept(db, req, lease, plan)?)
}

pub(super) fn settled(db: &Connection, task: &Value) -> Result<()> {
    let id = field(task, "id")?;
    let status: Status = serde_json::from_value(task["status"].clone())?;
    if status.active()
        || status == Status::Queued
        || task["result"]["main_takeover"] == true
        || task["result"]["steering_retired"] == true
        || task["result"]["constraint_suspended"] == true
    {
        return Err(conflict());
    }
    if db.prepare_cached(
        "SELECT 1 FROM zeek_operations o WHERE o.run_id=?1 AND o.status IN ('running','unknown') AND
          (EXISTS(SELECT 1 FROM zeek_invocations i WHERE i.id=json_extract(o.snapshot_json,'$.invocation_id')
            AND json_extract(i.snapshot_json,'$.task_id')=?2)
           OR EXISTS(SELECT 1 FROM zeek_candidate_publications p WHERE p.run_id=o.run_id
             AND p.logical_key=o.logical_key AND p.task_id=?2))"
    )?.exists([field(task,"run_id")?,id])?{
        return Err(Error::outstanding())
    }
    Ok(())
}

pub(super) fn change_dependencies(db: &Connection, origin: &Value) -> Result<()> {
    let tasks = queue::rows(db, field(origin, "development_id")?)?;
    let contracts = tasks
        .iter()
        .map(|row| serde_json::from_value::<TaskContract>(row["contract"].clone()))
        .collect::<serde_json::Result<Vec<_>>>()?;
    let pending = tasks
        .iter()
        .zip(contracts.iter())
        .map(|(row, c)| {
            Ok(Pending {
                id: field(row, "id")?,
                status: serde_json::from_value(row["status"].clone())?,
                dependencies: &c.depends_on,
                writable_paths: &c.writable_paths,
                deferrals: 0,
                allowed: false,
            })
        })
        .collect::<Result<Vec<_>>>()?;
    let affected = core_task::provenance(&pending, field(origin, "id")?).map_err(translate)?;
    for id in affected {
        let mut task = get(db, id)?;
        if matches!(field(&task, "status")?, "cancelled" | "failed")
            || task["result"]["main_takeover"] == true
        {
            continue;
        }
        task["message"] =
            json!("An accepted input changed. Recheck the dependency before resuming.");
        task["result"]["invalidated_by"] = origin["id"].clone();
        save(db, &mut task, Transition::DependencyChanged)?;
    }
    Ok(())
}

pub(super) fn resume(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    command: &Command<'_>,
    task: &mut Value,
) -> Result<()> {
    settled(db, task)?;
    let args = command.arguments;
    let id = field(task, "id")?.to_owned();
    let message = field(args, "message")?;
    if message.chars().count() > 32_768 {
        return Err(conflict());
    }
    let mut contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
    if let Some(update) = args.get("contract_update").filter(|v| !v.is_null()) {
        contract.task = field(update, "task")?.into();
        contract.acceptance_criteria =
            serde_json::from_value(update["acceptance_criteria"].clone())?;
        contract.non_goals = serde_json::from_value(update["non_goals"].clone())?;
    }
    if let Some(paths) = args["writable_paths"].as_array() {
        for path in paths {
            let path = path.as_str().ok_or_else(forbidden)?;
            if !contract.writable_paths.iter().any(|p| p == path) {
                if let Some(read) = &mut contract.read_paths {
                    let item: Target = serde_json::from_value(json!({"kind":"file","path":path}))?;
                    if !read.contains(&item) {
                        read.push(item);
                    }
                }
                contract.writable_paths.push(path.to_owned());
            }
        }
    }
    let (binding, _) = authority::mandate(db, lease, command.parent, &contract)?;
    let tasks = queue::rows(db, &authority::identity(lease))?;
    queue::validate_ownership(&tasks, &contract, Some(&id))?;
    pipeline::bind(db, req, lease, &id, &contract)?;
    change_dependencies(db, task)?;
    let fingerprint = digest(&json!(binding));
    db.execute("UPDATE zeek_delegations SET mandate_json=?,admitted_digest=?,permission_revision=?,context_json=NULL
        WHERE id=?",params![serde_json::to_string(&binding)?,fingerprint,
            execution::permission_revision(db,&lease.session_id)?,id])?;
    task["contract"] = json!(contract);
    task["admission_digest"] = json!(fingerprint);
    task["message"] = json!(message);
    task["invocation_id"] = Value::Null;
    if let Some(result) = task["result"].as_object_mut() {
        result.remove("delivery");
        result.remove("invalidated_by");
    }
    save(db, task, Transition::Resume)?;
    mailbox::send(
        db,
        req,
        task,
        command.key,
        &json!({"kind":"guidance","content":message}),
        false,
    )?;
    Ok(())
}

pub fn command(db: &Connection, req: &Call, lease: &Lease, command: &Command<'_>) -> Result<Value> {
    if !zeekagent_tools::COORDINATION.contains(&command.name) {
        return Err(forbidden());
    }
    if let Some(prior) = prior(db, req, lease, command)? {
        return Ok(prior);
    }
    let args = command.arguments;
    if command.name == "start_agent_task" {
        let contract = serde_json::from_value(args.clone())
            .map_err(|_| Error::invalid("Invalid task contract."))?;
        let result = start(db, req, lease, command.parent, command.key, contract)?;
        return record(db, lease, command, result);
    }
    let id = field(args, "task_id")?;
    let mut task = get(db, id)?;
    current(
        db,
        &task,
        args["expected_revision"].as_u64().ok_or_else(stale)?,
        lease.generation.try_into().map_err(|_| conflict())?,
    )?;
    if task["run_id"] != lease.run_id
        || task["development_id"] != authority::identity(lease)
        || !db
            .prepare_cached("SELECT 1 FROM zeek_delegations WHERE id=? AND parent_id=?")?
            .exists([id, command.parent])?
    {
        return Err(forbidden());
    }
    match command.name {
        "cancel_agent_task" => mailbox::cancel(db, req, &mut task)?,
        "send_agent_task_message" => {
            let response = mailbox::send(db, req, &task, command.key, args, false)?;
            return record(db, lease, command, response);
        }
        "reply_agent_task" if args["action"] == "resume" => {
            resume(db, req, lease, command, &mut task)?
        }
        "reply_agent_task" if args["action"] == "retire" => {
            settled(db, &task)?;
            change_dependencies(db, &task)?;
            task["result"]["steering_retired"] = json!(true);
            task["result"]["main_takeover"] = json!(true);
            save(db, &mut task, Transition::Takeover)?;
        }
        _ => return Err(forbidden()),
    }
    record(db, lease, command, task)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Dispatch {
    Idle,
    Waiting,
    Ready,
}

pub fn dispatchable(db: &Connection, req: &Call, lease: &Lease, parent: &str) -> Result<Dispatch> {
    execution::validate_lease(db, req, lease)?;
    let development = authority::identity(lease);
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_delegations WHERE development_id=? AND run_id=? AND generation=?
         AND status='queued' AND parent_id=?",
        )?
        .exists(params![development, lease.run_id, lease.generation, parent])?
    {
        return Ok(Dispatch::Idle);
    }
    authority::live_parent(db, lease, parent)?;
    if queue::available(db, lease, parent, &queue::rows(db, &development)?)?.is_empty() {
        Ok(Dispatch::Waiting)
    } else {
        Ok(Dispatch::Ready)
    }
}

pub fn unsettled(db: &Connection, run: &str, generation: i64) -> Result<bool> {
    Ok(pipeline::incomplete(db,run,generation)? || db.prepare_cached(
        "SELECT 1 FROM zeek_delegations d WHERE d.run_id=? AND d.generation=? AND d.status<>'accepted'
          AND coalesce(json_extract(d.snapshot_json,'$.result.main_takeover'),0)=0
          AND coalesce(json_extract(d.snapshot_json,'$.result.steering_retired'),0)=0
          UNION ALL SELECT 1 FROM zeek_workflow_runs WHERE run_id=?1 AND generation=?2 AND inline_seal IS NOT NULL"
    )?.exists(params![run,generation])?)
}

/// Only a settled, parent-owned disposition lets a workflow advance. Child
/// completion does not confer permission to publish its candidate.
pub fn workflow_tasks_pending(db: &Connection, lease: &Lease, parent: &str) -> Result<bool> {
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_delegations d WHERE d.run_id=? AND d.generation=? AND d.parent_id=?
            AND d.status<>'accepted' AND coalesce(json_extract(d.snapshot_json,'$.result.main_takeover'),0)=0
            AND coalesce(json_extract(d.snapshot_json,'$.result.steering_retired'),0)=0"
    )?.exists(params![lease.run_id,lease.generation,parent])?)
}

pub fn events(db: &Connection, req: &Call, lease: &Lease, command: &Command<'_>) -> Result<Value> {
    command.authorize(db, req, lease)?;
    if !matches!(command.name, "get_agent_tasks" | "wait_agent_tasks") {
        return Err(forbidden());
    }
    let args = command.arguments;
    let after = args["after_cursor"].as_u64().unwrap_or(0);
    let limit = args["limit"].as_u64().unwrap_or(32);
    let ids = args
        .get("task_ids")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
        .map(|v| v.as_str().ok_or_else(forbidden))
        .collect::<Result<BTreeSet<_>>>()?;
    if !(1..=64).contains(&limit) || ids.len() > 64 || after > i64::MAX as u64 {
        return Err(conflict());
    }
    let dev = authority::identity(lease);
    let workflow = execution::get_invocation(db, command.parent)?["kind"] == "workflow";
    let mut query = db.prepare_cached(
        "SELECT e.task_id,max(e.sequence) AS last FROM zeek_delegation_events e
         JOIN zeek_delegations d ON d.id=e.task_id AND d.development_id=e.development_id
         LEFT JOIN zeek_invocations i ON i.id=d.parent_id
         WHERE e.development_id=?1 AND e.sequence>?2 AND d.session_id=?3
           AND ((?4 AND d.parent_id=?5) OR (NOT ?4 AND coalesce(json_extract(i.snapshot_json,'$.kind'),'')<>'workflow'))
         GROUP BY e.task_id ORDER BY last",
    )?;
    let mut rows = query.query(params![
        dev,
        after,
        lease.session_id,
        workflow,
        command.parent
    ])?;
    let mut cursor = after;
    let mut items = vec![];
    let mut more = false;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let sequence: u64 = row.get(1)?;
        if !ids.is_empty() && !ids.contains(id.as_str()) {
            continue;
        }
        let task = get(db, &id)?;
        if after == 0
            && ids.is_empty()
            && args["include_completed"] != true
            && (task["status"] == "accepted" || task["result"]["main_takeover"] == true)
        {
            cursor = sequence;
            continue;
        }
        if items.len() as u64 == limit {
            more = true;
            break;
        }
        cursor = sequence;
        if ids.is_empty() {
            items.push(json!({"id":id,"task_id":id,"title":task["contract"]["title"],"revision":task["revision"],
               "status":task["status"],"message":task["message"],"depends_on":task["contract"]["depends_on"],
               "writable_paths":task["contract"]["writable_paths"]}));
        } else {
            items.push(task);
        }
    }
    let active:bool=db.prepare_cached(
        "SELECT 1 FROM zeek_delegations d LEFT JOIN zeek_invocations i ON i.id=d.parent_id
         WHERE d.development_id=?1 AND d.status IN ('queued','running','cancelling')
           AND ((?2 AND d.parent_id=?3) OR (NOT ?2 AND coalesce(json_extract(i.snapshot_json,'$.kind'),'')<>'workflow'))"
    )?.exists(params![dev,workflow,command.parent])?;
    Ok(json!({"items":items,"cursor":cursor,"has_more":more,"active":active}))
}
