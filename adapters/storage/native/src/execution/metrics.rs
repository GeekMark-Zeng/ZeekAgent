//! Read-only usage partitions and rates. Count each model attempt once,
//! and never materialize message, prompt or file bodies for the inspector.
use std::collections::BTreeMap;

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};

use super::{field, usage::COUNTS};
use crate::{Call, Error, Reply, Result, artifacts, conversations::pages::Page, visible_run};

const ESTIMATES: [&str; 5] = [
    "system_tokens",
    "conversation_tokens",
    "tool_result_tokens",
    "tool_tokens",
    "response_format_tokens",
];
const WORKING: &[&str] = &[
    "groups",
    "archived",
    "pinned",
    "protected_groups",
    "saved_tokens_estimate",
    "reclaimable_tokens_estimate",
    "reclaimable_sources",
    "reclaimable_discussion",
    "reclaimable_exploration",
    "reclaimable_validation",
    "reclaimable_browser",
    "reclaimable_phase_notes",
    "phase_archived",
    "ignored_revisions",
    "auto_archived",
    "summarized",
    "reused_groups",
    "history_build_us",
];

#[derive(Default)]
struct Totals {
    requests: u64,
    known: BTreeMap<&'static str, (u64, u64)>,
}
impl Totals {
    fn observe(&mut self, names: &[&'static str], values: &Value) -> Result<()> {
        self.requests += 1;
        for &name in names {
            if let Some(n) = values[name].as_u64() {
                let (sum, count) = self.known.entry(name).or_default();
                *sum = sum.checked_add(n).ok_or_else(Error::unavailable)?;
                *count += 1;
            }
        }
        Ok(())
    }
    fn values(&self, names: &[&'static str]) -> Value {
        let mut data = json!({});
        for &name in names {
            data[name] = json!(
                self.known
                    .get(name)
                    .filter(|v| v.1 == self.requests)
                    .map(|v| v.0)
            );
        }
        data
    }
    fn attach(&self, data: &mut Value) {
        data["requests"] = json!(self.requests);
        for (name, (sum, count)) in &self.known {
            if *count < self.requests {
                data["partial_usage"][*name] = json!({"known_sum":sum,"reported_requests":count});
            }
        }
    }
}

fn activity(details: &Value) -> &str {
    match details["activity"].as_str() {
        Some(
            v @ ("intent" | "summary" | "job" | "probe" | "report_correction" | "verification"
            | "implementation" | "repair" | "delivery" | "agent"),
        ) => v,
        _ => "unknown",
    }
}

fn usage(db: &Connection, id: &str) -> Result<Value> {
    let mut data:Value=db.prepare_cached(
        "SELECT json_object('run_id',id,'harness_mode',json_extract(snapshot_json,'$.harness_mode'),
          'harness_mode_source',json_extract(snapshot_json,'$.harness_mode_source'),
          'usage',json_extract(snapshot_json,'$.usage')) FROM zeek_runs WHERE id=?"
    )?.query_row([id],|r|r.get::<_,String>(0)).map(|raw|serde_json::from_str(&raw))??;
    let mut stmt=db.prepare_cached(
        "SELECT i.parent_id IS NOT NULL,u.usage_json,(
            SELECT json_group_array(json_object('code',json_extract(d.value,'$.code'),
               'details',json_extract(d.value,'$.details')))
            FROM json_each(c.snapshot_json,'$.diagnostics') d
            WHERE json_extract(d.value,'$.code') IN
             ('context_token_estimate','working_context','project_brief','context_compressed')),
           x.system_tokens, x.tool_tokens, x.conversation_tokens
         FROM zeek_attempts a JOIN zeek_invocations i ON i.id=a.invocation_id AND i.run_id=a.run_id
          LEFT JOIN zeek_usage_records u ON u.attempt_id=a.id AND u.run_id=a.run_id AND u.invocation_id=i.id
          LEFT JOIN zeek_contexts c ON c.attempt_id=a.id AND c.invocation_id=i.id
           AND c.session_id=(SELECT session_id FROM zeek_runs WHERE id=?1)
          LEFT JOIN zeek_context_costs x ON x.context_id=c.id
         WHERE a.run_id=?1 AND a.kind='model' ORDER BY a.ordinal"
    )?;
    let mut rows = stmt.query([id])?;
    let mut overall = Totals::default();
    let mut estimates = Totals::default();
    let mut grouped: BTreeMap<(&str, String), Totals> = BTreeMap::new();
    let mut latest = json!({});
    let mut working = json!({});
    while let Some(row) = rows.next()? {
        let is_child: bool = row.get(0)?;
        let usage: Value =
            serde_json::from_str(row.get::<_, Option<String>>(1)?.as_deref().unwrap_or("{}"))?;
        let observations: Vec<Value> = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let lookup = |code: &str| {
            observations
                .iter()
                .rev()
                .find(|entry| entry["code"] == code)
                .map(|entry| &entry["details"])
                .unwrap_or(&Value::Null)
        };
        let recorded = lookup("context_token_estimate");
        // Native captures store estimates alongside the envelope. Historical
        // diagnostics remain the source for fields not recorded separately.
        let mut native;
        let estimate = if let Some(system) = row.get::<_, Option<u64>>(3)? {
            native = recorded
                .as_object()
                .cloned()
                .map(Value::Object)
                .unwrap_or_else(|| json!({}));
            native["system_tokens"] = json!(system);
            native["tool_tokens"] = json!(row.get::<_, u64>(4)?);
            native["conversation_tokens"] = json!(row.get::<_, u64>(5)?);
            &native
        } else {
            recorded
        };
        let activity = activity(estimate);
        overall.observe(&COUNTS, &usage)?;
        estimates.observe(&ESTIMATES, estimate)?;
        for key in [
            ("actor", if is_child { "child" } else { "main" }),
            ("activity", activity),
        ] {
            grouped
                .entry((key.0, key.1.to_owned()))
                .or_default()
                .observe(&COUNTS, &usage)?;
        }
        if is_child
            || !estimate.as_object().is_some_and(|o| !o.is_empty())
            || matches!(
                activity,
                "summary" | "intent" | "report_correction" | "job" | "probe"
            )
            || matches!(activity, "delivery" | "verification") && latest != json!({})
        {
            continue;
        }
        for key in ESTIMATES {
            latest[key] = json!(estimate[key].as_u64());
        }
        if let Some(project) = lookup("project_brief")["estimated_tokens"].as_u64() {
            latest["project_tokens"] = json!(project);
        } else if let Some(object) = latest.as_object_mut() {
            object.remove("project_tokens");
        }
        working = json!({});
        let view = lookup("working_context");
        for &key in WORKING {
            if view[key].is_i64() {
                working[key] = view[key].clone();
            }
        }
        if matches!(
            view["last_action"].as_str(),
            Some("automatic" | "archive" | "summarize" | "pin" | "unpin" | "restore")
        ) {
            working["last_action"] = view["last_action"].clone();
        }
        let compact = lookup("context_compressed");
        if let (Some(before), Some(after)) = (
            compact["input_tokens_before"].as_i64(),
            compact["input_tokens_after"].as_i64(),
        ) {
            working["compaction_saved_tokens"] =
                json!(before.checked_sub(after).ok_or_else(Error::unavailable)?);
        }
    }
    overall.attach(&mut data);
    data["actor"] = json!({});
    data["activity"] = json!({});
    data["input_estimates"] = estimates.values(&ESTIMATES);
    data["latest_input"] = latest;
    data["working_context"] = working;
    for ((scope, key), values) in grouped {
        let mut part = values.values(&COUNTS);
        values.attach(&mut part);
        data[scope][key] = part;
    }
    Ok(data)
}

fn elapsed(from: &str, to: &str) -> Result<f64> {
    let parsed = |s: &str| OffsetDateTime::parse(s, &Rfc3339).map_err(|_| Error::unavailable());
    Ok((parsed(to)? - parsed(from)?).as_seconds_f64().max(0.) * 1000.)
}

/// Collect only byte sizes and timestamps already in the committed event
/// stream. No per-chunk telemetry writes and no second prompt copies.
pub(super) fn performance(db: &Connection, attempt: &Value, usage: &Value) -> Result<Value> {
    let (bytes,first,text):(u64,Option<String>,Option<String>)=db.prepare_cached(
        "SELECT coalesce(sum(length(CAST(coalesce(json_extract(payload_json,'$.text'),
          json_extract(payload_json,'$.arguments_delta')) AS BLOB))),0),
          min(committed_at),min(committed_at) FILTER(WHERE type='message.delta')
          FROM zeek_events WHERE attempt_id=? AND type IN('message.delta','reasoning.delta','tool_call.delta')"
    )?.query_row([field(attempt,"id")?],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?;
    let start = field(attempt, "created_at")?;
    let duration = elapsed(start, field(attempt, "updated_at")?)?;
    let measured = |time: Option<String>| time.as_deref().map(|s| elapsed(start, s)).transpose();
    let count = bytes.div_ceil(4);
    let observed = usage["output_tokens"].as_u64();
    let source = if observed.is_some() && usage["source"] == "provider" {
        "provider"
    } else if count > 0 || observed.is_some() {
        "local_estimate"
    } else {
        "unavailable"
    };
    Ok(
        json!({"duration_ms":duration,"first_output_ms":measured(first)?,"first_text_ms":measured(text)?,
       "observed_output_tokens":count,"output_tokens":observed.or((count>0).then_some(count)),"source":source}),
    )
}

fn terminal(status: &str) -> bool {
    matches!(status, "failed" | "cancelled" | "succeeded")
}

fn average(db: &Connection, id: &str, invocation: Option<&str>, result: &mut Value) -> Result<()> {
    let mut query = db.prepare_cached(
        "SELECT json_extract(a.snapshot_json,'$.output_performance') FROM zeek_attempts a
          JOIN zeek_invocations i ON i.id=a.invocation_id AND i.run_id=a.run_id
         WHERE a.run_id=?1 AND a.kind='model' AND
           ((?2 IS NULL AND i.parent_id IS NULL) OR i.id=?2) ORDER BY a.ordinal",
    )?;
    let mut rows = query.query(params![id, invocation])?;
    let mut count = 0u64;
    let mut missing = false;
    let mut estimated = false;
    let mut duration = 0.;
    let mut output = 0u64;
    while let Some(row) = rows.next()? {
        count += 1;
        let Some(raw) = row.get::<_, Option<String>>(0)? else {
            missing = true;
            continue;
        };
        let perf: Value = serde_json::from_str(&raw)?;
        duration += perf["duration_ms"]
            .as_f64()
            .filter(|n| *n >= 0.)
            .ok_or_else(Error::unavailable)?;
        estimated |= perf["source"] != "provider";
        if let Some(tokens) = perf["output_tokens"].as_u64() {
            output = output.checked_add(tokens).ok_or_else(Error::unavailable)?;
        } else {
            missing = true;
        }
    }
    result["estimated"] = json!(estimated);
    result["incomplete"] = json!(missing);
    result["model_calls"] = json!(count);
    result["model_duration_ms"] = json!(duration);
    if !missing && count > 0 {
        result["output_tokens"] = json!(output);
        if duration > 0. {
            result["tokens_per_second"] = json!(output as f64 * 1000. / duration);
        }
    }
    Ok(())
}

fn rate(db: &Connection, id: &str, req: &Call) -> Result<Value> {
    let status: String = db.query_row("SELECT status FROM zeek_runs WHERE id=?", [id], |r| {
        r.get(0)
    })?;
    let invocation = req.query.get("invocation_id").map(String::as_str);
    let (mut active, mut live) = (!terminal(&status), status == "running");
    if let Some(leaf) = invocation {
        let actor = super::get_invocation(db, leaf)?;
        if actor["run_id"] != id {
            return Err(Error::new(
                422,
                "invalid_request",
                "The Agent belongs to another run.",
            ));
        }
        active &= !terminal(field(&actor, "status")?);
        live &= actor["status"] == "running";
    }
    let mut result = json!({"run_id":id,"invocation_id":invocation,"mode":if active{"realtime"}else{"average"},
        "tokens_per_second":null,"estimated":active,"incomplete":false,"output_tokens":null,
        "model_duration_ms":0.0,"model_calls":0,"window_ms":3000,"refresh_ms":1000,
        "sampled_at":req.now,"model_activity":null});
    if active {
        let bytes:u64=db.prepare_cached(
            "SELECT coalesce(sum(length(CAST(coalesce(json_extract(e.payload_json,'$.text'),
             json_extract(e.payload_json,'$.arguments_delta')) AS BLOB))),0)
             FROM zeek_events e JOIN zeek_invocations i ON i.id=e.invocation_id AND i.run_id=e.run_id
             WHERE e.run_id=?1 AND unixepoch(e.committed_at,'subsec')>unixepoch(?3,'subsec')-3.0
              AND e.type IN ('message.delta','reasoning.delta','tool_call.delta')
              AND ((?2 IS NULL AND i.parent_id IS NULL) OR i.id=?2)"
        )?.query_row(params![id,invocation,req.now],|r|r.get(0))?;
        result["tokens_per_second"] = json!(bytes as f64 / 12.);
        if live {
            let latest=db.prepare_cached(
                "SELECT a.id,i.id,EXISTS(SELECT 1 FROM zeek_events e WHERE e.attempt_id=a.id AND
                       e.type IN ('message.delta','reasoning.delta','tool_call.delta'))
                 FROM zeek_attempts a JOIN zeek_invocations i ON i.id=a.invocation_id AND i.run_id=a.run_id
                 WHERE a.run_id=?1 AND a.kind='model' AND a.status='running' AND i.status='running'
                  AND ((?2 IS NULL AND i.parent_id IS NULL) OR i.id=?2) ORDER BY a.ordinal DESC LIMIT 1"
            )?.query_row(params![id,invocation],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,bool>(2)?)))
                .optional()?;
            if let Some((attempt, actor, received)) = latest {
                result["model_activity"] = json!({"state":if received{"receiving"}else{"waiting"},
                  "invocation_id":actor,"attempt_id":attempt,"retry_attempt":0,"max_retries":0,"reason":null});
            }
        }
    } else {
        average(db, id, invocation, &mut result)?;
    }
    Ok(result)
}

pub(super) fn get(db: &Connection, req: &Call) -> Result<Reply> {
    let id = req.parameter("run_id").ok_or_else(Error::missing)?;
    visible_run(db, id)?;
    let data = match req.operation.as_str() {
        "getRunMetrics" => usage(db, id)?,
        "getRunOutputRate" => rate(db, id, req)?,
        "listRunArtifacts" => return outputs(db, id, req),
        _ => return Err(Error::missing()),
    };
    Ok(Reply::json(200, data))
}

fn outputs(db: &Connection, run: &str, req: &Call) -> Result<Reply> {
    let page = Page::start(db, req, json!([run]))?;
    let mut q=db.prepare_cached(
        "WITH owner AS (SELECT r.id,r.turn_id,r.session_id,t.input_json FROM zeek_runs r
              JOIN zeek_turns t ON r.session_id=t.session_id AND r.turn_id=t.id WHERE r.id=?1),
           refs(id) AS (
              SELECT a.value FROM owner t,json_each(t.input_json,'$.attachments') a
              UNION SELECT json_extract(b.value,'$.artifact_id')
                FROM owner t JOIN zeek_messages m ON m.owner_session_id=t.session_id AND m.turn_id=t.turn_id
                JOIN zeek_message_versions v ON v.search_id=(SELECT max(p.search_id) FROM zeek_message_versions p
                  WHERE p.message_id=m.id AND p.search_id<=?2),json_each(v.snapshot_json,'$.content_blocks') b
                WHERE json_type(b.value,'$.artifact_id')='text'
           ), candidates(id) AS (
             SELECT id FROM refs
             UNION SELECT a.id FROM zeek_artifacts a
              WHERE json_extract(a.snapshot_json,'$.origin.run_id')=?1 AND (
               json_extract(a.snapshot_json,'$.origin.kind')='context'
               OR (json_extract(a.snapshot_json,'$.origin.kind') IN ('process','tool')
                   AND json_extract(a.snapshot_json,'$.origin.complete')=1)
               OR (json_extract(a.snapshot_json,'$.origin.kind')='tool'
                   AND json_extract(a.snapshot_json,'$.origin.file_stage') IN ('before','after')
                   AND EXISTS(SELECT 1 FROM zeek_operations o
                       WHERE o.id=json_extract(a.snapshot_json,'$.origin.operation_id') AND o.run_id=?1))
               OR (json_extract(a.snapshot_json,'$.origin.kind')='snapshot'
                   AND EXISTS(SELECT 1 FROM zeek_operations o JOIN zeek_snapshots s
                       ON s.id=json_extract(a.snapshot_json,'$.origin.snapshot_id')
                       WHERE o.run_id=?1 AND (s.id=json_extract(o.snapshot_json,'$.normalized_action.before_snapshot_id')
                           OR s.id=json_extract(o.snapshot_json,'$.normalized_action.after_snapshot_id')
                           OR o.id=json_extract(a.snapshot_json,'$.origin.operation_id'))
                        AND (json_extract(a.snapshot_json,'$.digest')=json_extract(s.snapshot_json,'$.manifest.digest')
                           OR json_extract(a.snapshot_json,'$.filename')=json_extract(o.snapshot_json,'$.target.path'))))
            ))
            SELECT a.id FROM candidates c JOIN zeek_artifacts a ON a.id=c.id JOIN owner t
              WHERE a.rowid<=?3 AND a.id>?4 AND (json_extract(a.snapshot_json,'$.origin.session_id') IS NULL
                  OR json_extract(a.snapshot_json,'$.origin.session_id')=t.session_id)
              ORDER BY a.id LIMIT ?5"
    )?;
    let mut rows = q.query(params![
        run,
        page.version(),
        page.artifacts(),
        page.key,
        page.limit() + 1
    ])?;
    let mut items = vec![];
    let mut last = None;
    while let Some(row) = rows.next()? {
        if items.len() == page.limit() {
            return page.finish(db, items, last);
        }
        let id: String = row.get(0)?;
        items.push(artifacts::get(db, &id)?);
        last = Some((String::new(), id));
    }
    page.finish(db, items, None)
}
