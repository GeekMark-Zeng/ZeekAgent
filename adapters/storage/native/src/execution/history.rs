//! A checkpoint catalog contains only public progress, never a runtime
//! cursor. Details are reopened from the retained, same-owner digest chain.
use std::collections::BTreeSet;

use rusqlite::{Connection, params};
use serde::Deserialize;
use serde_json::{Value, json};

use super::{change_record, checkpoints, comparison, field, runs::Run};
use crate::{
    Call, Error, Reply, Result,
    conversations::{pages::Page, require_session},
};

fn excerpt(input: &Value) -> Option<String> {
    let mut title = String::new();
    for block in input["content_blocks"].as_array()? {
        if block["type"] != "text" {
            continue;
        }
        for word in block["text"].as_str()?.split_whitespace() {
            if !title.is_empty() {
                title.push(' ');
            }
            title.extend(word.chars().take(161));
            if title.chars().count() > 160 {
                let short = title.chars().take(159).collect::<String>();
                return Some(format!("{}\u{2026}", short.trim_end()));
            }
        }
    }
    (!title.is_empty()).then_some(title)
}

fn position(state: &Value) -> Option<&'static str> {
    let step = state["step"].as_str().or_else(|| state["next"].as_str())?;
    Some(match step {
        "intent" => "intent",
        "context" => "context",
        "model" | "tools" | "implementation" => "implementation",
        "coordination" | "await_answer" => "coordination",
        "review" | "verify" => "verification",
        "repair" => "repair",
        "prepare_response" => "prepare_response",
        "response" => "response",
        "conclusion" => "conclusion",
        "complete" => "complete",
        "workflow" => "workflow",
        _ => return None,
    })
}

fn verdicts(review: &Value) -> impl Iterator<Item = (&str, &str, &Value)> {
    review["reports"]
        .as_object()
        .into_iter()
        .flatten()
        .filter(|(_, v)| v["required"] != false)
        .flat_map(|(name, entry)| {
            entry["report"]["acceptance_items"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(move |item| {
                    let status = item["status"].as_str()?;
                    matches!(status, "passed" | "failed" | "blocked").then_some((
                        name.as_str(),
                        status,
                        item,
                    ))
                })
        })
}

fn files(db: &Connection, run: &Run, saved: &Value) -> Result<Vec<Value>> {
    match saved["changes_revision"].as_str() {
        Some(key) => change_record::retained(db, run, key),
        None => Ok(vec![]),
    }
}

pub(super) fn publish(db: &Connection, run: &Run, saved: &Value) -> Result<()> {
    let turn: (i64, String) = db
        .prepare_cached("SELECT ordinal,input_json FROM zeek_turns WHERE id=? AND session_id=?")?
        .query_row([&run.turn, &run.session], |r| Ok((r.get(0)?, r.get(1)?)))?;
    let input: Value = serde_json::from_str(&turn.1)?;
    let review = &saved["verification"];
    let mut counts = json!({});
    for (_, status, _) in verdicts(review) {
        counts[status] = json!(counts[status].as_u64().unwrap_or(0) + 1);
    }
    let files = files(db, run, saved)?;
    let paths = files
        .iter()
        .take(4)
        .map(|v| field(v, "path"))
        .collect::<Result<Vec<_>>>()?;
    let reference = &saved["reference"];
    let id = field(reference, "checkpoint_id")?;
    let info = json!({
        "checkpoint_ref":reference,"source_run_id":run.id,"generation":saved["generation"],
        "superstep":saved["step"],"saved_at":saved["created_at"],"turn_number":turn.0,
        "task_excerpt":excerpt(&input),"position":position(&saved["state"]),
        "changed_path_count":files.len(),"changed_paths":paths,"outcome_counts":counts,
        "evidence_round":review["round"].as_u64().filter(|v|*v>0),"recorded_node_count":0,
        "recorded_nodes":[],"protected_by":[],"recoverable":true,"reason":null
    });
    let mut info = info;
    if let Some(total) = saved["nodes"]["total"].as_u64() {
        info["recorded_node_count"] = json!(total);
        info["recorded_nodes"] = saved["nodes"]["preview"].clone();
    }
    db.prepare_cached(
        "INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
         VALUES('checkpoint',?1,?2,?3,?4,0,0,?5)",
    )?
    .execute(params![
        id,
        run.session,
        run.id,
        field(saved, "created_at")?,
        info.to_string()
    ])?;
    Ok(())
}

pub(super) fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let session = req.parameter("session_id").ok_or_else(Error::missing)?;
    require_session(db, session, false)?;
    let page = Page::start(db, req, json!([session]))?;
    // The saved reference remains usable for continuation. A replay is a
    // separate run, so never advertise it while this session is occupied.
    let blocker = super::replay::replay_blocker(db, session)?;
    let mut entries = vec![];
    let mut next = None;
    let mut q=db.prepare_cached(
        "SELECT c.position,c.id,c.body,c.relation,json_extract(r.body,'$.status'),
                json_extract(r.body,'$.checkpoint_ref.checkpoint_id'),json_extract(r.body,'$.checkpoint_sync'),
                h.held=0 AND json_extract(k.snapshot_json,'$.format')='zeekagent.legacy.checkpoint.v1'
                  AND json_type(k.snapshot_json,'$.state.next')='text'
                  AND h.run_id=k.run_id AND h.session_id=c.owner
                  AND h.source_digest=k.config_digest AND g.digest=json_extract(k.snapshot_json,'$.source_digest')
         FROM zeek_catalog_versions c JOIN zeek_catalog_versions r
           ON r.kind='run' AND r.id=c.relation AND r.owner=c.owner
           AND r.revision<=?2 AND (r.superseded IS NULL OR r.superseded>?2)
         JOIN zeek_run_checkpoints k ON k.checkpoint_id=c.id AND k.run_id=c.relation
         LEFT JOIN zeek_history_runs h ON h.run_id=k.run_id
         LEFT JOIN zeek_history_graph g ON g.kind='checkpoint' AND g.owner=k.thread_id
           AND g.resource_id=k.checkpoint_id AND g.namespace=''
         WHERE c.kind='checkpoint' AND c.owner=?1 AND c.revision<=?2 AND c.deleted=0
           AND (c.superseded IS NULL OR c.superseded>?2) AND (?3='' OR (c.position,c.id)<(?3,?4))
         ORDER BY c.position DESC,c.id DESC LIMIT ?5"
    )?;
    let mut rows = q.query(params![
        session,
        page.catalog(),
        page.position,
        page.key,
        page.limit() + 1
    ])?;
    let mut pins = db.prepare_cached(
        "SELECT owner_id FROM zeek_retention_pins WHERE target_kind='checkpoint' AND target_id=?",
    )?;
    while let Some(row) = rows.next()? {
        if entries.len() == page.limit() {
            return page.finish(db, entries, next);
        }
        let position: String = row.get(0)?;
        let id: String = row.get(1)?;
        let mut item: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let run: String = row.get(3)?;
        let state: String = row.get(4)?;
        let active: Option<String> = row.get(5)?;
        let sync: String = row.get(6)?;
        if item["source_run_id"] != run || item["checkpoint_ref"]["checkpoint_id"] != id {
            return Err(Error::unavailable());
        }
        let mut protected = pins
            .query_map([&id], |r| r.get::<_, String>(0))?
            .collect::<rusqlite::Result<BTreeSet<_>>>()?;
        if active.as_deref() == Some(&id)
            && !matches!(state.as_str(), "cancelled" | "failed" | "succeeded")
        {
            protected.insert(run);
        }
        let legacy = row.get::<_, Option<bool>>(7)?.unwrap_or(false);
        let valid = sync == "confirmed"
            && (item["checkpoint_ref"]["graph_version"] == "zeek-native-v1"
                || legacy && matches!(state.as_str(), "succeeded" | "failed" | "cancelled"));
        if !valid {
            item["recoverable"] = json!(false);
            item["reason"] = json!("The checkpoint or runtime binding requires reconciliation.");
        } else if let Some(reason) = blocker {
            item["recoverable"] = json!(false);
            item["reason"] = json!(reason);
        }
        item["protected_by"] = json!(protected);
        entries.push(item);
        next = Some((position, id));
    }
    page.finish(db, entries, None)
}

fn recorded_text(v: &Value) -> Option<&str> {
    v.as_str().filter(|s| !s.trim().is_empty())
}

pub(super) fn details(db: &Connection, req: &Call) -> Result<Reply> {
    let session = req.parameter("session_id").ok_or_else(Error::missing)?;
    let id = req.parameter("checkpoint_id").ok_or_else(Error::missing)?;
    let owner = req.query.get("run_id").ok_or_else(Error::missing)?;
    let section = req
        .query
        .get("section")
        .map(String::as_str)
        .ok_or_else(|| Error::invalid("Choose a section."))?;
    let limit = req
        .query
        .get("limit")
        .map_or(Some(100), |v| v.parse::<usize>().ok())
        .filter(|n| (1..=100).contains(n))
        .ok_or_else(|| Error::invalid("Invalid checkpoint page size."))?;
    let offset = comparison::offset(req)?;
    let run = Run::load(db, owner)?;
    if run.session != session {
        return Err(Error::missing());
    }
    let saved = checkpoints::by_id(db, &run, id)?;
    let include_reasons = req
        .query
        .get("include_reasons")
        .is_some_and(|s| s == "true");
    let mut paths = vec![];
    let mut items = vec![];
    let mut total = 0;
    match section {
        "paths" => {
            let values = files(db, &run, &saved)?;
            total = values.len();
            for file in values.iter().skip(offset).take(limit) {
                paths.push(field(file, "path")?.to_owned());
            }
        }
        "passed" | "blocked" | "failed" => {
            for (check, status, item) in verdicts(&saved["verification"]) {
                if status != section {
                    continue;
                }
                if total >= offset && items.len() < limit {
                    let mut detail = json!({
                        "check":check, "requirement":recorded_text(&item["requirement"]),
                        "evidence":recorded_text(&item["evidence"])
                    });
                    if include_reasons && status != "passed" {
                        let mut seen = BTreeSet::new();
                        let reasons: Vec<_> = item["issues"]
                            .as_array()
                            .into_iter()
                            .flatten()
                            .filter_map(|code| {
                                zeekagent_verification::Issue::deserialize(code).ok()
                            })
                            .filter(|issue| seen.insert(*issue))
                            .map(zeekagent_verification::issue_description)
                            .collect();
                        detail["reasons"] = json!(reasons);
                    }
                    items.push(detail);
                }
                total += 1;
            }
        }
        _ => return Err(Error::invalid("Unknown checkpoint section.")),
    }
    let end = offset.saturating_add(limit);
    Ok(Reply::json(
        200,
        json!({"session_id":session,"source_run_id":owner,"checkpoint_id":id,
        "section":section,"total":total,"next_offset":(end<total).then_some(end),"paths":paths,"items":items}),
    ))
}
