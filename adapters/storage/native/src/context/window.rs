//! Live estimates are separate from billable usage and captured observations.
use super::*;
use crate::{Store, configuration};
use selection::Session;
use std::collections::BTreeMap;

#[derive(Default)]
struct Overhead {
    system: u64,
    tools: u64,
    observed: bool,
    ratio: Option<f64>,
}

fn overhead(db: &Connection, s: &Session, model: &str) -> Result<Overhead> {
    // Delivery-only requests may legitimately contain no tools. Prefer the
    // most recent full envelope and never learn overhead from a child actor.
    let mut stmt = db.prepare_cached(
        "SELECT x.system_tokens,x.tool_tokens,c.snapshot_json FROM zeek_contexts c
          JOIN zeek_invocations i ON i.id=c.invocation_id AND i.parent_id IS NULL
          LEFT JOIN zeek_context_costs x ON x.context_id=c.id
          WHERE c.session_id=? AND c.context_epoch=? ORDER BY c.ordinal DESC LIMIT 64",
    )?;
    let mut rows = stmt.query(params![s.id, s.epoch])?;
    let mut fallback = None;
    while let Some(row) = rows.next()? {
        let raw: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let diagnostics = raw["diagnostics"]
            .as_array()
            .into_iter()
            .flatten()
            .collect::<Vec<_>>();
        let details = |code: &str| {
            diagnostics
                .iter()
                .find(|d| d["code"] == code)
                .map(|d| &d["details"])
        };
        let estimate = details("context_token_estimate");
        let previous = |key: &str| estimate.and_then(|d| d[key].as_u64());
        let Some(system) = row
            .get::<_, Option<u64>>(0)?
            .or_else(|| previous("system_tokens"))
        else {
            continue;
        };
        let tools = row
            .get::<_, Option<u64>>(1)?
            .or_else(|| previous("tool_tokens"))
            .unwrap_or(0)
            .saturating_add(previous("response_format_tokens").unwrap_or(0));
        let ratio = (raw["model_ref"] == model)
            .then(|| {
                details("context_estimator_calibration")
                    .and_then(|v| v["underestimate_ratio"].as_f64())
                    .or_else(|| {
                        details("context_compaction_plan")
                            .and_then(|v| v["estimate_error_ratio"].as_f64())
                    })
            })
            .flatten()
            .filter(|v| v.is_finite() && *v >= 0.0);
        let value = Overhead {
            system,
            tools,
            observed: true,
            ratio,
        };
        if tools > 0 {
            return Ok(value);
        }
        fallback.get_or_insert(value);
    }
    Ok(fallback.unwrap_or_default())
}

struct Estimate {
    reply: Value,
    history: u64,
    growth: u64,
    fixed: Overhead,
    capacity: u64,
    reuse: summaries::Plan,
}

fn unavailable(value: &mut Value, code: &str, message: &str) {
    value["status"] = json!("unavailable");
    value["diagnostics"] = json!([{"code":code,"severity":"warning","message":message}]);
}

impl Estimate {
    fn capture(db: &Connection, s: Session, enabled: bool) -> Result<Self> {
        let auto = s.policy["automatic_compression"] != false;
        let mut result = Self {
            reply: json!({"session_id":s.id,"run_id":s.active,"context_epoch":s.epoch,"context_version":s.revision,
                  "automatic_compression":auto,"status":"unavailable","diagnostics":[]}),
            history: 0,
            growth: 0,
            fixed: Overhead::default(),
            capacity: 0,
            reuse: summaries::Plan::default(),
        };
        let selected = enabled.then(|| s.primary(db).ok()).flatten();
        let Some(binding) = selected else {
            unavailable(
                &mut result.reply,
                "context_model_unavailable",
                "Select an available model to measure the context.",
            );
            return Ok(result);
        };
        let model = binding.model_ref().ok_or_else(changed)?;
        let profile = binding.model().ok_or_else(changed)?;
        result.fixed = overhead(db, &s, &model)?;
        result.capacity = profile
            .input_capacity(profile.max_output_tokens)
            .ok_or_else(changed)?;
        result.reply["model_ref"] = json!(model);
        result.reply["context_window_tokens"] = json!(profile.context_window_tokens);
        result.reply["context_window_kind"] = json!(profile.context_window_kind);
        result.reply["output_reserve_tokens"] = json!(profile.max_output_tokens);
        result.reply["input_capacity_tokens"] = json!(result.capacity);
        let items = sources::log(db, &s.id, s.epoch, None)?;
        if s.active.is_none() || s.live() {
            result.reuse = summaries::Plan::pick(db, &s.id, s.epoch, &items, auto)?;
        }
        let mut samples = BTreeMap::new();
        for item in items {
            if result.reuse.contains(&item.id) {
                continue;
            }
            result.history = result.history.saturating_add(item.tokens);
            if item.user.is_none()
                && let Some(slot) = item.group
            {
                let group = samples.entry(slot).or_insert(0u64);
                *group = group.saturating_add(item.tokens);
            }
        }
        let mut recent = samples.values().copied().rev().take(8).collect::<Vec<_>>();
        recent.sort_unstable();
        if !recent.is_empty() {
            result.growth = recent[(recent.len() * 3).div_ceil(4) - 1];
        }
        result.reply["status"] = json!("ready");
        Ok(result)
    }
    fn reply(mut self) -> Reply {
        if self.reply["status"] != "ready" {
            return Reply::json(200, self.reply);
        }
        let history = self.history.saturating_add(self.reuse.tokens());
        let total = history
            .saturating_add(self.fixed.system)
            .saturating_add(self.fixed.tools);
        let ratio = self.fixed.ratio.unwrap_or(0.03).max(0.01);
        let margin = (total as f64 * ratio).ceil() as u64;
        let threshold = self
            .capacity
            .saturating_sub(margin)
            .saturating_sub(self.growth);
        let compact = total > threshold && self.reply["automatic_compression"] == true;
        let mut diagnostics = Vec::new();
        if self.reuse.digest.is_some() {
            diagnostics.push(json!({"code":"context_summary_reused","severity":"info",
                    "message":"Verified historical summaries are included in the retained conversation."}));
        }
        diagnostics.push(json!({"code":"context_compaction_plan","severity":"info",
          "message":"The estimate includes observed growth and input uncertainty.",
          "details":{"policy":"incremental/1","input_tokens":total,"input_limit":self.capacity,
             "error_margin_tokens":margin,"estimate_error_ratio":ratio,"expected_growth_tokens":self.growth,
             "compression_threshold_tokens":threshold,"compaction_recommended":compact}}));
        let r = &mut self.reply;
        r["estimated_input_tokens"] = json!(total);
        r["conversation_tokens"] = json!(history);
        r["system_tokens"] = json!(self.fixed.system);
        r["tool_tokens"] = json!(self.fixed.tools);
        r["overhead_observed"] = json!(self.fixed.observed);
        r["compression_threshold_tokens"] = json!(threshold);
        r["expected_growth_tokens"] = json!(self.growth);
        r["error_margin_tokens"] = json!(margin);
        r["compaction_recommended"] = json!(compact);
        r["remaining_tokens"] = json!(self.capacity.saturating_sub(total).saturating_sub(margin));
        r["diagnostics"] = Value::Array(diagnostics);
        Reply::json(200, self.reply)
    }
}

pub(super) async fn read(store: &Store, id: String) -> Result<Reply> {
    let (workspace, id) = store
        .read(move |db| {
            conversations::require_session(db, &id, false)?;
            let workspace = db.query_row(
                "SELECT workspace_id FROM zeek_sessions WHERE id=?",
                [&id],
                |r| r.get::<_, Option<String>>(0),
            )?;
            Ok((workspace, id))
        })
        .await?;
    let enabled = configuration::refresh(store, workspace.as_deref())
        .await
        .is_ok();
    let (mut view, id, epoch) = store
        .read(move |db| {
            let s = Session::load(db, &id, false)?;
            let epoch = s.epoch;
            let valid = enabled && s.workspace == workspace;
            Ok((Estimate::capture(db, s, valid)?, id, epoch))
        })
        .await?;
    if view.reuse.digest.is_none() {
        return Ok(view.reply());
    }
    let path = store.directory().to_owned();
    let view = tokio::task::spawn_blocking(move || {
        if view.reuse.load(&path).is_err() {
            unavailable(
                &mut view.reply,
                "context_projection_unavailable",
                "The saved historical summary is unavailable.",
            )
        }
        view
    })
    .await
    .map_err(|_| Error::unavailable())?;
    store
        .read(move |db| {
            view.reuse.verify(db, &id, epoch)?;
            Ok(view.reply())
        })
        .await
}
