//! The writer owns every transition. Arbitrary model JSON is only a proposal;
//! immutable bytes are checked outside SQLite and re-bound before publication.
use crate::{Error, Result, visible_run};
use rusqlite::{Connection, OptionalExtension};
use serde_json::{Value, json};
use zeekagent_verification::digest;
pub use zeekagent_verification::{Assessment, Decision, Next, Requirements};

pub const SCHEMA: &str = include_str!("schema.sql");
pub(crate) mod configured;
pub(crate) mod effective;
mod evidence;
mod feedback;
mod measurement;
pub mod module;
mod policy;
mod prepare;
mod provenance;
mod readiness;
mod record;
mod resolve;
mod revisions;
mod steps;
pub mod workflow;
pub use evidence::{bind_process, bind_read};
pub use measurement::{CaptureScope, DeveloperMeasurements};
pub(crate) use policy::goal_command;
pub(crate) use policy::{SELF_CHECK_VERSION, single_developer};
pub use policy::{current_policy, live_policy, self_directed};
pub use prepare::{
    FrozenReview, ReviewRequest, prepare, requested_at_open, required_for_run, requirements,
};
pub use readiness::test_outline;
pub(crate) use record::passed_document;
pub use record::{admit_repair, latest_decision, markdown, record, require_pass, review_admission};
pub use resolve::{Evaluated, Materialized};
pub use steps::{Reservation, Resume, reserve_step, settle_step, started_with, supersede};

fn field<'a>(v: &'a Value, key: &str) -> Result<&'a str> {
    v[key]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .ok_or_else(conflict)
}

fn abbreviations(lease: &crate::execution::Lease) -> bool {
    !lease.configuration["harness"]["disabled"]
        .as_array()
        .is_some_and(|flags| {
            flags
                .iter()
                .any(|name| name == "automatic_evidence_binding")
        })
}

fn input_revision(db: &Connection, run: &str) -> Result<u64> {
    Ok(db.query_row(
        "SELECT count(*) FROM zeek_run_inputs WHERE run_id=? AND status='applied'",
        [run],
        |row| row.get(0),
    )?)
}

fn conflict() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The review identity, authority or evidence is no longer current.",
    )
}

fn current(db: &Connection, run: &str) -> Result<Option<Value>> {
    visible_run(db, run)?;
    let row:Option<(String,String,String)>=db.prepare_cached(
        "SELECT v.version,v.document_digest,v.document_json FROM zeek_verification_reviews v
         JOIN zeek_runs r ON r.id=v.run_id AND r.generation=v.generation
         JOIN zeek_sessions s ON s.id=r.session_id AND s.working_copy_id=v.working_copy_id
         JOIN zeek_working_copies w ON w.id=s.working_copy_id AND w.workspace_id=s.workspace_id
         JOIN zeek_snapshots snap ON snap.id=v.snapshot_id AND snap.workspace_id=w.workspace_id
         JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
         LEFT JOIN zeek_developments d ON d.id=json_extract(r.snapshot_json,'$.development_id')
         WHERE r.id=?1 AND v.permission_revision=s.permission_revision
           AND NOT EXISTS (SELECT 1 FROM zeek_candidate_inputs WHERE snapshot_id=v.snapshot_id)
           AND v.policy_revision=coalesce((SELECT max(p.revision) FROM zeek_policy_commands p
                 WHERE p.run_id=r.id AND p.generation=r.generation AND p.development_id=d.id
                  AND p.execution_epoch=json_extract(c.snapshot_json,'$.development_epoch')),
                 json_extract(c.snapshot_json,'$.verification_policy.revision'),0)
           AND (d.id IS NULL OR (d.session_id=r.session_id
               AND json_extract(d.snapshot_json,'$.verification_policy.revision')=v.policy_revision))
           AND v.input_revision=(SELECT count(*) FROM zeek_run_inputs WHERE run_id=?1 AND status='applied')
           AND NOT EXISTS (SELECT 1 FROM zeek_run_inputs WHERE run_id=?1 AND status='pending')
         ORDER BY v.ordinal DESC LIMIT 1"
    )?.query_row([run],|row| Ok((row.get(0)?,row.get(1)?,row.get(2)?))).optional()?;
    let Some((version, expected, raw)) = row else {
        return Ok(None);
    };
    let doc: Value = serde_json::from_str(&raw)?;
    if doc["version"] != version || doc["run_id"] != run || digest(&doc) != expected {
        return Err(conflict());
    }
    Ok(Some(doc))
}

/// Keep the checkpoint projection tied to the same report revision. No
/// inherited evidence appears in the checkpoint of an appended user input.
pub fn checkpoint(db: &Connection, run_id: &str) -> Result<Value> {
    let Some(doc) = current(db, run_id)? else {
        return Ok(Value::Null);
    };
    if !evidence::matches_watermark(db, &doc)? {
        return Ok(Value::Null);
    }
    let mut report = doc["checkpoint"].clone();
    if !report.is_object() {
        return Err(conflict());
    }
    report["version"] = doc["version"].clone();
    Ok(json!({"round":doc["round"],"reports":{"acceptance":{"required":true,"report":report}}}))
}
