use serde_json::{Value, json};

use crate::artifacts::Artifacts;
use crate::execution::{Job, Verification};
use crate::receipts::Frame;
use crate::{Capability, Error, Result};

pub(crate) struct Flow {
    capability: Capability,
    webkit: bool,
    limit: usize,
    used: usize,
    steps: Vec<Value>,
    artifacts: Artifacts,
    ready: bool,
    pending: bool,
    manual: bool,
    error: String,
}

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

impl Flow {
    pub fn new(capability: Capability, limit: usize, webkit: bool) -> Self {
        Self {
            capability,
            webkit,
            limit,
            used: 0,
            steps: Vec::new(),
            artifacts: Artifacts::default(),
            ready: false,
            pending: false,
            manual: false,
            error: String::new(),
        }
    }

    pub async fn apply(&mut self, job: &Job, frame: &Frame) -> Result<(Value, Value, bool)> {
        let mut ack = json!({"continue":true});
        let mut checkpoint = json!({
            "browser_checkpoint":frame.sequence,"kind":frame.kind,
            "frame_digest":hex::encode(frame.digest),
        });
        let payload = &frame.payload;
        let index = self.steps.len();
        if let Some(actual) = payload.get("index") {
            checkpoint["index"] = actual.clone();
        }
        let same = payload["index"].as_u64() == Some(index as u64);
        let mut terminal = false;
        match frame.kind.as_str() {
            "ready" if !self.ready && frame.sequence == 1 => {
                if payload["security"]["node_integration_disabled"] != true
                    || payload["security"]["isolated_session"] != true
                    || if self.webkit {
                        payload["engine"] != "webkit"
                            || payload["version"] != crate::assets::webkit_version()
                    } else {
                        payload["security"]["renderer_sandbox"] != true
                            || payload
                                .get("engine")
                                .is_some_and(|engine| engine != "chromium")
                    }
                {
                    return Err(Error::Denied);
                }
                #[cfg(windows)]
                if let Some(app) = job.service() {
                    app.open(job).await?;
                }
                self.ready = true;
            }
            "fatal" if !self.ready && frame.sequence == 1 && payload["phase"] == "preparation" => {
                self.error = payload["error"]
                    .as_str()
                    .filter(|v| !v.is_empty())
                    .unwrap_or("Browser preparation failed.")
                    .chars()
                    .take(2000)
                    .collect();
                checkpoint["phase"] = json!("preparation");
                terminal = true;
            }
            "intent"
                if self.ready
                    && same
                    && !self.manual
                    && !self.pending
                    && self.error.is_empty()
                    && self.artifacts.complete()
                    && self.artifacts.logs.is_empty() =>
            {
                let (tool, _) = job.scenario.step(index)?;
                if payload["tool"] != tool {
                    return Err(Error::Conflict);
                }
                checkpoint["tool"] = json!(tool);
                self.pending = true;
            }
            "artifact" if self.ready && !self.manual => {
                if let Some(reference) = self
                    .artifacts
                    .save(job, payload, index, self.pending)
                    .await?
                {
                    checkpoint["artifact"] = reference.clone();
                    ack["artifact"] = reference;
                }
            }
            "step" if self.pending && same => {
                let (tool, requirement) = job.scenario.step(index)?;
                let mut step = payload["step"].clone();
                if step["tool"] != tool
                    || !matches!(step["status"].as_str(), Some("success" | "error"))
                    || step["requirement"].as_str().unwrap_or_default() != requirement
                    || (tool != "browser_tap" && step.get("touch").is_some())
                {
                    return Err(Error::Conflict);
                }
                self.artifacts.bind(&mut step)?;
                step["requirement"] = json!(requirement);
                #[cfg(windows)]
                if let Some(app) = job.service()
                    && let Some(issue) =
                        app.assertion(&job.scenario, index, step["status"] == "success")?
                {
                    ack["assertion_error"] = json!(issue);
                    step["status"] = json!("error");
                    step["text"] = json!(issue);
                }
                if step["status"] == "success" {
                    if !job.entered() {
                        return Err(Error::Conflict);
                    }
                    if tool == "browser_tap" && !job.scenario.observed_tap(index, &step["touch"]) {
                        let issue = "Missing or mismatched trusted touch evidence for this target, step and viewport.";
                        ack["assertion_error"] = json!(issue);
                        step["status"] = json!("error");
                        step["text"] = json!(issue);
                    }
                }
                if step["status"] == "error" {
                    self.error = format!(
                        "{} failed: {}",
                        tool,
                        step["text"].as_str().unwrap_or_default()
                    )
                    .chars()
                    .take(2000)
                    .collect();
                }
                let bytes = serde_json::to_vec(&step).map_err(|_| Error::Invalid)?.len();
                self.used = self.used.checked_add(bytes).ok_or(Error::Invalid)?;
                if self.used > self.limit {
                    return Err(Error::Invalid);
                }
                checkpoint["step"] = step.clone();
                self.steps.push(step);
                self.pending = false;
            }
            "takeover"
                if !self.manual
                    && !self.pending
                    && index > 0
                    && self.artifacts.complete()
                    && payload["index"].as_u64() == Some((index - 1) as u64) =>
            {
                #[cfg(windows)]
                if let Some(app) = job.service() {
                    app.revoke();
                }
                self.manual = true;
            }
            "intervened" if self.manual => {
                self.error = "Manual inspection requires fresh automatic verification.".into();
                terminal = true;
            }
            "done"
                if !self.manual
                    && !self.pending
                    && index > 0
                    && self.artifacts.complete()
                    && (!self.error.is_empty() || index == job.scenario.count()) =>
            {
                terminal = true;
            }
            _ => return Err(Error::Conflict),
        }
        Ok((ack, checkpoint, terminal))
    }

    pub fn finish(self, joint: Option<Value>) -> Result<Verification> {
        let assertions = self
            .steps
            .iter()
            .filter(|step| {
                step["status"] == "success" && assertion(step["tool"].as_str().unwrap_or_default())
            })
            .count();
        let passed = self.error.is_empty() && self.ready && !self.manual && !self.steps.is_empty();
        let mut report = json!({
            "backend":"playwright_sdk","error":self.error,
            "assertions":assertions,"completed_calls":self.steps.len(),
            "steps":self.steps,"logs":self.artifacts.logs,
        });
        if self.webkit {
            report["engine"] = json!("webkit");
            report["runtime"] = json!("playwright");
            report["host"] = json!({
                "sdk": self.capability.sdk,
                "runtime_digest": crate::assets::webkit_digest(),
            });
            if self.ready {
                report["version"] = json!(crate::assets::webkit_version());
            }
        } else {
            report["engine"] = json!("chromium");
            report["runtime"] = json!("electron");
            report["host"] = json!(self.capability);
            report["version"] = json!(self.capability.chromium);
        }
        if let Some(observed) = joint {
            report["joint"] = observed;
        }
        if self.ready {
            if self.webkit {
                report["security_profile"] = json!("webkit_process_container_snapshot_v1");
                report["security"] = json!({
                    "process_container":true,"network_denied":true,"node_integration_disabled":true,
                    "isolated_session":true,"manual_intervention":false,
                });
            } else {
                report["security_profile"] = json!("electron_sandboxed_snapshot_v1");
                report["security"] = json!({
                    "renderer_sandbox":true,"node_integration_disabled":true,"isolated_session":true,
                    "outer_appcontainer":false,"manual_intervention":self.manual,
                });
            }
            report["context_lifecycle"] = json!({
                "before_entry":"fresh_browser_with_empty_storage",
                "within_scenario":"reload_retains_storage",
                "between_calls":"no_page_or_storage_carryover",
            });
        } else {
            report["failure_phase"] = json!("preparation");
        }
        if serde_json::to_vec(&report)
            .map_err(|_| Error::Invalid)?
            .len()
            > self.limit
        {
            return Err(Error::Invalid);
        }
        Ok(Verification { passed, report })
    }
}
