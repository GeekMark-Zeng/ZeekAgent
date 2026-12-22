//! The old process writer stored a run and process reference on each stream
//! artifact. Derive its session only from the original receipt and its live,
//! non-retired projection. Never rewrite the artifact or authorize a write.
use std::borrow::Cow;

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::Value;

use crate::{Error, Result, history::original_snapshot};

pub(super) fn read_origin<'a>(db: &Connection, meta: &'a Value) -> Result<Cow<'a, Value>> {
    let origin = &meta["origin"];
    if origin["kind"] != "process" || !origin["session_id"].is_null() || origin["run_id"].is_null()
    {
        return Ok(Cow::Borrowed(origin));
    }
    let run = origin["run_id"].as_str().ok_or_else(Error::missing)?;
    let process = origin["process_id"].as_str().ok_or_else(Error::missing)?;
    let id = meta["id"].as_str().ok_or_else(Error::missing)?;
    let key = match origin["stream"].as_str() {
        Some("stdout") => "stdout_artifact_id",
        Some("stderr") => "stderr_artifact_id",
        _ => return Err(Error::missing()),
    };
    let mut query = db.prepare_cached(
            "SELECT r.session_id,o.id,o.generation,p.snapshot_json,o.snapshot_json FROM zeek_history_runs h
             JOIN zeek_runs r ON r.id=h.run_id AND r.session_id=h.session_id AND r.config_snapshot_id=h.config_id
             JOIN zeek_processes p ON p.id=?2 AND p.run_id=r.id
             JOIN zeek_operations o ON o.id=p.operation_id AND o.run_id=p.run_id AND o.owner_key='run:'||r.id
             WHERE h.run_id=?1 AND o.generation<=r.generation
               AND p.status IN ('exited','failed') AND o.status IN ('succeeded','failed')
               AND NOT EXISTS(SELECT 1 FROM zeek_launches WHERE process_id=p.id)",
    )?;
    let (session, operation, generation, saved_process, saved_operation) = query
        .query_row([run, process], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, i64>(2)?,
                row.get::<_, String>(3)?,
                row.get::<_, String>(4)?,
            ))
        })
        .optional()?
        .ok_or_else(Error::missing)?;
    let receipt = original_snapshot(db, "zeek_processes", process)?;
    let action = original_snapshot(db, "zeek_operations", &operation)?;
    if &original_snapshot(db, "zeek_artifacts", id)? != meta
        || serde_json::from_str::<Value>(&saved_process)? != receipt
        || serde_json::from_str::<Value>(&saved_operation)? != action
        || receipt["id"] != process
        || receipt["operation_id"] != operation
        || receipt["run_id"] != run
        || receipt["generation"] != generation
        || action["id"] != operation
        || action["run_id"] != run
        || action["generation"] != generation
    {
        return Err(Error::missing());
    }
    let linked = match origin["complete"].as_bool() {
        Some(true) => {
            receipt[key] == id
                && action["result"][key] == id
                && action["result"]["process_id"] == process
        }
        Some(false) => db
            .prepare_cached(
                "SELECT 1 FROM zeek_retention_pins WHERE target_kind='artifact' AND target_id=?1
                 AND owner_kind='process' AND owner_id=?2 AND reason='Managed process output'",
            )?
            .exists(params![id, process])?,
        None => false,
    };
    if !linked {
        return Err(Error::missing());
    }
    let mut scoped = origin.clone();
    scoped["session_id"] = Value::String(session);
    Ok(Cow::Owned(scoped))
}
