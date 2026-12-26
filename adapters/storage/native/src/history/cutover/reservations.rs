//! An updater may start under a different profile from the handoff. Protect each
//! sealed program next to its own bundle until the owning decision is durable.
//! Nothing in a reservation is used to discover or open a profile.
use super::{Directory, Resource, State, busy, changed, files, profile, studio};
use crate::Result;
use std::{fs, path::Path};
use zeekagent_sandbox::RuntimeReservation;

pub(super) fn check(directory: &Path) -> Result<()> {
    let parent = directory.parent().ok_or_else(changed)?;
    let prefix = RuntimeReservation::prefix(directory).map_err(|_| changed())?;
    for item in fs::read_dir(parent).map_err(|_| changed())? {
        let name = item.map_err(|_| changed())?.file_name();
        if name
            .to_string_lossy()
            .to_ascii_lowercase()
            .starts_with(&prefix)
        {
            return Err(busy());
        }
    }
    Ok(())
}

/// The transaction still owns the profile, executable and runtime inventory.
/// A concurrent publisher claims its swap slot before checking this marker.
pub(super) fn hold(resource: &Resource, binding: &str) -> Result<()> {
    if resource.bundle.is_none() {
        return Ok(());
    }
    let directory = resource.path.parent().ok_or_else(changed)?;
    let parent = directory.parent().ok_or_else(changed)?;
    let marker = RuntimeReservation::new(directory, binding).map_err(|_| changed())?;
    let slot = parent.join(marker.name());
    studio::stable_program(&resource.path)?;
    let _pinned = files::guarded_file(&slot, marker.stamp(), true)?;
    studio::stable_program(&resource.path)
}

pub(super) fn release(state: &State) -> Result<bool> {
    let programs = std::iter::once(&state.pair.previous).chain(state.programs.approved());
    let mut released = false;
    for program in programs.filter(|resource| resource.bundle.is_some()) {
        let directory = program.path.parent().ok_or_else(changed)?;
        let parent = directory.parent().ok_or_else(changed)?;
        let marker =
            RuntimeReservation::new(directory, state.programs.owner()).map_err(|_| changed())?;
        let slot = parent.join(marker.name());
        // Previously registered pairs may predate reservations. An interrupted
        // release can also leave only a subset of the original reservations.
        if !profile::plain(&slot, false)? {
            continue;
        }
        let root = Directory::inspect(parent)?;
        #[cfg(windows)]
        zeekagent_sandbox::remove_runtime_reservation(
            &root.path,
            serde_json::from_value(root.identity)?,
            &marker,
        )
        .map_err(|_| changed())?;
        #[cfg(not(windows))]
        {
            drop(files::guarded_file(&slot, marker.stamp(), false)?);
            root.verify()?;
            fs::remove_file(&slot).map_err(|_| changed())?;
        }
        released = true;
    }
    Ok(released)
}
