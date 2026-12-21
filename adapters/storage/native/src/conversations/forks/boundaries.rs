//! A snapshot may be selected only if its manifest exists. Approximate
//! boundaries are kept as alternatives, never substituted for an exact one.
use super::pin;
use crate::{
    Result,
    conversations::{digest, nonempty},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::BTreeMap;

fn save(
    db: &Connection,
    session: &str,
    ordinal: i64,
    snapshot: &str,
    message: Option<&str>,
    version: Option<i64>,
    now: &str,
) -> Result<()> {
    let key = digest(
        &json!({"session":session,"ordinal":ordinal,"snapshot":snapshot,
        "message":message,"version":version}),
    )?;
    let anchor = format!("anchor_{}", key.trim_start_matches("sha256:"));
    db.execute("INSERT INTO zeek_fork_anchors(id,source_session_id,message_id,message_ordinal,message_version,
            snapshot_id,exact,created_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
        params![anchor,session,message,ordinal,version,snapshot,message.is_some(),now])?;
    pin(db, "snapshot", snapshot, "fork_anchor", &anchor)
}

pub(crate) fn confirm(
    db: &Connection,
    session: &str,
    copy: &str,
    snapshot: &str,
    time: &str,
) -> Result<()> {
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_mcp_connections WHERE session_id=?
             AND status NOT IN ('disconnected','failed')",
        )?
        .exists([session])?
    {
        return Ok(());
    }
    db.execute("INSERT INTO zeek_copy_snapshot_cursors(working_copy_id,effect_epoch,snapshot_epoch,snapshot_id)
       VALUES(?,0,0,?) ON CONFLICT(working_copy_id) DO UPDATE SET
           snapshot_epoch=effect_epoch,snapshot_id=excluded.snapshot_id",[copy,snapshot])?;
    let ordinal: i64 = db.query_row(
        "SELECT coalesce(max(ordinal),0) FROM zeek_session_messages WHERE session_id=?",
        [session],
        |r| r.get(0),
    )?;
    save(db, session, ordinal, snapshot, None, None, time)
}

pub(crate) fn message(db: &Connection, record: &Value) -> Result<()> {
    if record["status"] != "completed" {
        return Ok(());
    }
    let session = nonempty(record, "session_id")?;
    let id = nonempty(record, "id")?;
    let row:Option<(String,i64)>=db.prepare_cached(
        "SELECT c.snapshot_id,l.ordinal FROM zeek_sessions s
         JOIN zeek_copy_snapshot_cursors c ON c.working_copy_id=s.working_copy_id
         JOIN zeek_session_messages l ON l.session_id=s.id
         WHERE s.id=?1 AND l.message_id=?2 AND c.snapshot_id IS NOT NULL
           AND c.snapshot_epoch=c.effect_epoch
           AND NOT EXISTS (SELECT 1 FROM zeek_operations o
             WHERE o.status IN ('running','unknown')
             AND json_extract(o.snapshot_json,'$.execution_context.working_copy_id')=c.working_copy_id)
           AND NOT EXISTS(SELECT 1 FROM zeek_mcp_connections m WHERE m.session_id=s.id
              AND m.status NOT IN ('disconnected','failed'))"
    )?.query_row([session,id],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    if let Some((snap, ordinal)) = row {
        save(
            db,
            session,
            ordinal,
            &snap,
            Some(id),
            record["version"].as_i64(),
            nonempty(record, "updated_at")?,
        )?;
    }
    Ok(())
}

pub(super) fn options(
    db: &Connection,
    source: &Value,
    ordinal: i64,
    message: &str,
    version: i64,
) -> Result<Vec<Value>> {
    let mut named = BTreeMap::<String, Value>::new();
    let mut order = Vec::<String>::new();
    let session = nonempty(source, "id")?;
    if let Some(copy) = source["working_copy_id"].as_str()
        && source["parent_session_id"].is_null()
    {
        let initial: Option<String> = db
            .prepare_cached(
                "SELECT coalesce(json_extract(snapshot_json,'$.initial_snapshot_id'),
                     json_extract(snapshot_json,'$.base_snapshot_id')) FROM zeek_working_copies
             WHERE id=? AND session_id=?",
            )?
            .query_row([copy, session], |r| r.get(0))
            .optional()?;
        if let Some(id) = initial {
            order.push(id.clone());
            named.insert(
                id,
                json!({"message_ordinal":0,"at_requested_message":false}),
            );
        }
    }
    let mut anchors = db.prepare_cached(
        "SELECT message_id,message_version,message_ordinal,exact,snapshot_id FROM zeek_fork_anchors
         WHERE source_session_id=? AND message_ordinal<=? ORDER BY message_ordinal,id",
    )?;
    let mut rows = anchors.query(params![session, ordinal])?;
    while let Some(row) = rows.next()? {
        let id: Option<String> = row.get(0)?;
        let saved: Option<i64> = row.get(1)?;
        let exact =
            row.get::<_, bool>(3)? && id.as_deref() == Some(message) && saved == Some(version);
        let snapshot: String = row.get(4)?;
        if let Some(old) = named.get(&snapshot) {
            if old["at_requested_message"] == true {
                continue;
            }
        } else {
            order.push(snapshot.clone());
        }
        named.insert(
            snapshot,
            json!({"message_id":id,"message_version":saved,"message_ordinal":row.get::<_,i64>(2)?,
            "at_requested_message":exact}),
        );
    }
    let mut resolved = Vec::new();
    let mut manifest=db.prepare_cached(
        "SELECT s.snapshot_json,a.id FROM zeek_snapshots s LEFT JOIN zeek_artifacts a
          ON json_extract(a.snapshot_json,'$.origin.snapshot_id')=s.id
          AND json_extract(a.snapshot_json,'$.digest')=json_extract(s.snapshot_json,'$.manifest.digest')
         WHERE s.id=? AND s.workspace_id=? ORDER BY a.id LIMIT 1"
    )?;
    for id in order {
        let row: Option<(String, Option<String>)> = manifest
            .query_row(params![id, source["workspace_id"].as_str()], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })
            .optional()?;
        let Some((raw, file)) = row else {
            continue;
        };
        let meta: Value = serde_json::from_str(&raw)?;
        let item = &named[&id];
        resolved.push(json!({"snapshot_id":id,"message_id":item["message_id"],
            "message_version":item["message_version"],"message_ordinal":item["message_ordinal"],
            "at_requested_message":item["at_requested_message"],"digest":meta["manifest"]["digest"],
            "captured_at":meta["captured_at"],"kind":meta["kind"],"head":meta["head"],
            "manifest_artifact_id":file,"content_url":file.map(|v|format!("/api/v1/artifacts/{v}/content"))}));
    }
    Ok(resolved)
}

pub(super) fn inherit(
    db: &Connection,
    source: &str,
    child: &str,
    preview: &Value,
    now: &str,
) -> Result<()> {
    let mut anchors=db.prepare_cached(
        "SELECT a.message_id,a.message_version,a.message_ordinal,a.snapshot_id FROM zeek_fork_anchors a
         WHERE a.source_session_id=?1 AND a.snapshot_id IN (SELECT value FROM json_each(?2))
           AND a.message_ordinal<=(SELECT max(ordinal) FROM zeek_session_messages WHERE session_id=?3)
           AND (a.exact=0 OR EXISTS (SELECT 1 FROM zeek_session_messages l WHERE l.session_id=?3
              AND l.message_id=a.message_id AND l.frozen_version=a.message_version))
         ORDER BY a.message_ordinal,a.id"
    )?;
    let mut rows = anchors.query(params![
        source,
        preview["available_snapshot_ids"].to_string(),
        child
    ])?;
    while let Some(row) = rows.next()? {
        let id: Option<String> = row.get(0)?;
        save(
            db,
            child,
            row.get(2)?,
            &row.get::<_, String>(3)?,
            id.as_deref(),
            row.get(1)?,
            now,
        )?;
    }
    Ok(())
}
