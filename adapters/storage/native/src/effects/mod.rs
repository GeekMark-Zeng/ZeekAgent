//! The durable boundary between trusted admission and an externally observable action.
//! A worker never gets a second permit on replay of a started operation.
use crate::{Error, Result};
use rusqlite::Connection;
mod admission;
mod approvals;
pub(crate) mod edits;
pub(crate) use approvals::active as active_grant;
pub use edits::{ReviewedCall, explain_edit};
mod catalog;
pub mod command_snapshot;
pub mod external;
mod files;
pub mod host;
pub mod isolation;
pub(crate) mod job;
mod ledger;
pub(crate) mod mcp;
mod owned;
pub use owned::process_tool;
mod resolution;
mod screenshots;
pub use resolution::prepare_resolution;
pub(crate) use screenshots::{captures as browser_captures, latest as browser_report};
pub use screenshots::screenshots;
pub mod processes;
pub mod repository;
pub mod web;
pub(crate) use admission::admit_mcp_round;
pub use admission::{Admission, Admitted, Dispatch, admit, admit_reviewed, authority};
pub use catalog::{approval_page, handle};
pub use files::{FileIntent, file_result, save_file_intent};
pub(crate) use ledger::start;
pub use ledger::{Outcome, Owner, Plan, digest, get, recover, register, registered, settle};

pub const SCHEMA: &str = concat!(
    include_str!("schema.sql"),
    "\n",
    include_str!("catalog.sql"),
    "\n",
    include_str!("../conversations/forks/invalidate.sql")
);
pub const OPERATIONS: &[&str] = &[
    "resolveOperation",
    "listProcessBrowserScreenshots",
    "listRunUnknownOperations",
    "getRunUnknownOperation",
    "listRunOperations",
    "listJobOperations",
    "listApprovals",
    "listGrants",
    "listRunProcesses",
    "getApproval",
    "getGrant",
    "getOperation",
    "getProcess",
    "stopProcess",
    "decideApproval",
    "revokeGrant",
];

/// The full opaque epoch is still checked by storage at every boundary.
/// The OS broker also carries a compact value in its process receipt.
pub fn database_generation(epoch: &str) -> Result<u64> {
    use sha2::{Digest, Sha256};
    if epoch.is_empty() {
        return Err(Error::unavailable());
    }
    let hash = Sha256::digest(epoch.as_bytes());
    Ok(u64::from_be_bytes(hash[..8].try_into().map_err(|_| Error::unavailable())?).max(1))
}

fn conflict(reason: &str) -> Error {
    Error::new(409, "dependency_conflict", reason)
}

/// Jobs may belong to a run. Finishing a job requires settling its own effects;
/// finishing a run additionally requires every associated job to be settled.
pub fn ensure_settled(conn: &Connection, run_id: Option<&str>, job_id: Option<&str>) -> Result<()> {
    let (column, id) = match (run_id, job_id) {
        (_, Some(job)) if !job.is_empty() => ("job_id", job),
        (Some(run), None) if !run.is_empty() => ("run_id", run),
        _ => return Err(conflict("Missing effect owner.")),
    };
    let query = format!(
        "SELECT 1 FROM zeek_operations WHERE {column}=?1 AND status IN ('running','unknown')
         UNION ALL SELECT 1 FROM zeek_processes WHERE {column}=?1 AND status NOT IN ('exited','failed') LIMIT 1"
    );
    if conn.prepare_cached(&query)?.exists([id])? {
        return Err(conflict(
            "Reconcile the active or uncertain operation before continuing.",
        ));
    }
    Ok(())
}
