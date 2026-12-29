//! Durable child assignments. All grants are re-derived under an active
//! lease. An assignment result is not a formal verification decision.
use crate::{
    Call, Error, Reply, Result, emit,
    execution::{self, Lease},
    new_id, visible_run,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_delegation::{self as core_task, Status, TaskContract, Transition, digest};

pub const SCHEMA: &str = include_str!("schema.sql");
pub const OPERATIONS: &[&str] = &[
    "listAgentTasks",
    "listAgentTaskMessages",
    "sendAgentTaskMessage",
    "cancelAgentTask",
];

fn conflict() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The assignment scope, inputs or ownership changed.",
    )
}

fn stale() -> Error {
    Error::new(412, "version_conflict", "The assignment revision changed.")
}
fn forbidden() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The current assignment does not authorize this action.",
    )
}

fn translate(error: core_task::Error) -> Error {
    use core_task::Error as E;
    match error {
        E::Identity | E::Permission | E::Path => forbidden(),
        E::Stale => stale(),
        E::Contract => Error::new(422, "invalid_request", &error.to_string()),
        E::Unknown => Error::outstanding(),
        _ => conflict(),
    }
}

fn field<'a>(v: &'a Value, key: &str) -> Result<&'a str> {
    v[key]
        .as_str()
        .filter(|v| !v.trim().is_empty())
        .ok_or_else(conflict)
}

pub(crate) fn require_published_capture(db: &Connection, id: &str) -> Result<()> {
    if db
        .prepare_cached("SELECT 1 FROM zeek_candidate_inputs WHERE snapshot_id=?")?
        .exists([id])?
    {
        return Err(conflict());
    }
    Ok(())
}

fn transaction(db: &Connection, req: &Call) -> Result<()> {
    if db.is_autocommit()
        || req.epoch.is_empty()
        || !db
            .prepare_cached("SELECT 1 FROM native_profile WHERE id=1 AND epoch=?")?
            .exists([&req.epoch])?
    {
        return Err(conflict());
    }
    Ok(())
}

fn record_view(db: &Connection, id: &str) -> Result<Value> {
    let record: Option<(String, String)> = db
        .prepare_cached(
            "SELECT d.run_id,d.snapshot_json FROM zeek_delegations d
         JOIN zeek_runs r ON r.id=d.run_id AND r.session_id=d.session_id
         JOIN zeek_developments b ON b.id=d.development_id AND b.session_id=r.session_id
         WHERE d.id=? AND json_extract(d.snapshot_json,'$.id')=d.id
           AND json_extract(d.snapshot_json,'$.development_id')=d.development_id
           AND json_extract(d.snapshot_json,'$.generation')=d.generation
           AND json_extract(d.snapshot_json,'$.revision')=d.revision
           AND json_extract(d.snapshot_json,'$.status')=d.status
           AND json_extract(d.snapshot_json,'$.run_id')=d.run_id
           AND json_extract(d.snapshot_json,'$.invocation_id') IS d.invocation_id
           AND json_extract(d.snapshot_json,'$.logical_key')=d.logical_key",
        )?
        .query_row([id], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?;
    let (run, raw) = record.ok_or_else(Error::missing)?;
    visible_run(db, &run)?;
    Ok(serde_json::from_str(&raw)?)
}

fn get(db: &Connection, id: &str) -> Result<Value> {
    let task = record_view(db, id)?;
    let contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
    contract.validate().map_err(translate)?;
    Ok(task)
}

fn display(db: &Connection, id: &str) -> Result<Value> {
    let task = record_view(db, id)?;
    let contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
    if let Err(error) = contract.validate()
        && !history::historical_view(db, &task, &contract)?
    {
        return Err(translate(error));
    }
    Ok(task)
}

fn scope(db: &Connection, task: &Value) -> Result<Value> {
    let (session, turn): (String, String) = db
        .prepare_cached("SELECT session_id,turn_id FROM zeek_runs WHERE id=?")?
        .query_row([field(task, "run_id")?], |r| Ok((r.get(0)?, r.get(1)?)))?;
    Ok(
        json!({"session_id":session,"turn_id":turn,"run_id":task["run_id"],"generation":task["generation"]}),
    )
}

fn store_event(db: &Connection, task: &Value) -> Result<()> {
    let data = json!({"task_id":task["id"],"status":task["status"],"revision":task["revision"],
        "execution_epoch":task["execution_epoch"],"generation":task["generation"]});
    db.execute(
        "INSERT INTO zeek_delegation_events(development_id,task_id,payload_json) VALUES(?,?,?)",
        params![
            field(task, "development_id")?,
            field(task, "id")?,
            data.to_string()
        ],
    )?;
    Ok(())
}

fn save(db: &Connection, task: &mut Value, transition: Transition) -> Result<()> {
    let prior = task["revision"].as_u64().ok_or_else(conflict)?;
    let before: Status = serde_json::from_value(task["status"].clone())?;
    let after = before.next(transition).map_err(translate)?;
    if before == after
        && !matches!(
            transition,
            Transition::Takeover | Transition::DependencyChanged
        )
    {
        return Ok(());
    }
    task["revision"] = json!(prior.checked_add(1).ok_or_else(conflict)?);
    task["status"] = json!(after);
    if db.execute(
        "UPDATE zeek_delegations SET status=?1,revision=revision+1,snapshot_json=?2,
           invocation_id=json_extract(?2,'$.invocation_id'),
           lease_token=CASE WHEN ?1 IN ('running','cancelling') THEN lease_token ELSE NULL END
         WHERE id=?3 AND revision=?4 AND status=?5",
        params![
            field(task, "status")?,
            task.to_string(),
            field(task, "id")?,
            prior,
            serde_json::to_value(before)?.as_str()
        ],
    )? != 1
    {
        return Err(stale());
    }
    store_event(db, task)
}

fn current(db: &Connection, task: &Value, revision: u64, generation: u64) -> Result<()> {
    if task["revision"] != revision {
        return Err(stale());
    }
    if task["generation"] != generation {
        return Err(Error::new(
            409,
            "run_generation_conflict",
            "The task generation changed.",
        ));
    }
    let session = field(&scope(db, task)?, "session_id")?.to_owned();
    crate::conversations::require_session(db, &session, true)?;
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_runs r JOIN zeek_developments d ON d.session_id=r.session_id
           JOIN zeek_delegations a ON a.run_id=r.id AND a.development_id=d.id
           JOIN zeek_sessions s ON s.id=d.session_id
         WHERE a.id=? AND r.generation=a.generation AND a.working_copy_id IS s.working_copy_id
           AND a.workspace_id IS s.workspace_id AND json_extract(d.snapshot_json,'$.active_run_id')=r.id
           AND r.status IN ('queued','running','waiting_input','waiting_approval','paused')"
    )?.exists([field(task,"id")?])? {return Err(conflict())}
    Ok(())
}

mod authority;
mod history;
pub(crate) use history::{import_history, restore_prepared_reservations};
mod candidates;
mod controls;
pub use candidates::{PrivateInstructions, PrivateTree, candidate_task_id, private_tree};
pub use controls::{
    Command, Dispatch, command, dispatchable, events, prior, record_accept, unsettled,
    workflow_tasks_pending,
};
mod mailbox;
pub mod pipeline;
mod publication;
mod queue;
pub(crate) use authority::check_action;
pub(crate) use authority::scoped_command;
pub use authority::{
    artifact_allowed, pending_sources, read_artifact, source_copy_limit, track_inputs,
};
pub use authority::{constraints, decide_constraint, guard, guard_keyed};
pub use authority::{verify_model, workflow_controls};
pub use mailbox::handle;
pub(crate) use publication::verify_publication;
pub use publication::{Publication, accept, prepare_accept, prepare_delivery};
pub use queue::{Child, Outcome, child_checkpoint, child_messages, claim, settle, start};
pub use queue::{child_active, child_input, recover};

/// Record the shutdown intent while the session is still visible. A leased
/// child must acknowledge termination. Never infer a result for unknown work.
pub(crate) fn stop_session(db: &Connection, req: &Call, session: &str) -> Result<()> {
    transaction(db, req)?;
    let ids=db.prepare_cached(
        "SELECT id FROM zeek_delegations WHERE session_id=? AND status IN ('queued','running','blocked')
         AND NOT (status='blocked' AND mandate_json IS NULL AND lease_token IS NULL AND parent_id IS NULL
            AND EXISTS(SELECT 1 FROM zeek_developments d WHERE d.id=development_id AND d.status IN ('completed','cancelled')))
         ORDER BY ordinal"
    )?.query_map([session],|r|r.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
    for id in ids {
        let mut task = get(db, &id)?;
        mailbox::cancel(db, req, &mut task)?;
    }
    Ok(())
}
