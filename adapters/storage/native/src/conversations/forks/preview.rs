use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

use super::{boundaries, stale};
use crate::conversations::{current, digest, nonempty, parameter, require_session};
use crate::{Call, Error, Result, artifacts, settings};

/// A tool result cannot stand alone after a cut. Closed groups are projected
/// atomically. All original rows stay addressable in the inherited timeline.
#[derive(Default)]
struct Projection {
    calls: BTreeMap<String, String>,
    pending: Vec<String>,
    omitted: Vec<String>,
    open: Vec<String>,
    last: Option<String>,
}

impl Projection {
    fn discard(&mut self) {
        self.calls.clear();
        self.open.extend(self.pending.iter().cloned());
        self.omitted.append(&mut self.pending);
    }

    fn offer(&mut self, item: &Value) -> Result<()> {
        let id = nonempty(item, "id")?.to_string();
        if item["role"] != "tool" {
            self.discard();
        }
        if item["status"] != "completed" {
            self.omitted.push(id);
            return Ok(());
        }
        let blocks = item["content_blocks"]
            .as_array()
            .ok_or_else(Error::unavailable)?;
        if item["role"] == "tool" {
            self.pending.push(id.clone());
            let mut found = false;
            for block in blocks.iter().filter(|v| v["type"] == "tool_result") {
                let call = nonempty(block, "tool_call_id")?;
                if self.calls.remove(call).as_deref() != Some(nonempty(block, "tool_name")?) {
                    self.discard();
                    return Ok(());
                }
                found = true;
            }
            if !found {
                self.discard();
                return Ok(());
            }
            if self.calls.is_empty() {
                self.last = Some(id);
                self.pending.clear();
            }
        } else {
            for block in blocks.iter().filter(|v| v["type"] == "tool_call") {
                let call = nonempty(block, "tool_call_id")?;
                let name = nonempty(block, "tool_name")?;
                if item["role"] != "assistant"
                    || self
                        .calls
                        .insert(call.to_owned(), name.to_owned())
                        .is_some()
                {
                    self.pending.push(id);
                    self.discard();
                    return Ok(());
                }
            }
            if self.calls.is_empty() {
                self.last = Some(id);
            } else {
                self.pending.push(id);
            }
        }
        Ok(())
    }
}

pub(in crate::conversations) fn prepare(db: &Connection, req: &Call) -> Result<Value> {
    let session = parameter(req, "session_id")?;
    require_session(db, session, false)?;
    let source = current(db, "session", session)?;
    let selected = nonempty(&req.body, "message_id")?;
    let (ordinal, epoch, version): (i64, i64, i64) = db
        .prepare_cached(
            "SELECT l.ordinal,l.context_epoch,coalesce(l.frozen_version,m.version)
          FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
          WHERE l.session_id=? AND m.id=?",
        )?
        .query_row([session, selected], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?))
        })
        .optional()?
        .ok_or_else(Error::missing)?;
    if req.body["expected_message_version"] != version {
        return Err(stale());
    }
    let options = settings::read(db)?;
    let limit = |key: &str| {
        options["forks"][key]
            .as_u64()
            .ok_or_else(Error::unavailable)
    };
    let max_messages = limit("max_preview_messages")?;
    let max_bytes = limit("max_preview_bytes")?;
    let mut size = 0u64;
    let mut prefix = Vec::new();
    let mut excluded = BTreeSet::new();
    let mut media = BTreeSet::new();
    let mut projection = Projection::default();
    let mut statement=db.prepare_cached(
        "SELECT l.ordinal,l.context_epoch,v.snapshot_json,l.context_visible,
              EXISTS(SELECT 1 FROM zeek_invocations i WHERE i.id=m.invocation_id AND i.parent_id IS NOT NULL)
         FROM zeek_session_messages l JOIN zeek_messages m ON l.message_id=m.id
         JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(l.frozen_version,m.version)
         WHERE l.session_id=? AND l.ordinal<=? ORDER BY l.ordinal"
    )?;
    let mut rows = statement.query(params![session, ordinal])?;
    while let Some(row) = rows.next()? {
        let raw: String = row.get(2)?;
        size = size.saturating_add(raw.len() as u64);
        if prefix.len() as u64 >= max_messages || size > max_bytes {
            return Err(Error::new(
                413,
                "payload_too_large",
                "The fork prefix exceeds its configured limit.",
            ));
        }
        let message: Value = serde_json::from_str(&raw)?;
        let id = nonempty(&message, "id")?;
        let source_epoch: i64 = row.get(1)?;
        if !row.get::<_, bool>(3)? || row.get::<_, bool>(4)? {
            excluded.insert(id.to_owned());
        } else if source_epoch == epoch {
            projection.offer(&message)?;
        }
        for block in message["content_blocks"]
            .as_array()
            .ok_or_else(Error::unavailable)?
        {
            if let Some(id) = block["artifact_id"].as_str()
                && media.insert(id.to_owned())
            {
                artifacts::get_for_session(db, id, session)?;
            }
        }
        prefix.push(
            json!({"message_id":id,"version":message["version"],"digest":message["content_digest"],
            "context_epoch":source_epoch,"ordinal":row.get::<_,i64>(0)?}),
        );
    }
    if prefix
        .last()
        .is_none_or(|v| v["message_id"] != selected || v["version"] != version)
    {
        return Err(stale());
    }
    projection.discard();
    excluded.extend(projection.omitted.iter().cloned());
    let snapshots = boundaries::options(db, &source, ordinal, selected, version)?;
    let exact = snapshots
        .iter()
        .filter(|v| v["at_requested_message"] == true)
        .collect::<Vec<_>>();
    let ids = snapshots
        .iter()
        .map(|v| &v["snapshot_id"])
        .collect::<Vec<_>>();
    let mut diagnostics = vec![];
    if !projection.open.is_empty() {
        diagnostics.push(json!({"code":"incomplete_tool_group","severity":"warning",
            "message":"Incomplete tool calls and results stay in the transcript but are excluded from the next request."}));
    }
    if exact.len() != 1 && !source["workspace_id"].is_null() {
        diagnostics.push(json!({"code":"fork_file_boundary_required","severity":"warning",
            "message":"No unique exact file boundary exists for this message. No earlier snapshot is substituted."}));
    }
    Ok(
        json!({"source":source,"prefix":prefix,"excluded":excluded,"artifact_ids":media,"context_epoch":epoch,
        "ttl":limit("preview_ttl_seconds")?,
        "public":{"history_prefix_hash":digest(&json!(prefix))?,"requested_message_id":selected,
           "projection_boundary":projection.last,"omitted_open_group_ids":projection.open,
           "omitted_message_ids":projection.omitted,"diagnostics":diagnostics,
           "file_snapshot_ref":if exact.len()==1{&exact[0]["snapshot_id"]}else{&Value::Null},
           "available_snapshot_ids":ids,"available_snapshots":snapshots}}),
    )
}
