//! The physical owner, retired profiles and the Studio runtime do not
//! become project inputs when the selected database changes. Only compare
//! recorded paths. Never open a directory named by a cutover record here.
use super::{Error, Path, Result, package, registered, studio};
use rusqlite::Connection;
use serde_json::json;
use std::{collections::BTreeSet, path::PathBuf};

fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The selected path overlaps private service data.",
    )
    .details(json!({"reason":"service_storage"}))
}

/// Existing roots are canonical, pending roots come from the pinned parent
/// and one validated leaf. SQLite and Windows use different drive prefixes.
fn key(path: &Path) -> PathBuf {
    #[cfg(windows)]
    {
        let value = path.to_string_lossy().replace('/', "\\");
        PathBuf::from(value.strip_prefix(r"\\?\").unwrap_or(&value).to_lowercase())
    }
    #[cfg(not(windows))]
    path.to_owned()
}

fn overlap(root: &Path, target: &Path) -> bool {
    target.starts_with(root) || root.starts_with(target)
}

fn database_directory(db: &Connection) -> Result<&Path> {
    db.path()
        .map(Path::new)
        .filter(|p| p.is_absolute())
        .and_then(Path::parent)
        .ok_or_else(Error::unavailable)
}

const STUDIO_FOLDER: &str = "dev.zeekagent.studio";

fn explicit_home(home: &Path) -> bool {
    std::env::var_os("STUDIO_PROFILE_DIR")
        .is_some_and(|v| Path::new(&v).is_absolute() && key(Path::new(&v)) == key(home))
}

/// The name "core" on its own does not give this service authority over
/// sibling folders. Desktop startup prepares the log and Electron home
/// before launching the service, including under a custom profile.
fn studio_home(profile: &Path) -> Option<PathBuf> {
    let (name, electron) = studio::slot(profile)?;
    let home = profile.parent()?;
    if home.file_name()?.eq_ignore_ascii_case(STUDIO_FOLDER)
        || explicit_home(home)
        || (crate::profile::plain(&home.join(electron), true).ok() == Some(true)
            && crate::profile::plain(&home.join("logs"), true).ok() == Some(true)
            && crate::profile::plain(&home.join("logs").join(format!("{name}.log")), false).ok()
                == Some(true))
    {
        Some(key(home))
    } else {
        None
    }
}

/// Desktop stores its connection separately in roaming AppData only for
/// the default local profile. An explicit profile unifies both paths.
fn studio_connection(home: &Path) -> PathBuf {
    if !explicit_home(home)
        && let Some(local) = std::env::var_os("LOCALAPPDATA")
        && key(&Path::new(&local).join(STUDIO_FOLDER)) == home
        && let Some(roaming) = std::env::var_os("APPDATA").map(PathBuf::from)
        && roaming.is_absolute()
    {
        return key(&roaming.join(STUDIO_FOLDER).join("connection.json"));
    }
    home.join("connection.json")
}

const STUDIO: &[&str] = &[
    "core",
    "core.native",
    "core.retired",
    "core-dev",
    "core-dev.native",
    "core-dev.retired",
    "electron",
    "electron-dev",
    "tmp/browser-previews/electron",
    "tmp/browser-previews/electron-dev",
    "logs/core.log",
    "logs/core.log.previous",
    "logs/core-dev.log",
    "logs/core-dev.log.previous",
    "logs/studio.log",
    "logs/studio.log.process.log",
    "logs/studio-dev.log",
    "logs/studio-dev.log.process.log",
    "client-state-transfer.json",
];

/// Admissions and package imports also cover the separately verified
/// source and backup, which need not be siblings of the running profile.
pub(crate) struct PrivatePaths {
    roots: Vec<PathBuf>,
    bound: bool,
}

impl PrivatePaths {
    pub(crate) fn load(db: &Connection) -> Result<Self> {
        Self::collect(db, None)
    }

    /// Offline verification of the selected native program must still
    /// exclude the data, the old writer and every other registered build.
    pub(super) fn require_program(
        db: &Connection,
        program: &Path,
        bundle: Option<&Path>,
        pending: &[PathBuf],
    ) -> Result<()> {
        let mut paths = Self::collect(db, Some(program))?;
        // The initial pair is not in SQLite yet. Its canonical Windows
        // paths must use the same drive prefix and case as recorded roots.
        paths.roots.extend(pending.iter().map(|root| key(root)));
        paths.require(bundle.unwrap_or(program))
    }

    fn collect(db: &Connection, selected: Option<&Path>) -> Result<Self> {
        let profile = database_directory(db)?;
        let sources = super::super::backup::resume::protected_roots(db)?;
        let state = registered(db)?;
        let mut roots = vec![key(profile)];
        let mut homes: BTreeSet<_> = studio_home(profile).into_iter().collect();
        if let Some(state) = &state {
            roots.push(key(&state.pair.legacy.path));
            roots.push(key(&state.pair.native.path));
            roots.push(key(&state.pair.backup.path));
            if !state.closed {
                let native = state
                    .programs
                    .approved()
                    .filter(|p| Some(p.path.as_path()) != selected);
                for program in std::iter::once(&state.pair.previous).chain(native) {
                    // Only a sealed inventory reserves its containing tree.
                    // Standalone tools do not own unrelated sibling projects.
                    let reserved = if program.bundle.is_some() {
                        let folder = program.path.parent().ok_or_else(denied)?;
                        let claim = zeekagent_sandbox::RuntimeReservation::new(
                            folder,
                            state.programs.owner(),
                        )
                        .map_err(|_| denied())?;
                        roots.push(key(&folder.parent().ok_or_else(denied)?.join(claim.name())));
                        folder
                    } else {
                        &program.path
                    };
                    roots.push(key(reserved));
                }
            }
            // A manual migration is not a Studio pairing. Check both sides
            // of the fixed naming convention, even in a restored copy.
            if let Some(sibling) = studio::legacy(&state.pair.native.path)
                && key(&sibling) == key(&state.pair.legacy.path)
                && let Some(home) = sibling.parent()
            {
                homes.insert(key(home));
            }
        }
        for origin in &sources {
            roots.push(key(origin));
            homes.extend(studio_home(origin));
        }
        for home in homes {
            roots.extend(STUDIO.iter().map(|name| home.join(name)));
            roots.push(studio_connection(&home));
        }
        Ok(Self {
            roots,
            bound: !sources.is_empty() || state.is_some(),
        })
    }

    pub(crate) fn require(&self, canonical: &Path) -> Result<()> {
        Self::require_path(&self.roots, canonical)
    }

    pub(crate) fn require_path(roots: &[PathBuf], canonical: &Path) -> Result<()> {
        let workspace = key(canonical);
        if !workspace.is_absolute() || roots.iter().any(|root| overlap(root, &workspace)) {
            return Err(denied());
        }
        Ok(())
    }

    /// Git may follow a verified worktree backlink to a separate metadata
    /// store. These names are exclusions only, not directories to open.
    pub(crate) fn reservations(self) -> std::sync::Arc<[PathBuf]> {
        self.roots.into()
    }

    fn check(&self, path: &Path, allow_new: bool) -> Result<()> {
        if self.bound {
            self.require(&package::location(path, allow_new)?)
        } else {
            self.require(path)
        }
    }
}

pub(crate) fn check_workspace(db: &Connection, path: &Path) -> Result<()> {
    PrivatePaths::load(db)?.check(path, false)
}

/// A saved workspace ID never grants access to a directory subsequently
/// reserved for Studio. The caller's existing identity and handle checks
/// still govern opening this canonical root.
pub(crate) fn check_registered_root(db: &Connection, path: &Path) -> Result<()> {
    PrivatePaths::load(db)?.require(path)
}

/// Only for a new leaf while the registration worker pins the existing
/// parent. Publication always checks the resulting directory again.
pub(crate) fn check_workspace_creation(db: &Connection, path: &Path) -> Result<()> {
    PrivatePaths::load(db)?.check(path, true)
}
