//! Restore the run feed from a single SQLite read snapshot. The returned
//! history cursor is a normal, scope-bound listMessages cursor, while the
//! event cursor resumes at exactly the same commit.
use rusqlite::Connection;
use serde_json::{Value, json};

use super::{current, messages, nonempty, parameter, unavailable};
use crate::{Call, Reply, Result, events::Subscription};

fn visible_run(conn: &Connection, id: &str) -> Result<Value> {
    crate::visible_run(conn, id)?;
    let run = current(conn, "run", id)?;
    let pristine = conn
        .prepare_cached(
            "SELECT 1 FROM zeek_runs r JOIN zeek_graph_threads t
          ON t.session_id=r.session_id AND t.thread_id=r.thread_id
         JOIN zeek_turns u ON u.session_id=r.session_id AND u.id=r.turn_id
         WHERE r.id=? AND r.status='queued' AND r.generation=1
           AND r.worker_owner IS NULL AND r.slot_session_id IS NULL AND r.active_since IS NULL
           AND t.status='queued' AND t.graph_version='zeek-native-v1' AND u.status='queued'
           AND r.session_id=json_extract(r.snapshot_json,'$.session_id')
           AND r.turn_id=json_extract(r.snapshot_json,'$.turn_id')
           AND r.thread_id=json_extract(r.snapshot_json,'$.thread_id')
           AND r.version=json_extract(r.snapshot_json,'$.version')
           AND r.generation=json_extract(r.snapshot_json,'$.generation')
           AND t.config_digest=json_extract(r.snapshot_json,'$.config_digest')",
        )?
        .exists([id])?;
    // A freshly admitted run has no child projections. An imported,
    // interrupted or inconsistent run must never be shown as missing none.
    if !pristine
        || run["id"] != id
        || run["status"] != "queued"
        || run["checkpoint_sync"] != "unverified"
        || !run["checkpoint_ref"].is_null()
        || ["pending_input_ids", "pending_approval_ids", "phases"]
            .iter()
            .any(|k| !run[*k].as_array().is_some_and(Vec::is_empty))
    {
        return Err(unavailable("A consistent run snapshot is not available."));
    }
    Ok(run)
}

pub(super) fn get(conn: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "run_id")?;
    let run = visible_run(conn, id)?;
    let session = nonempty(&run, "session_id")?;
    let mut list = Call::new("listMessages");
    list.path.insert("session_id".into(), session.into());
    list.query.insert("limit".into(), "100".into());
    list.now.clone_from(&req.now);
    let mut messages = messages::list(conn, &list)?.body;
    let mut links = json!({});
    if let Some(cursor) = messages["next_cursor"].as_str() {
        // Current service identifiers contain no reserved URI characters.
        if !session
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-._~".contains(&b))
        {
            return Err(unavailable(
                "The history link cannot be represented safely.",
            ));
        }
        links["messages"] = json!(format!(
            "/api/v1/sessions/{session}/messages?cursor={cursor}"
        ));
    }
    let (head, cursor) = Subscription::new(None, Some(id.to_owned()), false)?.at_head(conn)?;
    let mut result = json!({
        "snapshot_version":head.max(1),"snapshot_cursor":cursor,"page_links":links,
        "checkpoint_sync":run["checkpoint_sync"],"questions":[],"inputs":[],"invocations":[],"approvals":[]
    });
    result["run"] = run;
    result["messages"] = messages["items"].take();
    Ok(Reply::json(200, result))
}
