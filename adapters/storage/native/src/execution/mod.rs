//! Execution journals share the store's single transaction owner. No I/O
//! other than SQLite is performed while a worker claims or settles work.
mod approvals;
mod change_record;
mod changes;
pub(crate) mod changesets;
mod checkpoints;
mod comparison;
mod control;
mod copies;
pub(crate) use copies::review as copy_review;
mod git;
mod handover;
pub(crate) use handover::managed_permission;
pub use handover::transfer_at_boundary;
mod history;
pub mod input_digest;
mod inputs;
mod job_control;
mod job_workers;
mod jobs;
mod journal;
pub(crate) mod legacy;
pub use legacy::denied_by_history;
mod metrics;
mod queue;
mod recovery;
pub(crate) mod replay;
pub(crate) mod restore;
pub use replay::{replay_request, replay_source};
mod runs;
mod streams;
mod terminal;
mod usage;
#[cfg(windows)]
mod workspace;
#[cfg(windows)]
pub use workspace::{WorkspaceWatch, read_workspace};

pub(crate) use change_record::invocation_changes;
pub use change_record::{notify_changes, recorded_changes};
pub(crate) use changes::delivery::inspect_with_delivery;
pub use changes::delivery::read_with_delivery;
pub(crate) use changes::inspect_changes;
pub use changes::{CHANGE_READS, read_changes};
pub(crate) use checkpoints::{ExternalCheckpoint, McpCheckpoint};
pub use checkpoints::{
    ScopeCheckpoint, checkpoint, read_debug_checkpoint, replace_debug_checkpoint, save_checkpoint,
};
pub(crate) use comparison::ChangeDocuments;
pub use control::{apply, recover, recover_worker, resume_approved};
pub use copies::{
    CaptureStage, CopyReceiver, CopyTarget, PreparedCopy, capture_target, complete_capture,
    complete_copy, copy_target, prepare_copy, verify_current_capture,
};
pub use git::{GIT_READS, GitRunner, read_git};
pub use inputs::{Boundary, boundary};
pub use job_control::{
    cancel_connection_job, recover_jobs, resume_approved_job, wait_job_approval,
};
pub(crate) use job_control::{
    fence_coordination, park_coordination, reconcile_aborted_job, stop_job,
};
pub use job_workers::{claim_job, complete_job, complete_title, job_ready, validate_job_lease};
pub use jobs::enqueue_job;
pub(crate) use journal::begin_bound_attempt;
pub use journal::{
    AttemptSpec, InvocationSpec, Registered, begin_attempt, begin_invocation, finish_attempt,
    finish_invocation, get_attempt, get_invocation,
};
pub use queue::{claim, has_ready, record_disposition};
pub use runs::{
    continuing_proposal, effective_permission, live_permission, proposal_access, validate_lease,
};
pub(crate) use runs::{managed_source, owns_receipt};
pub use streams::{
    Delta, append_delta, append_deltas, complete_assistant, finish_message, publish_message,
};
pub use terminal::{continue_request, verify_continuation};
pub use zeekagent_kernel::{Action, JobLease, Lease, Limits, Outcome, Phase, PhaseState, Status};

use crate::{Call, Error, Result};
use rusqlite::Connection;
use serde_json::Value;

pub const SCHEMA: &str = include_str!("schema.sql");
pub const OPERATIONS: &[&str] = &[
    #[cfg(windows)]
    "getWorkspacePreview",
    #[cfg(windows)]
    "streamWorkspaceFileEvents",
    "listChangeSets",
    "createChangeSet",
    "getChangeSet",
    "listChangeFiles",
    "listRunArtifacts",
    "getRunOutputRate",
    "getRunMetrics",
    "getWorkspaceGitChanges",
    "getWorkspaceGitDiff",
    "listCheckpoints",
    "getCheckpointDetails",
    "getRunChanges",
    "getSessionFileChanges",
    "getRunChangeDiff",
    "resumeJob",
    "submitRunInput",
    "cancelRun",
    "resumeRun",
    "previewResume",
    "getInvocation",
    "listAttempts",
    "listInvocations",
    "listRunQuestions",
    "listRunInputs",
];

pub fn handle(db: &Connection, req: &Call) -> Result<crate::Reply> {
    match req.operation.as_str() {
        "listChangeSets" | "createChangeSet" | "getChangeSet" | "listChangeFiles" => {
            changesets::handle(db, req)
        }
        "listRunArtifacts" | "getRunMetrics" | "getRunOutputRate" => metrics::get(db, req),
        "listCheckpoints" => history::list(db, req),
        "getCheckpointDetails" => history::details(db, req),
        "resumeJob" => job_control::resume(db, req),
        "submitRunInput" => inputs::submit(db, req),
        "cancelRun" => control::cancel(db, req),
        "resumeRun" => control::resume(db, req),
        "getInvocation" => {
            let body = get_invocation(
                db,
                req.parameter("invocation_id").ok_or_else(Error::missing)?,
            )?;
            let version = body["version"].as_i64().ok_or_else(Error::unavailable)?;
            Ok(crate::Reply::json(200, body).version(version))
        }
        "listAttempts" | "listInvocations" | "listRunQuestions" | "listRunInputs" => {
            crate::conversations::catalog::list(db, req)
        }
        _ => Err(Error::missing()),
    }
}

fn conflict(reason: &str) -> Error {
    Error::new(409, "dependency_conflict", reason)
}

pub fn permission_revision(db: &Connection, session_id: &str) -> Result<u64> {
    crate::conversations::require_session(db, session_id, true)?;
    Ok(db.prepare_cached(
        "SELECT permission_revision FROM zeek_sessions WHERE id=? AND archived_at IS NULL AND deleted_at IS NULL"
    )?.query_row([session_id],|r|r.get(0))?)
}

fn transaction(db: &Connection, req: &Call) -> Result<()> {
    if db.is_autocommit() {
        return Err(Error::new(
            500,
            "internal_error",
            "Execution requires an owned transaction.",
        ));
    }
    if req.epoch.is_empty()
        || !db
            .prepare_cached("SELECT 1 FROM native_profile WHERE id=1 AND epoch=?")?
            .exists([&req.epoch])?
    {
        return Err(conflict("The database epoch changed."));
    }
    Ok(())
}

fn field<'a>(item: &'a Value, key: &str) -> Result<&'a str> {
    item[key]
        .as_str()
        .filter(|v| !v.is_empty())
        .ok_or_else(Error::unavailable)
}

/// A finished status does not discharge interrupted effects. Use the
/// ownership graph for decisions that would widen access or remove data.
pub fn session_has_blockers(db: &Connection, session: &str) -> Result<bool> {
    Ok(db.prepare_cached(
        "WITH owned_runs AS MATERIALIZED (SELECT id FROM zeek_runs WHERE session_id=?1),
              owned_jobs AS MATERIALIZED (SELECT id FROM zeek_jobs
                 WHERE json_extract(payload_json,'$.session_id')=?1 OR run_id IN owned_runs)
         SELECT 1 FROM zeek_runs WHERE id IN owned_runs AND status NOT IN ('succeeded','failed','cancelled')
         UNION ALL SELECT 1 FROM zeek_jobs WHERE id IN owned_jobs AND status NOT IN ('succeeded','failed','cancelled')
         UNION ALL SELECT 1 FROM zeek_operations WHERE (run_id IN owned_runs OR job_id IN owned_jobs)
             AND status IN ('running','unknown')
         UNION ALL SELECT 1 FROM zeek_processes WHERE (run_id IN owned_runs OR job_id IN owned_jobs)
             AND status NOT IN ('exited','failed')
         UNION ALL SELECT 1 FROM zeek_approvals WHERE (run_id IN owned_runs OR job_id IN owned_jobs)
             AND status='pending'
         UNION ALL SELECT 1 FROM zeek_invocations WHERE run_id IN owned_runs
             AND status NOT IN ('succeeded','failed','cancelled')
         UNION ALL SELECT 1 FROM zeek_attempts WHERE run_id IN owned_runs AND status='running'
         LIMIT 1"
    )?.exists([session])?)
}
