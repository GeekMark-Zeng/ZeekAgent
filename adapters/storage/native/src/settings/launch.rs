//! Immutable launch defaults for a standalone server process. They never
//! change a stored setting, approve an operation or travel in a backup.
use super::{Error, Result, Value, json};
use std::{collections::BTreeSet, path::PathBuf, sync::OnceLock};

#[derive(Default)]
pub struct LaunchPolicy {
    pub user_home: Option<PathBuf>,
    pub fallback_model: Option<String>,
    pub disabled: BTreeSet<String>,
}

static LAUNCH: OnceLock<LaunchPolicy> = OnceLock::new();

pub fn launch() -> &'static LaunchPolicy {
    LAUNCH.get_or_init(LaunchPolicy::default)
}

impl LaunchPolicy {
    /// Called only by the process entry point before opening a profile.
    pub fn install(self) -> Result<()> {
        if self.user_home.as_ref().is_some_and(|p| !p.is_absolute())
            || self
                .fallback_model
                .as_ref()
                .is_some_and(|m| m.trim().is_empty() || m.contains(['\r', '\n', '\0']))
            || self.disabled.iter().any(|feature| {
                !matches!(
                    feature.as_str(),
                    "sim_harness"
                        | "compact_prompts"
                        | "dynamic_tools"
                        | "working_context"
                        | "resource_feedback"
                        | "automatic_evidence_binding"
                        | "simplified_execution"
                )
            })
        {
            return Err(Error::invalid("Invalid service launch settings."));
        }
        LAUNCH.set(self).map_err(|_| Error::unavailable())
    }

    pub(crate) fn advertise(&self, current: &mut Value) {
        if self.disabled.contains("sim_harness") {
            current["available_harness_modes"] = json!(["standard"]);
        }
    }

    pub(crate) fn select(&self, mode: &str, source: &str) -> Result<Value> {
        let mut picked = mode;
        let mut provenance = source;
        if mode == "sim" && self.disabled.contains("sim_harness") {
            if source == "draft" {
                return Err(Error::new(
                    409,
                    "dependency_conflict",
                    "The requested harness is unavailable.",
                )
                .details(json!({"reason":"sim_unavailable"})));
            }
            picked = "standard";
            provenance = "default";
        }
        let mut policy = json!({"mode":picked, "version":if picked=="sim"{crate::verification::SELF_CHECK_VERSION}else{1}, "source":provenance});
        if !self.disabled.is_empty() {
            policy["disabled"] = json!(self.disabled);
        }
        Ok(policy)
    }
}
