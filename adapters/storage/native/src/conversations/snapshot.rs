//! Restore the run feed from a single SQLite read snapshot. The returned
//! history cursor is a normal, scope-bound listMessages cursor, while the
//! event cursor resumes at exactly the same commit.
use rusqlite::{Connection, params};
use serde_json::{Value, json};

use super::{catalog, current, messages, nonempty, parameter, unavailable};
use crate::{Call, Reply, Result, effects, events::Subscription};

fn visible_run(conn: &Connection, id: &str) -> Result<Value> {
    crate::visible_run(conn, id)?;
    let run = current(conn, "run", id)?;
    // A partially answered approval group may still name decisions already
    // made. Every reference must belong to this owner and every pending
    // record must appear in the projected state.
    let valid=conn.prepare_cached(
        "SELECT 1 FROM zeek_runs r JOIN zeek_graph_threads g ON g.thread_id=r.thread_id AND g.session_id=r.session_id
         WHERE r.id=?1 AND g.status=r.status AND r.id=json_extract(r.snapshot_json,'$.id')
            AND r.version=json_extract(r.snapshot_json,'$.version')
            AND r.session_id=json_extract(r.snapshot_json,'$.session_id')
            AND r.turn_id=json_extract(r.snapshot_json,'$.turn_id')
            AND r.generation=json_extract(r.snapshot_json,'$.generation')
            AND r.status=json_extract(r.snapshot_json,'$.status')
            AND g.config_digest=json_extract(r.snapshot_json,'$.config_digest')
            AND json_array_length(?2)=(SELECT count(*) FROM zeek_run_inputs i
                 WHERE i.run_id=?1 AND i.status='pending')
            AND json_array_length(?2)=(SELECT count(*) FROM zeek_run_inputs i
                 WHERE i.run_id=?1 AND i.status='pending' AND i.id IN (SELECT value FROM json_each(?2)))
            AND json_array_length(?3)=(SELECT count(*) FROM zeek_approvals a
                 WHERE a.run_id=?1 AND a.id IN (SELECT value FROM json_each(?3)))
            AND NOT EXISTS(SELECT 1 FROM zeek_approvals a WHERE a.run_id=?1 AND a.status='pending'
                 AND a.id NOT IN (SELECT value FROM json_each(?3)))"
    )?.exists(params![id,run["pending_input_ids"].to_string(),run["pending_approval_ids"].to_string()])?;
    if !valid
        || run["id"] != id
        || !run["pending_input_ids"].is_array()
        || !run["pending_approval_ids"].is_array()
    {
        return Err(unavailable("A consistent run snapshot is not available."));
    }
    Ok(run)
}

fn encoded(label: &str) -> String {
    label
        .as_bytes()
        .iter()
        .map(|&b| {
            if b.is_ascii_alphanumeric() || b"-._~".contains(&b) {
                char::from(b).to_string()
            } else {
                format!("%{b:02X}")
            }
        })
        .collect()
}

pub(super) fn get(conn: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "run_id")?;
    let run = visible_run(conn, id)?;
    let session = nonempty(&run, "session_id")?;
    let (head, cursor) = Subscription::new(None, Some(id.to_owned()), false)?.at_head(conn)?;
    let mut result = json!({
        "snapshot_version":head.max(1),"snapshot_cursor":cursor,
        "checkpoint_sync":run["checkpoint_sync"],"page_links":{}
    });
    for (operation, collection) in [
        ("listMessages", "messages"),
        ("listInvocations", "invocations"),
        ("listRunQuestions", "questions"),
        ("listRunInputs", "inputs"),
        ("listApprovals", "approvals"),
    ] {
        let mut list = Call::new(operation);
        list.query.insert("limit".into(), "100".into());
        list.now.clone_from(&req.now);
        list.epoch.clone_from(&req.epoch);
        let mut page = match collection {
            "messages" => {
                list.path.insert("session_id".into(), session.into());
                messages::list(conn, &list)?
            }
            "approvals" => {
                list.query.insert("run_id".into(), id.into());
                effects::approval_page(conn, &list)?
            }
            _ => {
                list.path.insert("run_id".into(), id.into());
                catalog::list(conn, &list)?
            }
        }
        .body;
        if let Some(token) = page["next_cursor"].as_str() {
            let path = match collection {
                "messages" => format!(
                    "/api/v1/sessions/{}/messages?cursor={token}",
                    encoded(session)
                ),
                "approvals" => format!("/api/v1/approvals?run_id={}&cursor={token}", encoded(id)),
                _ => format!("/api/v1/runs/{}/{collection}?cursor={token}", encoded(id)),
            };
            result["page_links"][collection] = Value::String(path);
        }
        result[collection] = page["items"].take();
    }
    result["run"] = run;
    Ok(Reply::json(200, result))
}
