//! Studio keeps one stable logical name across releases. The only physical
//! alternative is an adjacent, reviewed profile. No user file supplies a path.
use super::{Directory, State, files};
use crate::{
    Result,
    profile::{Profile, incompatible, plain},
};
use std::path::{Path, PathBuf};

fn target(source: &Path) -> Option<PathBuf> {
    let name = source.file_name()?.to_str()?;
    (name.eq_ignore_ascii_case("core") || name.eq_ignore_ascii_case("core-dev"))
        .then(|| source.with_extension("native"))
}

pub(super) fn legacy(candidate: &Path) -> Option<PathBuf> {
    let name = candidate.file_name()?.to_str()?;
    (name.eq_ignore_ascii_case("core.native") || name.eq_ignore_ascii_case("core-dev.native"))
        .then(|| candidate.with_extension(""))
}

pub(super) fn slot(profile: &Path) -> Option<(&'static str, &'static str)> {
    let source = legacy(profile);
    let path = source.as_deref().unwrap_or(profile);
    target(path)?;
    Some(if path.file_name()?.eq_ignore_ascii_case("core-dev") {
        ("core-dev", "electron-dev")
    } else {
        ("core", "electron")
    })
}

pub(super) fn check_layout(source: &Path, candidate: &Path) -> Result<()> {
    if target(source).is_some_and(|paired| paired != candidate)
        || legacy(candidate).is_some_and(|paired| paired != source)
    {
        return Err(incompatible());
    }
    Ok(())
}

/// Prepare owns the candidate lock before this check. A publisher creates
/// its swap slot first and verifies that lock before retiring any program.
pub(super) fn stable_program(executable: &Path) -> Result<()> {
    let directory = executable.parent().ok_or_else(incompatible)?;
    let mut slot = directory.as_os_str().to_os_string();
    slot.push(".swap");
    if plain(Path::new(&slot), true)? {
        return Err(incompatible());
    }
    Ok(())
}

pub(crate) fn claim_service(source: PathBuf) -> Result<Profile> {
    let Some(candidate) = target(&source) else {
        if legacy(&source).is_some()
            && plain(&source.with_extension("retired"), true)?
            && !plain(&source.join("native.sqlite3"), false)?
        {
            return Err(incompatible());
        }
        return Profile::claim(source);
    };
    if !plain(&candidate, true)? {
        // The old writer owns this slot again. Only an offline import may
        // fill it after archival, even if both former names are now absent.
        if plain(&source.with_extension("retired"), true)? {
            return Err(incompatible());
        }
        let profile = Profile::claim(source)?;
        if plain(&candidate, true)? {
            return Err(incompatible());
        }
        return Ok(profile);
    }

    // A partial preparation, abandoned candidate, or missing source must
    // never make a new database appear at either end of the binding.
    let legacy = Directory::inspect(&source).map_err(|_| incompatible())?;
    let selected = Directory::inspect(&candidate).map_err(|_| incompatible())?;
    if !files::guard_present(&legacy.path)? || plain(&legacy.path.join("native.sqlite3"), false)? {
        return Err(incompatible());
    }
    Profile::claim_for(selected.path, Some(legacy.path))
}

pub(super) fn check_binding(profile: &Profile, state: Option<&State>) -> Result<()> {
    // An operator can also select an activated sibling by physical name.
    // Derive its fixed neighbor locally before consulting any saved path.
    let direct = state
        .filter(|s| s.phase == "active")
        .and_then(|_| legacy(&profile.root));
    let Some(source) = profile.studio_source.as_ref().or(direct.as_ref()) else {
        return Ok(());
    };
    let active = state
        .filter(|s| s.phase == "active")
        .ok_or_else(incompatible)?;
    if active.pair.legacy.path != *source || active.pair.native.path != profile.root {
        return Err(incompatible());
    }
    Ok(())
}

fn inspect_replacement(source: &Path, runtime: &Path, replaced: &Path) -> Result<()> {
    let candidate = target(source).ok_or_else(incompatible)?;
    let paired = plain(&candidate, true)?;
    if !plain(source, true)? {
        return if paired { Err(incompatible()) } else { Ok(()) };
    }
    let guard = files::guard_present(source)?;
    let needs_legacy =
        plain(&source.join("zeek.db"), false)? && plain(&runtime.join("python.exe"), false)?;
    if !paired {
        return if guard || needs_legacy {
            Err(incompatible())
        } else {
            Ok(())
        };
    }

    // Only open the predetermined sibling in read-only mode. Compare the
    // pair's paths as data, never as executable or additional query targets.
    let legacy = Directory::inspect(source)?;
    let native = Directory::inspect(&candidate)?;
    let file = native.path.join("native.sqlite3");
    if !plain(&file, false)? {
        return Err(incompatible());
    }
    crate::profile::require_single_link(&file)?;
    let db = Profile::reader(&file)?;
    let Some(state) = super::registered(&db)? else {
        // A writer that began before publication might still be preparing
        // the first registration. Recheck after acquiring its read barrier.
        let _barrier = files::registration_barrier(&native.path)?;
        if super::registered(&db)?.is_some() {
            return Err(incompatible());
        }
        return if guard || needs_legacy {
            Err(incompatible())
        } else {
            Ok(())
        };
    };
    let pair = state.pair;
    if pair.native != native
        || pair.legacy != legacy
        || pair.target_epoch != super::epoch(&db)?
        || pair.backup.path.starts_with(replaced)
    {
        return Err(incompatible());
    }
    if state.phase == "retired" {
        return if guard || needs_legacy || pair.previous.path.starts_with(replaced) {
            Err(incompatible())
        } else {
            Ok(())
        };
    }
    let _marker = files::marker(source, state.programs.owner(), false)?;
    if state.closed && state.phase == "active" {
        return Ok(());
    }
    if state.programs.protects(replaced) || pair.previous.path.starts_with(replaced) {
        return Err(super::busy());
    }
    Ok(())
}

// A first launch can select a new isolated profile several levels below
// an existing directory. Resolve only its ordinary prefix. This path is
// for inspection, never used to publish, create or open an absent profile.
fn intended_home(home: &Path) -> Result<(PathBuf, bool)> {
    super::package::local_name(home)?;
    let mut prefix = PathBuf::new();
    for component in home.components() {
        prefix.push(component);
        if matches!(component, std::path::Component::Normal(_)) && !plain(&prefix, true)? {
            let suffix = home.strip_prefix(&prefix).map_err(|_| incompatible())?;
            return Ok((super::package::location(&prefix, true)?.join(suffix), false));
        }
    }
    Ok((super::package::location(home, false)?, true))
}

/// Authorize replacement of generated program files, never a database.
pub fn check_runtime_update(home: &Path, runtime: &Path) -> Result<serde_json::Value> {
    let (home, present) = intended_home(home)?;
    let runtime = super::package::location(runtime, true)?;
    if home.starts_with(&runtime) || runtime.starts_with(&home) {
        return Err(incompatible());
    }
    super::reservations::check(&runtime)?;
    if present {
        for name in ["core-dev", "core"] {
            inspect_replacement(&home.join(name), &runtime, &runtime)?;
        }
    }
    Ok(serde_json::json!({"replaceable":true}))
}

/// The Windows installer removes an entire application tree. Check the
/// original installation and the selected destination independently. A
/// fresh install may have several missing path components and must not
/// create any profile or discover an executable from an existing install.
pub fn check_studio_install(homes: &[PathBuf], installation: &Path) -> Result<serde_json::Value> {
    let (root, installed) = intended_home(installation)?;
    let (resources, _) = intended_home(&root.join("resources"))?;
    let (runtime, _) = intended_home(&resources.join("core-runtime"))?;
    if homes.is_empty() {
        return Err(incompatible());
    }
    let normalized = |path: &Path| PathBuf::from(path.to_string_lossy().to_lowercase());
    let replaced = normalized(&root);
    for item in homes {
        let (home, present) = intended_home(item)?;
        let profile = normalized(&home);
        if replaced.starts_with(&profile) || profile.starts_with(&replaced) {
            return Err(incompatible());
        }
        if present && installed {
            for name in ["core-dev", "core"] {
                inspect_replacement(&home.join(name), &runtime, &root)?;
            }
        }
    }
    if installed {
        super::reservations::check_installation(&root)?;
    }
    Ok(serde_json::json!({"replaceable":true}))
}
