//! A legacy browser receipt belongs to a completed read-only validation.
//! This read-only projection neither creates a native launch/checkpoint nor
//! supplies a result to the live verifier.
use super::{Report, stale};
use crate::{Result, artifacts, history::original_snapshot};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::Value;

struct Receipt {
    session: String,
    process: String,
    operation: String,
    stdout: String,
}

/// The task view only links the most recent report with a published image.
/// An explicit process query can also refer to a report with no captures.
pub(super) fn select(
    db: &Connection,
    run: &str,
    generation: i64,
    process: Option<&str>,
) -> Result<Option<Report>> {
    let mut stmt = db.prepare_cached(
        "SELECT h.session_id,p.id,o.id,json_extract(p.snapshot_json,'$.stdout_artifact_id')
         FROM zeek_history_runs h
         JOIN zeek_sessions s ON s.id=h.session_id AND s.deleted_at IS NULL
         JOIN zeek_processes p ON p.run_id=h.run_id
         JOIN zeek_operations o ON o.id=p.operation_id AND o.run_id=p.run_id AND o.owner_key='run:'||h.run_id
         WHERE h.run_id=?1 AND o.generation=?2 AND (?3 IS NULL OR p.id=?3)
           AND p.status IN ('exited','failed') AND o.status='succeeded'
           AND json_extract(p.snapshot_json,'$.generation')=?2
           AND json_extract(o.snapshot_json,'$.normalized_action.browser_engine') IN ('chromium','webkit')
           AND json_extract(o.snapshot_json,'$.normalized_action.execution_scope')='readonly_snapshot'
           AND json_extract(o.snapshot_json,'$.result.process_id')=p.id
           AND json_extract(o.snapshot_json,'$.result.stdout_artifact_id')=
               json_extract(p.snapshot_json,'$.stdout_artifact_id')
           AND NOT EXISTS (SELECT 1 FROM zeek_launches WHERE process_id=p.id)
           AND (?3 IS NOT NULL OR (
             EXISTS (SELECT 1 FROM json_each(o.snapshot_json,'$.normalized_action.browser_scenario.calls')
                     WHERE json_extract(value,'$.tool')='browser_take_screenshot')
             AND EXISTS (
               SELECT 1 FROM zeek_retention_pins pin JOIN zeek_artifacts a ON a.id=pin.target_id
               WHERE pin.owner_kind='operation' AND pin.owner_id=o.id AND pin.target_kind='artifact'
                 AND pin.reason='Fixed browser SDK evidence'
                 AND json_extract(a.snapshot_json,'$.origin.session_id')=h.session_id
                 AND json_extract(a.snapshot_json,'$.origin.purpose')='evidence'
                 AND json_extract(a.snapshot_json,'$.status')='ready'
                 AND json_extract(a.snapshot_json,'$.media_type') IN ('image/jpeg','image/png'))))
          ORDER BY p.created_at DESC,p.id DESC LIMIT 1",
    )?;
    let row = stmt
        .query_row(params![run, generation, process], |row| {
            Ok(Receipt {
                session: row.get(0)?,
                process: row.get(1)?,
                operation: row.get(2)?,
                stdout: row.get(3)?,
            })
        })
        .optional()?;
    let Some(row) = row else { return Ok(None) };
    // This also rechecks the frozen operation, process and stdout artifact
    // against the digest-verified original entities and the live run owner.
    let meta = artifacts::get_for_session(db, &row.stdout, &row.session)?;
    let origin = &meta["origin"];
    if origin["kind"] != "process"
        || !origin["session_id"].is_null()
        || origin["run_id"] != run
        || origin["process_id"] != row.process
        || origin["stream"] != "stdout"
        || origin["complete"] != true
        || meta["status"] != "ready"
    {
        return Err(stale());
    }
    Ok(Some(Report {
        meta,
        session: row.session,
        historical_operation: Some(row.operation),
    }))
}

pub(super) fn pinned(
    db: &Connection,
    operation: &str,
    session: &str,
    asset: &Value,
    id: &str,
) -> Result<bool> {
    let mut pin = db.prepare_cached(
        "SELECT 1 FROM zeek_retention_pins
         WHERE owner_kind='operation' AND owner_id=?1 AND target_kind='artifact' AND target_id=?2
           AND reason='Fixed browser SDK evidence'",
    )?;
    Ok(asset["origin"]["kind"] == "upload"
        && asset["origin"]["purpose"] == "evidence"
        && asset["origin"]["session_id"] == session
        && pin.exists([operation, id])?
        && &original_snapshot(db, "zeek_artifacts", id)? == asset)
}
