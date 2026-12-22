//! Ordered by real foreign keys. Each statement operates on a fixed set of
//! owners captured after the tombstone; no payload controls an identifier.
use crate::{Error, Result};
use rusqlite::{Connection, params};
use serde_json::Value;

pub(super) const OWN: &str = "WITH own(kind,id) AS NOT MATERIALIZED (
  SELECT kind,id FROM zeek_reclamation_members WHERE job_id=?1
) ";

const INVENTORY: &str = include_str!("inventory.sql");
pub(super) fn discover(db: &Connection, job: &str, session: &str) -> Result<()> {
    db.execute(
        "INSERT INTO zeek_reclamations(job_id,session_id,phase) VALUES(?,?,0)",
        [job, session],
    )?;
    for statement in INVENTORY
        .split(';')
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        db.execute(&(OWN.to_owned() + statement), [job])?;
    }
    Ok(())
}

// Name, column, membership category. Self-references are detached only
// inside the fenced execution and only after it no longer has workers.
const TABLES: &[(&str, &str, &str)] = &[
    ("events", "session_id", "session"),
    ("events", "job_id", "job"),
    ("events", "run_id", "run"),
    ("verification_admissions", "run_id", "run"),
    ("verification_reviews", "run_id", "run"),
    ("verification_steps", "invocation_id", "invocation"),
    ("verification_evidence", "run_id", "run"),
    ("workflow_edits", "run_id", "run"),
    ("workflow_nodes", "run_id", "run"),
    ("workflow_runs", "run_id", "run"),
    ("delegation_events", "task_id", "child"),
    ("delegation_messages", "task_id", "child"),
    ("delegation_receipts", "task_id", "child"),
    ("candidate_publications", "task_id", "child"),
    ("candidate_inputs", "task_id", "child"),
    ("delegation_commands", "run_id", "run"),
    ("delegations", "id", "child"),
    ("task_constraints", "session_id", "session"),
    ("contexts", "session_id", "session"),
    ("context_summaries", "session_id", "session"),
    ("context_previews", "session_id", "session"),
    ("development_routes", "session_id", "session"),
    ("history_handoffs", "run_id", "run"),
    ("history_answers", "run_id", "run"),
    ("history_runs", "run_id", "run"),
    ("history_jobs", "job_id", "job"),
    ("history_graph", "owner", "thread"),
    ("copy_snapshot_cursors", "working_copy_id", "working_copy"),
    ("changesets", "session_id", "session"),
    ("development_baselines", "development_id", "development"),
    ("replay_previews", "source_run_id", "run"),
    ("share_previews", "session_id", "session"),
    ("fork_previews", "source_session_id", "session"),
    ("fork_anchors", "source_session_id", "session"),
    ("history_graph", "owner", "run"),
    ("history_graph", "owner", "session"),
    ("change_revisions", "run_id", "run"),
    ("capture_changes", "snapshot_id", "capture"),
    ("capture_links", "working_copy_id", "working_copy"),
    ("file_notifications", "operation_id", "operation"),
    ("file_intents", "operation_id", "operation"),
    ("provider_continuations", "run_id", "run"),
    ("model_requests", "operation_id", "operation"),
    ("effect_permits", "operation_id", "operation"),
    ("operation_resolutions", "operation_id", "operation"),
    ("approvals", "operation_id", "operation"),
    ("browser_checkpoints", "process_id", "process"),
    ("launches", "process_id", "process"),
    ("processes", "operation_id", "operation"),
    ("mcp_launches", "connection_id", "connection"),
    ("mcp_connections", "id", "connection"),
    ("operations", "id", "operation"),
    ("stream_fragments", "attempt_id", "attempt"),
    ("message_streams", "attempt_id", "attempt"),
    ("usage_records", "run_id", "run"),
    ("attempts", "run_id", "run"),
    ("invocations", "run_id", "run"),
    ("run_checkpoints", "run_id", "run"),
    ("dispatch_order", "run_id", "run"),
    ("run_questions", "run_id", "run"),
    ("run_inputs", "run_id", "run"),
    ("run_continuations", "run_id", "run"),
    ("run_dispositions", "run_id", "run"),
    ("development_executions", "run_id", "run"),
    ("session_messages", "session_id", "session"),
    ("working_copies", "session_id", "session"),
    ("jobs", "id", "job"),
    ("runs", "id", "run"),
    ("graph_threads", "thread_id", "thread"),
    ("developments", "id", "development"),
];

pub(super) fn detach(db: &Connection, job: &str) -> Result<()> {
    for sql in [
        "UPDATE zeek_attempts SET parent_attempt_id=NULL WHERE parent_attempt_id IS NOT NULL
          AND run_id IN (SELECT id FROM own WHERE kind='run')",
        "UPDATE zeek_invocations SET parent_id=NULL WHERE parent_id IS NOT NULL
          AND run_id IN (SELECT id FROM own WHERE kind='run')",
        "UPDATE zeek_run_checkpoints SET parent_id=NULL WHERE parent_id IS NOT NULL
          AND run_id IN (SELECT id FROM own WHERE kind='run')",
        "DELETE FROM zeek_retention_pins WHERE owner_id IN (
            SELECT id FROM own WHERE kind NOT IN ('snapshot','artifact','message','capture'))",
        "DELETE FROM zeek_catalog_versions WHERE (kind='mcp_connection' AND id IN (
             SELECT id FROM own WHERE kind='connection')) OR (kind='approval' AND id IN (
             SELECT id FROM own WHERE kind='approval'))",
        "UPDATE zeek_sessions SET working_copy_id=NULL,active_run_id=NULL WHERE id IN (SELECT id FROM own WHERE kind='session')",
    ] {
        db.execute(&(OWN.to_owned() + sql), [job])?;
    }
    Ok(())
}

pub(super) const MESSAGE_PHASE: usize = 1 + TABLES.len();
pub(super) fn batch(db: &Connection, job: &str, index: usize) -> Result<usize> {
    let (table, column, kind) = TABLES[index - 1];
    let statement=format!("{OWN}DELETE FROM zeek_{table} WHERE rowid IN (
        SELECT rowid FROM zeek_{table} WHERE {column} IN (SELECT id FROM own WHERE kind='{kind}') LIMIT 128)");
    let count = db.prepare_cached(&statement)?.execute([job])?;
    if table == "working_copies" && count != 0 {
        db.execute(
            "UPDATE zeek_reclamations SET copies=copies+? WHERE job_id=?",
            params![count, job],
        )?;
    }
    Ok(count)
}

// Fork membership and explicit retention pins both keep the exact referenced
// version, even if the original sender's conversation is being removed.
pub(super) fn messages(db: &Connection, job: &str, session: &str) -> Result<usize> {
    let ids = db
        .prepare_cached(
            "SELECT id FROM zeek_reclamation_members WHERE job_id=? AND kind='message' LIMIT 12",
        )?
        .query_map([job], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    let mut deleted = 0;
    for id in &ids {
        db.execute(
            "DELETE FROM zeek_reclamation_members WHERE job_id=? AND kind='message' AND id=?",
            [job, id],
        )?;
        if db
            .prepare_cached(
                "SELECT 1 FROM zeek_messages m JOIN zeek_sessions s ON m.owner_session_id=s.id
             WHERE m.id=? AND s.id<>? AND s.purged_at IS NULL",
            )?
            .exists([id, session])?
        {
            continue;
        }
        let protected="WITH kept(version) AS (
            SELECT coalesce(l.frozen_version,m.version) FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
                WHERE l.message_id=?1 UNION
            SELECT cast(substr(target_id,length(?1)+2) AS INTEGER) FROM zeek_retention_pins
                WHERE target_kind='message_version' AND substr(target_id,1,length(?1)+1)=?1||':'
        ) ";
        let latest: Option<i64> = db
            .prepare_cached(&(protected.to_owned() + "SELECT max(version) FROM kept"))?
            .query_row([id], |r| r.get(0))?;
        db.prepare_cached(&(protected.to_owned()+
            "DELETE FROM zeek_message_search WHERE rowid IN (SELECT search_id FROM zeek_message_versions
               WHERE message_id=?1 AND version NOT IN kept)"))?.execute([id])?;
        db.prepare_cached(
            &(protected.to_owned()
                + "DELETE FROM zeek_message_versions WHERE message_id=?1 AND version NOT IN kept"),
        )?
        .execute([id])?;
        if let Some(version) = latest {
            let text:String=db.prepare_cached(
                "SELECT snapshot_json FROM zeek_message_versions WHERE message_id=? AND version=?"
            )?.query_row(params![id,version],|r|r.get(0))?;
            let msg: Value = serde_json::from_str(&text)?;
            db.execute("UPDATE zeek_messages SET version=?,turn_id=NULL,content_json=?,content_digest=?,source_ids=?
                   WHERE id=?",params![version,msg["content_blocks"].to_string(),
                    msg["content_digest"].as_str().ok_or_else(Error::unavailable)?,msg["source_ids"].to_string(),id])?;
        } else {
            deleted += db.execute("DELETE FROM zeek_messages WHERE id=?", [id])?;
            db.execute(
                "INSERT INTO zeek_reclamation_members VALUES(?,'removed_message',?)",
                [job, id],
            )?;
        }
    }
    if !ids.is_empty() {
        db.execute(
            "UPDATE zeek_reclamations SET removed=removed+?,shared=shared+? WHERE job_id=?",
            params![deleted, ids.len() - deleted, job],
        )?;
    }
    Ok(ids.len())
}
