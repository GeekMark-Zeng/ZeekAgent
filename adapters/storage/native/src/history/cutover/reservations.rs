//! An updater may start under a different profile from the handoff. Protect each
//! sealed program next to its own bundle until the owning decision is durable.
//! Nothing in a reservation is used to discover or open a profile.
use super::{Directory, Resource, State, busy, changed, files, profile, studio};
use crate::Result;
use std::{
    fs,
    path::{Path, PathBuf},
};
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

pub(super) struct Pending {
    slot: PathBuf,
    marker: RuntimeReservation,
    staged: Option<tempfile::NamedTempFile>,
    program: PathBuf,
}

/// Confirm that every target is writable before changing ownership. Pending
/// bytes have no special name and do not exclude another publisher on failure.
pub(super) fn stage(resource: &Resource, binding: &str) -> Result<Option<Pending>> {
    if resource.bundle.is_none() {
        return Ok(None);
    }
    let directory = resource.path.parent().ok_or_else(changed)?;
    let parent = directory.parent().ok_or_else(changed)?;
    let marker = RuntimeReservation::new(directory, binding).map_err(|_| changed())?;
    let slot = parent.join(marker.name());
    studio::stable_program(&resource.path)?;
    let staged = if profile::plain(&slot, false)? {
        drop(files::guarded_file(&slot, marker.stamp(), false)?);
        None
    } else {
        Some(files::stage_marker(&slot, marker.stamp())?)
    };
    Ok(Some(Pending {
        slot,
        marker,
        staged,
        program: resource.path.clone(),
    }))
}

/// Publish only after the authoritative transaction commits. A lost receipt
/// is recoverable by repeating the exact preparation or forward repair.
pub(super) fn publish(pending: Option<Pending>) -> Result<()> {
    let Some(Pending {
        slot,
        marker,
        staged,
        program,
    }) = pending
    else {
        return Ok(());
    };
    if let Some(file) = staged {
        drop(file.persist_noclobber(&slot).map_err(|_| changed())?);
    }
    let _pinned = files::guarded_file(&slot, marker.stamp(), false)?;
    studio::stable_program(&program)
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

/// An uninstaller removes the entire application, including any retained
/// runtime, nested profile or retired copy from a different user's session.
/// Inspect directory entries only. Refuse links and unbounded directories.
pub(super) fn check_installation(root: &Path) -> Result<()> {
    let mut handles = vec![];
    let mut tree = files::Inventory::start(root, &mut handles)?;
    let mut pending = vec![root.to_owned()];
    let mut entries = 0;
    check(root)?;
    while let Some(path) = pending.pop() {
        tree.directory(&path)?;
        for item in fs::read_dir(&path).map_err(|_| changed())? {
            let item = item.map_err(|_| changed())?;
            let metadata = item.metadata().map_err(|_| changed())?;
            entries += 1;
            if entries > 100_000 || !profile::regular_metadata(&metadata, metadata.is_dir()) {
                return Err(changed());
            }
            let name = item.file_name().to_string_lossy().to_ascii_lowercase();
            if matches!(
                name.as_str(),
                "zeek.db" | "native.sqlite3" | "restore.pending.json"
            ) || name.starts_with(".zeekagent-runtime-") && name.ends_with(".hold")
            {
                return Err(busy());
            }
            if metadata.is_dir() {
                pending.push(item.path());
            }
        }
    }
    Ok(())
}
