//! Bounded task delegation and capability intersections.
#![forbid(unsafe_code)]

use serde_json::Value;
use sha2::{Digest, Sha256};

pub fn digest(value: &Value) -> String {
    let mut canonical = value.clone();
    canonical.sort_all_objects();
    let bytes = serde_json::to_vec(&canonical).expect("serializing a JSON value");
    format!("sha256:{}", hex::encode(Sha256::digest(bytes)))
}

mod contract;
pub mod deliveries;
mod pipeline;
pub use pipeline::{CheckScope, CoverageGaps, Module, ModulePlan, Relationship};
mod schedule;
mod scope;
pub use contract::{Capability, Mandate, Policy, Purpose, TaskContract, Template};
pub use schedule::{Pending, Status, Transition, choose, intersects, provenance};
pub use scope::{
    Allow, Change, Constraints, Restriction, ScopeAction, ScopeDecision, Source, SourceKind,
    Target, TargetKind, WriteScope, leaf,
};

#[derive(thiserror::Error, Debug, Clone, Eq, PartialEq)]
pub enum Error {
    #[error("The task or its source does not belong to this execution.")]
    Identity,
    #[error("The assignment or scope must be refreshed.")]
    Stale,
    #[error("The assignment contract is not valid.")]
    Contract,
    #[error("Use exact relative files inside the granted workspace.")]
    Path,
    #[error("The assignment conflicts with an active file owner.")]
    Conflict,
    #[error("The active policy denies this capability.")]
    Permission,
    #[error("The task transition is unavailable.")]
    State,
    #[error("An unresolved action requires reconciliation.")]
    Unknown,
    #[error("The task dependency graph is invalid.")]
    Dependency,
    #[error("The supported task limit was reached.")]
    Limit,
}
pub type Result<T> = std::result::Result<T, Error>;

fn nonempty(text: &str, limit: usize) -> bool {
    !text.trim().is_empty() && !text.contains('\0') && text.chars().count() <= limit
}
