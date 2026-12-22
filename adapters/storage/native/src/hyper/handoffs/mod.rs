//! Only a designated, versioned producer result can be read after a verified
//! delivery. A summary and a witness both refer to the actual original run.
use super::*;
use crate::{Store, artifacts, verification};
use execution::Lease;
use serde_json::Value;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};
use zeekagent_models::Binding;
use zeekagent_verification::digest;

mod access;
pub(in crate::hyper) mod inquiry;
mod issue;
mod joint;
mod reads;
mod restore;
mod retained;
mod rules;
pub(crate) use access::permits_report_model;
pub use access::{check_route, has_history};
pub(super) use access::{declarations, validate_mandate};
pub(super) use issue::{consumed, published, ready_to_close, reconcile};
pub(super) use joint::covered;
pub(crate) use joint::record as record_browser;
pub use joint::service_source;
pub use reads::{available, tool};
pub(crate) use restore::{after_backup_restore, restore};
pub(crate) use retained::import_history;
pub(super) use rules::validate as validate_rules;
pub(super) use rules::{attach, list, rebind, register, revoke_run};

pub const OPERATIONS: &[&str] = &[
    "withdrawHyperFileHandoff",
    "getHyperHandoffFileSource",
    "listHyperJointAttempts",
    "getHyperReportReview",
    "getHyperRestoreReview",
    "listHyperRestoreFiles",
];

fn safe_file(path: &str) -> bool {
    if path.chars().count() > 4096
        || path.contains(['*', '?', '[', ']'])
        || zeekagent_delegation::leaf(path).is_err()
    {
        return false;
    }
    path.split('/').all(|piece| {
        let name = piece.to_lowercase();
        !matches!(
            name.as_str(),
            ".git"
                | ".npmrc"
                | ".pypirc"
                | ".netrc"
                | "_netrc"
                | "credentials"
                | "id_rsa"
                | "id_ed25519"
        ) && !name.starts_with(".env.")
            && ![".pem", ".pfx", ".p12", ".key"]
                .iter()
                .any(|s| name.ends_with(s))
    })
}

fn unsigned(value: &Value, name: &str) -> Result<u64> {
    value[name]
        .as_u64()
        .ok_or_else(|| invalid("number_required"))
}

fn source(db: &Connection, req: &Call) -> Result<Reply> {
    let task = path(req, "task_id")?;
    let grant = access::current(db, path(req, "handoff_id")?)?;
    if grant["recipient_task_id"] != task
        || query(req, "objective_id").is_some_and(|g| grant["objective_id"] != g)
    {
        return Err(Error::missing());
    }
    Ok(ok(grant["source"].clone()))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    match req.operation.as_str() {
        "withdrawHyperFileHandoff" => rules::withdraw(db, req),
        "getHyperHandoffFileSource" => source(db, req),
        "listHyperJointAttempts" => joint::attempts(db, req),
        "getHyperReportReview" => inquiry::get(db, req),
        "getHyperRestoreReview" | "listHyperRestoreFiles" => restore::handle(db, req),
        _ => Err(Error::missing()),
    }
}
