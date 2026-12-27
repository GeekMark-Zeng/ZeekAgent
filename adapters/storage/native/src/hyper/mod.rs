//! Coordination state is journaled separately from conversations in the
//! workspace. Only a validated mandate can open a managed execution.
use crate::{Call, Error, Reply, Result, emit, execution, new_id, providers, settings};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_coordination::{Plan, directory::Workspace};

mod acceptance;
pub use acceptance::released_duties;
mod adoption;
pub(crate) mod registration;
pub use registration::prepare as prepare_registration;
mod config;
pub(crate) use config::{coordinator, inspect_state};
mod context;
mod controls;
mod conversations;
mod delivery;
mod followup;
pub(crate) use followup::earlier as earlier_instructions;
pub mod handoffs;
pub(crate) use handoffs::after_backup_restore;
mod directory;
mod history;
pub(crate) use history::{import_history, verify_settings};
mod dispatch;
mod replay;
pub(crate) use dispatch::live as handover;
pub(crate) use replay::replay_boundary;
pub(crate) mod jobs;
mod notices;
mod objectives;
mod pages;
mod planning;
pub(crate) mod preferences;
mod purpose;
mod replacement;
mod reports;
mod review;
pub(crate) use review::dispatch_receipt;
mod synthesis;
mod targets;
mod tasks;
mod validity;
pub(crate) use delivery::transition;
pub(crate) use dispatch::{
    Assignment, bind_continuation, bind_replay, bind_retry, continuation, retry_assignment,
};
pub use dispatch::{drive, validate_mandate};
pub(crate) use notices::milestone;
use pages::{flag, page, query};
pub(crate) use replacement::after_resolution;
pub use reports::submit as submit_report;
pub(crate) use validity::source_changed;

pub const SCHEMA: &str = concat!(
    include_str!("schema.sql"),
    "\n",
    include_str!("handoffs/schema.sql"),
    "\n",
    include_str!("purpose.sql"),
    "\n",
    include_str!("synthesis.sql"),
    "\n",
    include_str!("adoption/schema.sql")
);
pub const OPERATIONS: &[&str] = &[
    "ensureHyperWorkspace",
    "listHyperAdoptionCandidates",
    "adoptHyperTask",
    "getHyperWorkspaceProfile",
    "decideHyperWorkspacePurpose",
    "pauseHyperTask",
    "resumeHyperTask",
    "stopHyperTask",
    "detachHyperTask",
    "setHyperTaskPriority",
    "updateHyperTaskExecutionSettings",
    "listHyperTargetResolutions",
    "answerHyperTargetResolution",
    "resolveHyperTarget",
    "getHyperObjectiveContext",
    "listHyperContextSources",
    "listHyperContextInputPassages",
    "clearHyperObjectiveContext",
    "listHyperNotifications",
    "markHyperNotificationRead",
    "listHyperNotificationSources",
    "listHyperTaskReports",
    "getHyperLatestProgressReport",
    "listHyperDeliveryOutcomes",
    "listHyperWorkspaceActivity",
    "listHyperTasks",
    "getHyperTask",
    "listHyperTaskInstructions",
    "getHyperInstructionSource",
    "listHyperTaskDependencies",
    "getHyperAgent",
    "updateHyperAgent",
    "getHyperWorkspacePolicy",
    "updateHyperWorkspacePolicy",
    "getHyperNotificationPreferences",
    "updateHyperNotificationPreferences",
    "listHyperWorkspaces",
    "listHyperAgents",
    "listHyperConversations",
    "getHyperConversation",
    "deleteHyperConversation",
    "listHyperConversationTurns",
    "listHyperConversationInputs",
    "retryHyperConversationTurn",
    "markHyperConversationRead",
    "listHyperObjectives",
    "getHyperObjective",
    "createHyperObjective",
    "listHyperObjectiveInputs",
    "submitHyperObjectiveInput",
    "listHyperRequirements",
    "getHyperObjectiveProgress",
    "pauseHyperObjective",
    "resumeHyperObjective",
    "stopHyperObjective",
];

fn invalid(reason: &str) -> Error {
    Error::new(
        422,
        "invalid_request",
        "The coordination request is invalid.",
    )
    .details(json!({"reason":reason}))
}
fn conflict(reason: &str) -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "Coordination state changed. Refresh before continuing.",
    )
    .details(json!({"reason":reason}))
}
fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The current coordination scope does not authorize this action.",
    )
}
fn field<'a>(v: &'a Value, k: &str) -> Result<&'a str> {
    v[k].as_str()
        .filter(|s| !s.trim().is_empty())
        .ok_or_else(|| invalid("missing_field"))
}
fn version(req: &Call, current: i64) -> Result<()> {
    if req.version != Some(current) {
        return Err(Error::new(
            412,
            "version_conflict",
            "The selected revision is no longer current.",
        )
        .details(json!({"current_version":current})));
    }
    Ok(())
}
fn path<'a>(req: &'a Call, key: &str) -> Result<&'a str> {
    req.parameter(key).ok_or_else(Error::missing)
}
fn event(db: &Connection, req: &Call, name: &str, body: Value) -> Result<()> {
    emit(db, req, name, body, json!({})).map(|_| ())
}
fn copy(doc: &Value, fields: &[&str]) -> Value {
    let mut out = json!({});
    for &key in fields {
        if let Some(value) = doc.get(key) {
            out[key] = value.clone();
        }
    }
    out
}
fn compact(s: &str, max: usize) -> String {
    s.split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(max)
        .collect()
}
fn ok(value: Value) -> Reply {
    Reply::json(200, value)
}
fn check_epoch(req: &Call) -> Result<()> {
    let epoch = req.body["database_epoch"]
        .as_str()
        .or_else(|| query(req, "database_epoch"));
    if Some(req.epoch.as_str()) != epoch {
        return Err(conflict("database_epoch_changed"));
    }
    Ok(())
}
fn visible(db: &Connection, objective: &str) -> Result<String> {
    db.prepare_cached(
        "SELECT c.id FROM zeek_hyper_objectives g JOIN zeek_hyper_conversations c ON c.id=g.conversation_id
         WHERE g.id=? AND c.deleted_at IS NULL"
    )?.query_row([objective],|row|row.get(0)).optional()?.ok_or_else(Error::missing)
}

/// Retire the link once all execution effects have been reconciled. Keep the
/// original delegation and its receipts, never transfer ownership to a peer.
pub(crate) fn retire_session_bindings(
    db: &Connection,
    req: &Call,
    sessions: &[String],
) -> Result<()> {
    if db.is_autocommit() {
        return Err(Error::unavailable());
    }
    let rows = db
        .prepare_cached(
            "SELECT w.id,w.objective_id,w.run_id,w.version FROM zeek_hyper_work_items w
         WHERE w.session_id IN (SELECT value FROM json_each(?)) AND w.management_state='managed'",
        )?
        .query_map([serde_json::to_string(sessions)?], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, Option<String>>(2)?,
                r.get::<_, i64>(3)?,
            ))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (task, goal, run, v) in rows {
        if let Some(id) = run.as_deref() {
            crate::effects::ensure_settled(db, Some(id), None)?;
            if db
                .prepare_cached(
                    "SELECT 1 FROM zeek_runs WHERE id=?
                AND status NOT IN ('cancelled','succeeded','failed')",
                )?
                .exists([id])?
            {
                return Err(conflict("execution_active"));
            }
            handoffs::revoke_run(db, req, id)?;
        }
        db.execute(
            "UPDATE zeek_hyper_work_items SET management_state='source_retired',state='detached',
            version=version+1 WHERE id=?",
            [&task],
        )?;
        db.execute(
            "UPDATE zeek_hyper_requirements SET state='evidence_stale'
            WHERE owner_task_id=? AND state IN('local_verified','joint_verified')",
            [&task],
        )?;
        event(
            db,
            req,
            "hyper.task.changed",
            json!({"objective_id":goal,"task_id":task,"source_version":v+1}),
        )?;
        validity::refresh(db, req, &goal)?;
        objectives::changed(db, req, &goal)?;
    }
    Ok(())
}
pub fn handle(db: &Connection, req: &Call, limits: &Value) -> Result<Reply> {
    if req.epoch.is_empty() {
        return Err(Error::unavailable());
    }
    if !req.operation.starts_with("get") && !req.operation.starts_with("list") {
        check_epoch(req)?;
        if db.is_autocommit() {
            return Err(Error::unavailable());
        }
    }
    match req.operation.as_str() {
        op if handoffs::OPERATIONS.contains(&op) => handoffs::handle(db, req),
        "getHyperObjectiveContext"
        | "listHyperContextSources"
        | "listHyperContextInputPassages"
        | "clearHyperObjectiveContext" => context::handle(db, req),
        "pauseHyperTask"
        | "resumeHyperTask"
        | "stopHyperTask"
        | "detachHyperTask"
        | "setHyperTaskPriority"
        | "updateHyperTaskExecutionSettings" => controls::handle(db, req),
        "getHyperAgent"
        | "updateHyperAgent"
        | "getHyperWorkspacePolicy"
        | "updateHyperWorkspacePolicy"
        | "getHyperNotificationPreferences"
        | "updateHyperNotificationPreferences" => config::handle(db, req, limits),
        "ensureHyperWorkspace" => registration::ensure(db, req),
        "listHyperAdoptionCandidates" | "adoptHyperTask" => adoption::handle(db, req),
        "getHyperWorkspaceProfile" | "decideHyperWorkspacePurpose" => purpose::handle(db, req),
        "listHyperWorkspaces" | "listHyperAgents" => directory::handle(db, req),
        "listHyperTargetResolutions" | "answerHyperTargetResolution" | "resolveHyperTarget" => {
            targets::handle(db, req)
        }
        "listHyperNotifications" | "listHyperNotificationSources" | "markHyperNotificationRead" => {
            notices::handle(db, req)
        }
        "listHyperTaskReports"
        | "getHyperLatestProgressReport"
        | "listHyperDeliveryOutcomes"
        | "listHyperWorkspaceActivity" => reports::handle(db, req),
        "listHyperTasks"
        | "getHyperTask"
        | "listHyperTaskInstructions"
        | "getHyperInstructionSource"
        | "listHyperTaskDependencies" => tasks::handle(db, req),
        "getHyperConversation"
        | "listHyperConversations"
        | "deleteHyperConversation"
        | "listHyperConversationTurns"
        | "listHyperConversationInputs"
        | "retryHyperConversationTurn"
        | "markHyperConversationRead" => conversations::handle(db, req),
        "createHyperObjective" | "submitHyperObjectiveInput" => objectives::submit(db, req),
        _ => objectives::handle(db, req),
    }
}
