//! Installation is a preview followed by a digest-bound, explicit execution.
//! The approved bytes are immutable. Startup never re-fetches package sources.
mod archive;
pub(in crate::configuration) mod history;
mod manifest;
mod plans;
mod plugins;
mod source;
mod worker;
use super::*;
use crate::{artifacts, emit, execution, new_id};
use archive::{Archive, Limits};
use manifest::{Component, Package};
pub(crate) use plans::cancel_installation;
pub(super) use plugins::{change_component, check_installed};
pub(super) use plugins::{require_current, retire_workspace};
use rusqlite::{OptionalExtension, params};
use std::sync::Arc;
pub use worker::installation_job;
use zeekagent_models::client::Cancellation;

fn transfer_limits(db: &Connection) -> Result<Limits> {
    let mut limits = Limits::get(db)?;
    let size = crate::settings::read(db)?["exports"]["max_bytes"]
        .as_u64()
        .ok_or_else(conflict)?;
    limits.max_file_bytes = size;
    limits.max_archive_bytes = size;
    limits.max_package_bytes = size;
    Ok(limits)
}
type PackageContents = (BTreeMap<String, Vec<u8>>, BTreeSet<String>);
pub(crate) fn decode_package(db: &Connection, blob: &[u8]) -> Result<PackageContents> {
    let archive = Archive::decode(blob, &transfer_limits(db)?)?;
    Ok((archive.files, archive.executable))
}
pub(crate) async fn capture_package(
    store: &Store,
    source: &Value,
) -> Result<(BTreeMap<String, Vec<u8>>, BTreeSet<String>, Option<String>)> {
    validation::check("SourceReference", source)?;
    let limits = store.read(transfer_limits).await?;
    let (archive, revision) = source::capture(store, source, &limits, true).await?;
    Ok((archive.files, archive.executable, revision))
}

pub(in crate::configuration) fn handles(operation: &str) -> bool {
    matches!(
        operation,
        "listPlugins"
            | "getPlugin"
            | "patchPlugin"
            | "deletePlugin"
            | "planSkillImport"
            | "planPluginImport"
            | "getInstallationPlan"
            | "executeInstallationPlan"
    )
}

fn stale() -> Error {
    Error::new(
        412,
        "version_conflict",
        "The reviewed resource has changed.",
    )
}
fn dependency() -> Error {
    Error::new(
        503,
        "dependency_unavailable",
        "The controlled package source or runtime is unavailable.",
    )
}
fn parameter<'a>(req: &'a Call, key: &str) -> Result<&'a str> {
    req.parameter(key).ok_or_else(Error::missing)
}

pub(in crate::configuration) async fn dispatch(
    store: &Store,
    req: Call,
    key: Option<RequestKey>,
) -> Result<Reply> {
    let (key, replay) = super::super::replay(store, key).await?;
    if let Some(saved) = replay {
        return Ok(saved);
    }
    let require = || key.ok_or_else(|| invalid("An Idempotency-Key is required."));
    match req.operation.as_str() {
        "planPluginImport" | "planSkillImport" => plans::create(store, req, require()?).await,
        "getInstallationPlan" => store.read(move |db| plans::get(db, &req)).await,
        "executeInstallationPlan" => {
            let profile = store.directory().to_owned();
            store
                .mutate(
                    req,
                    require()?,
                    |_, _| Ok(()),
                    move |db, req| plans::execute(db, req, &profile),
                )
                .await
        }
        _ => plugins::dispatch(store, req).await,
    }
}
