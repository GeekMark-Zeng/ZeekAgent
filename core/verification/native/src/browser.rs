//! Browser references are zero-based indices into calls. The implicit first
//! navigation is outside this namespace. All transitions stay in one run.
use crate::{Criterion, ExecutionOutput, Kind, ProcessReceipt, Viewport, digest, hex_id};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

fn assertion(tool: &str) -> bool {
    matches!(
        tool,
        "browser_verify_element_visible"
            | "browser_verify_element_hidden"
            | "browser_verify_list_visible"
            | "browser_verify_text_visible"
            | "browser_verify_value"
            | "browser_verify_form_values"
            | "browser_verify_saved_json"
            | "browser_verify_expression"
    )
}
fn visible(tool: &str) -> bool {
    assertion(tool)
        && !matches!(
            tool,
            "browser_verify_expression" | "browser_verify_saved_json"
        )
}
fn commit(tool: &str) -> bool {
    matches!(
        tool,
        "browser_click"
            | "browser_tap"
            | "browser_press_key"
            | "browser_press_keys"
            | "browser_mouse_click_xy"
    )
}
fn input(tool: &str) -> bool {
    matches!(
        tool,
        "browser_fill_form" | "browser_type" | "browser_select_option"
    )
}
fn action(tool: &str) -> bool {
    commit(tool) || input(tool) || tool == "browser_upload"
}
fn passive(tool: &str) -> bool {
    assertion(tool)
        || matches!(
            tool,
            "browser_wait_for"
                | "browser_check_viewport"
                | "browser_snapshot"
                | "browser_take_screenshot"
                | "browser_console_messages"
                | "browser_network_requests"
        )
}
fn tool(call: &Value) -> &str {
    call["tool"].as_str().unwrap_or_default()
}

fn read_json(result: &Value) -> Option<Value> {
    zeekagent_domain::strict_json(result["text"].as_str()?).ok()
}

fn geometry(observed: &Value, expected: &Value) -> Option<(u64, u64)> {
    let width = observed["viewport_width"].as_u64()?;
    let height = observed["viewport_height"].as_u64()?;
    let client = observed["document_client_width"].as_u64()?;
    let scroll = observed["document_scroll_width"].as_u64()?;
    let overflow = observed["horizontal_overflow"].as_bool()?;
    ((1..=8192).contains(&width)
        && (1..=8192).contains(&height)
        && expected["width"].as_u64() == Some(width)
        && expected["height"].as_u64() == Some(height)
        && client > 0
        && overflow == (scroll > client)
        && !(expected["no_horizontal_overflow"] == true && overflow))
        .then_some((width, height))
}

fn trusted_tap(receipt: &Value, args: &Value, index: usize, view: Option<(u64, u64)>) -> bool {
    let (Some(width), Some(height)) = (
        receipt["viewport_width"].as_u64(),
        receipt["viewport_height"].as_u64(),
    ) else {
        return false;
    };
    receipt["browser_step"].as_u64() == Some(index as u64)
        && receipt["target"] == args["target"]
        && args["target"]
            .as_str()
            .is_some_and(|s| !s.trim().is_empty())
        && receipt["is_trusted"] == true
        && receipt["contacts"].as_u64() == Some(1)
        && receipt["pointer_type"] == "touch"
        && receipt["events"] == json!(["pointerdown", "touchstart", "pointerup", "touchend"])
        && (1..=8192).contains(&width)
        && (1..=8192).contains(&height)
        && view.is_none_or(|size| size == (width, height))
}

fn artifacts_issued(step: &Value, artifacts: &BTreeMap<String, String>) -> bool {
    step.get("artifacts").is_none_or(|v| {
        v.as_array().is_some_and(|rows| {
            rows.iter().all(|row| {
                let Some(id) = row["artifact_id"].as_str() else {
                    return false;
                };
                let Some(expected) = artifacts.get(id) else {
                    return false;
                };
                let Some(declared) = row["digest"].as_str() else {
                    return false;
                };
                let digest = expected.strip_prefix("sha256:").unwrap_or(expected);
                hex_id(digest, "") && declared.strip_prefix("sha256:").unwrap_or(declared) == digest
            })
        })
    })
}

pub struct BrowserProof<'a> {
    calls: &'a [Value],
    labelled: BTreeMap<usize, &'a str>,
    asserted: BTreeSet<usize>,
    taps: BTreeSet<usize>,
    widths: Vec<Option<u64>>,
    screenshots: BTreeSet<usize>,
}

fn engine_matches(scenario: &Value, calls: &[Value], report: &Value) -> bool {
    let requested = scenario
        .get("engine")
        .map_or(Some("chromium"), Value::as_str);
    if requested.is_none() || requested != report["engine"].as_str() {
        return false;
    }
    let security = &report["security"];
    match requested {
        Some("chromium") => {
            report["runtime"] == "electron"
                && report["security_profile"] == "electron_sandboxed_snapshot_v1"
                && security["renderer_sandbox"] == true
        }
        Some("webkit") => {
            report["runtime"] == "playwright"
                && report["security_profile"] == "webkit_process_container_snapshot_v1"
                && security["process_container"] == true
                && security["network_denied"] == true
                && report["version"].as_str().is_some_and(|v| !v.is_empty())
                && report["host"]["sdk"]
                    .as_str()
                    .is_some_and(|v| !v.is_empty())
                && report["host"]["runtime_digest"]
                    .as_str()
                    .is_some_and(|v| hex_id(v, ""))
                && scenario
                    .get("entry_mode")
                    .is_none_or(|mode| mode == "preview")
                && scenario.get("service").is_none_or(Value::is_null)
                && calls.iter().all(|call| {
                    !matches!(
                        tool(call),
                        "browser_tap"
                            | "browser_download"
                            | "browser_upload"
                            | "browser_corrupt_saved_json"
                            | "browser_verify_saved_json"
                    )
                })
        }
        _ => false,
    }
}

impl<'a> BrowserProof<'a> {
    pub fn observe(receipt: &'a ProcessReceipt) -> Option<Self> {
        let ExecutionOutput::Browser {
            report,
            report_digest,
            artifact_digests,
        } = &receipt.output
        else {
            return None;
        };
        let scenario = &receipt.arguments;
        let calls = scenario["calls"].as_array()?;
        let steps = report["steps"].as_array()?;
        let security = &report["security"];
        if !receipt.successful()
            || digest(report) != *report_digest
            || calls.len() > 128
            || report["backend"] != "playwright_sdk"
            || !engine_matches(scenario, calls, report)
            || report["error"] != ""
            || security["node_integration_disabled"] != true
            || security["isolated_session"] != true
            || security["manual_intervention"] != false
            || steps.len() != calls.len() + 1
            || report["completed_calls"].as_u64() != Some(steps.len() as u64)
            || steps[0]["tool"] != "browser_navigate"
            || steps.iter().any(|step| {
                step["status"] != "success" || !artifacts_issued(step, artifact_digests)
            })
            || steps[0].get("touch").is_some()
        {
            return None;
        }
        let mut proof = Self {
            calls,
            labelled: BTreeMap::new(),
            asserted: BTreeSet::new(),
            taps: BTreeSet::new(),
            widths: Vec::with_capacity(calls.len()),
            screenshots: BTreeSet::new(),
        };
        let mut view = None;
        let mut downloads = BTreeMap::new();
        let mut faults = BTreeMap::new();
        for (idx, call) in calls.iter().enumerate() {
            let step = &steps[idx + 1];
            let action = tool(call);
            let args = &call["arguments"];
            let requirement = |v: &'a Value| v.get("requirement").map_or(Some(""), Value::as_str);
            let label = requirement(call)?;
            if action.is_empty()
                || requirement(step)? != label
                || step["tool"] != action
                || (action != "browser_tap" && step.get("touch").is_some())
            {
                return None;
            }
            match action {
                "browser_resize" | "browser_check_viewport" => {
                    let actual = geometry(&read_json(step)?, args)?;
                    if action == "browser_resize" {
                        view = Some(actual);
                    } else if view.is_some_and(|v| v != actual) {
                        return None;
                    }
                }
                "browser_select_option" => {
                    let observed = read_json(step)?;
                    let actual = observed["selected_values"].as_array()?;
                    let expected = args
                        .get("values")
                        .or_else(|| args.get("labels"))?
                        .as_array()?;
                    if actual.len() != expected.len()
                        || actual.iter().any(|v| !v.is_string())
                        || (args.get("values").is_some()
                            && !expected.iter().all(|v| actual.contains(v)))
                    {
                        return None;
                    }
                }
                "browser_tap" => {
                    if !trusted_tap(&step["touch"], args, idx, view) {
                        return None;
                    }
                    proof.taps.insert(idx);
                }
                "browser_take_screenshot" => {
                    if !step["artifacts"].as_array()?.iter().any(|a| {
                        matches!(a["media_type"].as_str(), Some("image/png" | "image/jpeg"))
                    }) {
                        return None;
                    }
                    proof.screenshots.insert(idx);
                }
                "browser_verify_expression" => {
                    let observed = read_json(step)?;
                    if observed != args.get("expected").cloned().unwrap_or(json!(true)) {
                        return None;
                    }
                }
                "browser_download" => {
                    let received = read_json(step)?;
                    let hash = received["sha256"].as_str()?;
                    if received["download_step"].as_u64() != Some(idx as u64)
                        || !hex_id(hash, "")
                        || !step["artifacts"].as_array()?.iter().any(|r| {
                            r["digest"]
                                .as_str()
                                .is_some_and(|v| v.strip_prefix("sha256:").unwrap_or(v) == hash)
                        })
                    {
                        return None;
                    }
                    downloads.insert(idx, hash.to_owned());
                }
                "browser_upload" => {
                    let received = read_json(step)?;
                    let download = args["download_step"].as_u64()? as usize;
                    let expected = downloads.get(&download)?;
                    if received["source_download_step"] != args["download_step"] {
                        return None;
                    }
                    if let Some(fixture) = args.get("fixture") {
                        if received["source_sha256"] != *expected
                            || received["fixture_kind"] != fixture["kind"]
                            || received["sha256"] == *expected
                        {
                            return None;
                        }
                    } else if received["sha256"] != *expected
                        || received.get("fixture_kind").is_some()
                    {
                        return None;
                    }
                }
                "browser_corrupt_saved_json" | "browser_verify_saved_json" => {
                    let key = args["key"].as_str()?;
                    let outcome = read_json(step)?;
                    let hash = outcome["original_sha256"].as_str()?;
                    if outcome["key"] != key || !hex_id(hash, "") {
                        return None;
                    }
                    if action == "browser_corrupt_saved_json" {
                        if outcome["state"] != "corrupt"
                            || !downloads.contains_key(&(args["download_step"].as_u64()? as usize))
                            || faults.insert(key, hash.to_owned()).is_some()
                        {
                            return None;
                        }
                    } else if outcome["state"] != args["state"] || faults.get(key)? != hash {
                        return None;
                    }
                }
                _ => {}
            }
            if assertion(action) {
                proof.asserted.insert(idx);
                if !label.trim().is_empty() {
                    proof.labelled.insert(idx, label);
                }
            }
            proof.widths.push(view.map(|(width, _)| width));
        }
        (report["assertions"].as_u64() == Some(proof.asserted.len() as u64)).then_some(proof)
    }

    pub(crate) fn steps(&self) -> impl Iterator<Item = usize> + '_ {
        self.asserted.iter().copied()
    }

    pub fn assertion(&self, index: usize) -> bool {
        self.asserted.contains(&index)
    }

    pub(crate) fn matching_steps<'b>(
        &'b self,
        source: &'b str,
    ) -> impl Iterator<Item = usize> + 'b {
        self.labelled
            .iter()
            .filter_map(move |(&idx, &text)| (source == text).then_some(idx))
    }

    fn start(&self, index: usize) -> usize {
        self.calls[..index]
            .iter()
            .rposition(|c| tool(c) == "browser_resize")
            .map_or(0, |i| i + 1)
    }

    pub fn transition(&self, index: usize) -> bool {
        self.assertion(index)
            && self.calls[self.start(index)..index]
                .iter()
                .any(|c| action(tool(c)))
    }

    fn touched(&self, index: usize) -> bool {
        visible(tool(&self.calls[index]))
            && self.calls[..index]
                .iter()
                .rposition(|c| !passive(tool(c)) || tool(c) == "browser_verify_expression")
                .is_some_and(|i| self.taps.contains(&i))
    }

    // Only an observation after a genuine key dispatch can demonstrate the
    // keyboard path. A click, page script, reload or resize severs that link.
    fn keyed(&self, index: usize, viewport: Viewport) -> bool {
        let check = &self.calls[index];
        let Some(step) = self.calls[..index]
            .iter()
            .rposition(|call| !passive(tool(call)) || tool(call) == "browser_verify_expression")
        else {
            return false;
        };
        let key = &self.calls[step];
        let valid = |v: &Value| v.as_str().is_some_and(|s| !s.trim().is_empty());
        let pressed = self.in_view(step, viewport)
            && match tool(key) {
                "browser_press_key" => valid(&key["arguments"]["key"]),
                "browser_press_keys" => key["arguments"]["keys"]
                    .as_array()
                    .is_some_and(|values| !values.is_empty() && values.iter().all(valid)),
                _ => false,
            };
        pressed
            && (visible(tool(check))
                || tool(check) == "browser_verify_expression"
                    && check["arguments"].get("expected").is_some()
                    && check["arguments"]["function"]
                        .as_str()
                        .is_some_and(crate::javascript::observes_document))
    }

    fn in_view(&self, index: usize, viewport: Viewport) -> bool {
        match viewport {
            Viewport::Any => true,
            Viewport::Desktop => self.widths[index].is_some_and(|w| w >= 768),
            Viewport::Narrow => self.widths[index].is_some_and(|w| (1..=480).contains(&w)),
        }
    }

    pub fn reload_pairs(&self, cited: &BTreeSet<usize>) -> Vec<(usize, usize)> {
        let mut result = Vec::new();
        let mut before = BTreeMap::new();
        let mut after = BTreeMap::new();
        let mut active = false;
        for (index, call) in self.calls.iter().enumerate() {
            let kind = tool(call);
            if kind == "browser_reload" {
                after = std::mem::take(&mut before);
                active = false;
            } else if !passive(kind) {
                active = action(kind);
                before.clear();
                after.clear();
            } else if cited.contains(&index) && self.assertion(index) {
                let args = &call["arguments"];
                if kind == "browser_verify_expression" && args.get("expected").is_none() {
                    continue;
                }
                let key = digest(&json!([kind, args]));
                if active {
                    before.insert(key, index);
                } else if let Some(saved) = after.remove(&key) {
                    result.push((saved, index));
                }
            }
        }
        result
    }

    pub fn meets(
        &self,
        criterion: &Criterion,
        cited: &BTreeSet<usize>,
        touch: bool,
        post_write: bool,
    ) -> bool {
        if cited.is_empty() || !cited.is_subset(&self.asserted) {
            return false;
        }
        let eligible = |idx| self.in_view(idx, criterion.viewport);
        if criterion.kind == Kind::BackupRestore {
            return self.recovery_at(cited, criterion.viewport);
        }
        let pairs = self.reload_pairs(cited);
        let persistent = criterion.persistent
            && matches!(
                criterion.kind,
                Kind::Behavior | Kind::Touch | Kind::Transaction | Kind::Rendered | Kind::Keyboard
            );
        if persistent {
            return pairs.iter().any(|&(first, last)| {
                eligible(first)
                    && eligible(last)
                    && (!touch || self.touched(first))
                    && (criterion.kind != Kind::Keyboard || self.keyed(first, criterion.viewport))
                    && (criterion.kind != Kind::Transaction
                        || self.calls[self.start(first)..first]
                            .iter()
                            .any(|c| commit(tool(c))))
                    && (!post_write
                        || pairs.iter().any(|&(new, after)| {
                            new > last
                                && eligible(new)
                                && self.start(new) == self.start(first)
                                && self.start(after) == self.start(first)
                                && self.calls[new]["arguments"] != self.calls[first]["arguments"]
                        }))
            });
        }
        for &idx in cited {
            if !eligible(idx) || (touch && !self.touched(idx)) {
                continue;
            }
            let from = self.start(idx);
            let segment = &self.calls[from..idx];
            let script =
                |call: &Value| matches!(tool(call), "browser_evaluate" | "browser_add_init_script");
            match criterion.kind {
                Kind::Keyboard => {
                    if self.keyed(idx, criterion.viewport) {
                        return true;
                    }
                }
                Kind::Navigation => {
                    let last = segment
                        .iter()
                        .rposition(|s| matches!(tool(s), "browser_reload" | "browser_navigate"));
                    if last.is_none()
                        && from > 0
                        && self.calls[..from - 1].iter().any(|c| action(tool(c)))
                    {
                        continue;
                    }
                    let route = &segment[last.map_or(0, |i| i + 1)..];
                    if !route.iter().any(script) && route.iter().any(|c| commit(tool(c))) {
                        return true;
                    }
                }
                Kind::Editing => {
                    if tool(&self.calls[idx]) != "browser_verify_form_values"
                        || segment.iter().any(script)
                    {
                        continue;
                    }
                    let Some(start) = segment
                        .iter()
                        .rposition(|c| tool(c) == "browser_begin_form_edit")
                    else {
                        continue;
                    };
                    let Some(change) =
                        (from + start + 1..idx).find(|i| input(tool(&self.calls[*i])))
                    else {
                        continue;
                    };
                    let Some(save) = (change + 1..idx).find(|i| commit(tool(&self.calls[*i])))
                    else {
                        continue;
                    };
                    if !criterion.persistent
                        || (save + 1..idx).any(|i| {
                            matches!(tool(&self.calls[i]), "browser_reload" | "browser_navigate")
                                && cited.iter().any(|&j| j > save && j < i)
                        })
                    {
                        return true;
                    }
                }
                Kind::Transaction => {
                    if !segment.iter().any(script) && segment.iter().any(|c| commit(tool(c))) {
                        return true;
                    }
                }
                Kind::Appearance => {
                    if self
                        .screenshots
                        .iter()
                        .any(|&shot| self.start(shot) == from)
                    {
                        return true;
                    }
                }
                _ => return true,
            }
        }
        false
    }

    pub fn recovery(&self, cited: &BTreeSet<usize>) -> bool {
        self.recovery_at(cited, Viewport::Any)
    }

    fn recovery_at(&self, cited: &BTreeSet<usize>, viewport: Viewport) -> bool {
        if !cited.is_subset(&self.asserted) {
            return false;
        }
        for (i, fault) in self.calls.iter().enumerate() {
            if tool(fault) != "browser_corrupt_saved_json" {
                continue;
            }
            let key = &fault["arguments"]["key"];
            let download = &fault["arguments"]["download_step"];
            if viewport != Viewport::Any
                && (!self.in_view(i, viewport)
                    || download
                        .as_u64()
                        .is_none_or(|d| d < self.start(i) as u64 || d >= i as u64))
            {
                continue;
            }
            enum Phase {
                Enter,
                Protect,
                Upload,
                Recheck,
                Restore,
                Reopen,
                Durable,
            }
            use Phase::*;
            let mut phase = Enter;
            for (idx, call) in self.calls.iter().enumerate().skip(i + 1) {
                let args = &call["arguments"];
                match tool(call) {
                    "browser_resize" if viewport != Viewport::Any => break,
                    "browser_evaluate"
                    | "browser_add_init_script"
                    | "browser_corrupt_saved_json" => break,
                    "browser_reload" | "browser_navigate" => {
                        phase = match phase {
                            Enter => Protect,
                            Reopen => Durable,
                            Restore | Recheck => break,
                            _ => phase,
                        };
                    }
                    "browser_upload" => {
                        if !matches!(phase, Upload) || args["download_step"] != *download {
                            break;
                        }
                        phase = match args.get("fixture") {
                            None => Restore,
                            Some(f)
                                if matches!(
                                    f["kind"].as_str(),
                                    Some("invalid_json" | "replace")
                                ) =>
                            {
                                Recheck
                            }
                            _ => break,
                        };
                    }
                    "browser_verify_saved_json" if cited.contains(&idx) && args["key"] == *key => {
                        phase = match (phase, args["state"].as_str()) {
                            (Protect | Recheck, Some("protected")) => Upload,
                            (Restore, Some("restored")) => Reopen,
                            (Durable, Some("restored")) => return true,
                            (previous, _) => previous,
                        };
                    }
                    _ => {}
                }
            }
        }
        false
    }
}
