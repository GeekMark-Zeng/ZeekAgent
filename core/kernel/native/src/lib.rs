//! Pure execution decisions and internal lease values. These values are
//! created by the transaction owner and never deserialized from the wire.
#![forbid(unsafe_code)]

use serde_json::Value;

mod control;
mod transitions;

pub use control::{
    Action, Decision, EffectState, Facts, Outcome, Phase, PhaseState, Transition, decide,
};
pub use transitions::{Rejected, Status, validate};

/// An immutable admission, plus an opaque fence for exactly one worker.
/// Current permissions and run controls must still be read at each effect.
#[derive(Clone)]
pub struct Lease {
    pub epoch: String,
    pub run_id: String,
    pub generation: i64,
    pub worker: String,
    pub token: String,
    pub session_id: String,
    pub turn_id: String,
    pub workspace_id: Option<String>,
    pub working_copy_id: Option<String>,
    pub configuration: Value,
    pub run: Value,
}

/// A job may outlive the worker that claimed it. A retry receives a fresh
/// token even if its dispatcher or public job ID remains the same.
#[derive(Clone)]
pub struct JobLease {
    pub epoch: String,
    pub job_id: String,
    pub kind: String,
    pub worker: String,
    pub token: String,
    pub attempt: i64,
    pub recovery_policy: String,
    pub run_id: Option<String>,
    pub session_id: Option<String>,
    pub workspace_id: Option<String>,
    pub payload: Value,
    pub snapshot: Value,
}

/// Live scheduling caps are checked inside the claim transaction. A zero cap
/// suspends the corresponding queue without discarding any admitted work.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Limits {
    pub concurrent_runs: u32,
    pub concurrent_managed_runs: u32,
}

impl Limits {
    pub fn new(concurrent_runs: u32) -> Self {
        Self {
            concurrent_runs,
            concurrent_managed_runs: concurrent_runs,
        }
    }
}

impl Default for Limits {
    fn default() -> Self {
        let defaults = zeekagent_domain::default_limits();
        // Broken service defaults suspend dispatch instead of inventing a cap.
        Self::new(
            defaults["concurrent_runs"]
                .as_u64()
                .and_then(|v| v.try_into().ok())
                .unwrap_or(0),
        )
    }
}
