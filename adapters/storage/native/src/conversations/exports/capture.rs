//! Capture the bounded public record at one read snapshot. Never include
//! private provider continuations, unrelated attempts or raw stream fragments.
use std::collections::BTreeSet;

use super::{limit, too_large};
use crate::{
    Call, Error, Result, artifacts,
    conversations::{current, nonempty, parameter},
};
use rusqlite::{Connection, Params, params};
use serde_json::{Value, json};

struct Reader {
    remaining: u64,
}

impl Reader {
    fn rows(&mut self, db: &Connection, sql: &str, bindings: impl Params) -> Result<Vec<Value>> {
        let mut statement = db.prepare_cached(sql)?;
        let mut rows = statement.query(bindings)?;
        let mut values = vec![];
        while let Some(item) = rows.next()? {
            let raw = item
                .get_ref(0)?
                .as_str()
                .map_err(|_| Error::unavailable())?;
            self.remaining = self
                .remaining
                .checked_sub(raw.len() as u64)
                .ok_or_else(too_large)?;
            values.push(serde_json::from_str(raw)?);
        }
        Ok(values)
    }
}

pub(super) fn collect(db: &Connection, req: &Call, options: &Value) -> Result<Value> {
    let session = parameter(req, "session_id")?;
    let model = current(db, "session", session)?;
    let exports = crate::settings::read(db)?["exports"].clone();
    let max = limit(&exports, "max_bytes")?;
    let mut reader = Reader { remaining: max };
    let detailed = options["include_subagent_details"] == true;
    let images = options["include_images"] == true;
    let documents = options["include_artifacts"] == true;
    let format = nonempty(options, "format")?;
    if !matches!(format, "markdown" | "json" | "html") {
        return Err(Error::invalid("Invalid export format."));
    }

    // The selected version can belong to an ancestor. Check only the actor
    // bound to that version, without loading later parent output or files.
    // Filter before collecting attachment references for previews and ZIPs.
    let messages = reader.rows(
        db,
        "SELECT v.snapshot_json FROM zeek_session_messages l
           JOIN zeek_messages m ON m.id=l.message_id
           JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(l.frozen_version,m.version)
           WHERE l.session_id=?1 AND (
             ?2 OR json_extract(v.snapshot_json,'$.invocation_id') IS NULL OR EXISTS (
               SELECT 1 FROM zeek_invocations i JOIN zeek_runs r ON r.id=i.run_id
                WHERE i.id=json_extract(v.snapshot_json,'$.invocation_id')
                  AND r.session_id=m.owner_session_id AND r.session_id=json_extract(v.snapshot_json,'$.session_id')
                  AND (json_extract(v.snapshot_json,'$.turn_id') IS NULL
                       OR r.turn_id=json_extract(v.snapshot_json,'$.turn_id'))
                  AND i.parent_id IS NULL AND json_extract(i.snapshot_json,'$.parent_id') IS NULL
                  AND coalesce(json_extract(i.snapshot_json,'$.is_nested'),0)=0
                  AND json_extract(i.snapshot_json,'$.kind') IN ('main_agent','workflow','command_check')
             )
           ) ORDER BY l.ordinal",
        params![session, detailed],
    )?;
    let mut refs = BTreeSet::new();
    for message in &messages {
        for block in message["content_blocks"]
            .as_array()
            .ok_or_else(Error::unavailable)?
        {
            if let Some(id) = block["artifact_id"].as_str() {
                refs.insert(id.to_string());
            }
        }
    }

    let mut summaries = vec![];
    let actors = reader.rows(
        db,
        "SELECT i.snapshot_json FROM zeek_invocations i JOIN zeek_runs r ON r.id=i.run_id
         WHERE r.session_id=? ORDER BY i.created_at,i.ordinal",
        [session],
    )?;
    for invocation in &actors {
        let nested = invocation["is_nested"] == true
            || invocation["kind"] == "subagent"
            || !invocation["parent_id"].is_null();
        if (detailed || !nested)
            && let Some(ids) = invocation["artifact_ids"].as_array()
        {
            refs.extend(ids.iter().filter_map(Value::as_str).map(str::to_owned));
        }
        if nested {
            let id = nonempty(invocation, "id")?.to_string();
            summaries.push(
                json!({"invocation_id":id,"agent_ref":invocation["agent_ref"],
                "status":invocation["status"],"summary":invocation["summary"]}),
            );
        }
    }
    let mut document = json!({"schema_version":"1.0","captured_at":req.now,"session":model,
        "messages":messages,"subagent_summaries":summaries});
    if detailed {
        document["invocations"] = Value::Array(actors);
        document["attempts"] = Value::Array(reader.rows(
            db,
            "SELECT a.snapshot_json FROM zeek_attempts a JOIN zeek_runs r ON r.id=a.run_id
                WHERE r.session_id=? ORDER BY a.created_at,a.ordinal",
            [session],
        )?);
        document["operations"] = Value::Array(reader.rows(
            db,
            "SELECT o.snapshot_json FROM zeek_operations o JOIN zeek_runs r ON r.id=o.run_id
                WHERE r.session_id=? ORDER BY o.id",
            [session],
        )?);
    }
    for row in db.prepare_cached(
        "SELECT a.value FROM zeek_turns t,json_each(t.input_json,'$.attachments') a WHERE t.session_id=?1
        UNION SELECT a.id FROM zeek_artifacts a
         WHERE json_extract(a.snapshot_json,'$.origin.session_id')=?1
           AND json_extract(a.snapshot_json,'$.origin.kind')='process'
           AND json_extract(a.snapshot_json,'$.origin.complete')=1
        UNION SELECT a.id FROM zeek_runs r JOIN zeek_history_runs h ON h.run_id=r.id AND h.session_id=r.session_id
         JOIN zeek_processes p ON p.run_id=r.id
         JOIN zeek_artifacts a ON a.id IN (json_extract(p.snapshot_json,'$.stdout_artifact_id'),
                                            json_extract(p.snapshot_json,'$.stderr_artifact_id'))
         WHERE r.session_id=?1 AND p.status IN ('exited','failed')
           AND json_extract(a.snapshot_json,'$.origin.run_id')=r.id
           AND json_extract(a.snapshot_json,'$.origin.process_id')=p.id
           AND json_extract(a.snapshot_json,'$.origin.kind')='process'
           AND json_extract(a.snapshot_json,'$.origin.complete')=1"
    )?.query_map([session],|r|r.get::<_,String>(0))?{
        refs.insert(row?);
    }
    let mut selected = vec![];
    let mut excluded = vec![];
    let mut total = 0u64;
    for id in refs {
        if !(images || documents) {
            excluded.push(id);
            continue;
        }
        let item = artifacts::get_for_session(db, &id, session)?;
        let wanted = if nonempty(&item, "media_type")?.starts_with("image/") {
            images
        } else {
            documents
        };
        if !wanted {
            excluded.push(id);
            continue;
        }
        let size = item["byte_length"]
            .as_u64()
            .ok_or_else(Error::unavailable)?;
        total = total
            .checked_add(size)
            .filter(|n| *n <= max)
            .ok_or_else(too_large)?;
        selected.push(item);
    }
    Ok(
        json!({"session_id":session,"workspace_id":model["workspace_id"],
       "document":document,"options":{"format":format,"include_images":images,"include_artifacts":documents,
         "include_subagent_details":detailed},"artifacts":selected,
       "excluded_artifact_ids":excluded,"limits":exports}),
    )
}
