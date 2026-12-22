//! Filesystem observation and mutation run outside the shared writer. Never
//! accept a substituted ancestor, a service directory, or an existing alias.
use super::*;
use std::path::{Component, Path, PathBuf};

pub(super) fn requested(spec: &Value) -> Result<PathBuf> {
    let input = field(spec, "root_path")?;
    let root = Path::new(input);
    let invalid_path = || refuse("invalid_root", 422);
    if input.contains(['\r', '\n', '\0'])
        || input.len() > 32767
        || input.trim().is_empty()
        || root.components().any(|c| matches!(c, Component::ParentDir))
    {
        return Err(invalid_path());
    }
    match spec["base_path"].as_str() {
        Some(base)
            if !base.contains(['\r', '\n', '\0'])
                && Path::new(base).is_absolute()
                && root.components().all(|c| matches!(c, Component::Normal(_))) =>
        {
            Ok(Path::new(base).join(root))
        }
        None if root.is_absolute() => Ok(root.to_owned()),
        _ => Err(invalid_path()),
    }
}

#[cfg(windows)]
pub(super) struct Guard(zeekagent_sandbox::DirectoryPin);

#[cfg(windows)]
impl Guard {
    pub fn open(path: &Path, profile: &Path) -> Result<Self> {
        zeekagent_sandbox::DirectoryPin::acquire(path, profile)
            .map(Self)
            .map_err(|err| match err {
                zeekagent_sandbox::Error::FileScope => refuse("service_storage", 403),
                zeekagent_sandbox::Error::Preparation(e)
                    if e.kind() == std::io::ErrorKind::NotFound =>
                {
                    refuse("directory_missing", 422)
                }
                zeekagent_sandbox::Error::Preparation(e)
                    if e.kind() == std::io::ErrorKind::NotADirectory =>
                {
                    refuse("not_directory", 422)
                }
                _ => refuse("invalid_root", 422),
            })
    }

    pub fn path(&self) -> &Path {
        self.0.path()
    }
    pub fn snapshot(&self) -> Value {
        json!({"path":self.path(),"parent":self.0.parent_version(),"directory":self.0.directory_version()})
    }

    pub fn create(&mut self) -> Result<()> {
        self.0.create_leaf().map_err(|error| match error {
            zeekagent_sandbox::Error::FileRecoveryRequired => Error::outstanding(),
            zeekagent_sandbox::Error::FileConflict => refuse("directory_changed", 409),
            _ => refuse("directory_creation_failed", 422),
        })
    }
}

// The shipping desktop and its pinned file handles are Windows-specific.
#[cfg(not(windows))]
pub(super) struct Guard;
#[cfg(not(windows))]
impl Guard {
    pub fn open(_: &Path, _: &Path) -> Result<Self> {
        Err(denied())
    }
    pub fn path(&self) -> &Path {
        unreachable!()
    }
    pub fn snapshot(&self) -> Value {
        unreachable!()
    }
    pub fn create(&mut self) -> Result<()> {
        Err(denied())
    }
}

pub(super) fn observe(db: &Connection, spec: &Value, profile: &Path) -> Result<Value> {
    let path = requested(spec)?;
    let guard = Guard::open(&path, profile)?;
    let snapshot = guard.snapshot();
    if snapshot["directory"].is_null() {
        if spec["create_directory"] != true {
            return Err(refuse("directory_missing", 422));
        }
        crate::history::cutover::check_workspace_creation(db, guard.path())?;
    } else {
        crate::history::cutover::check_workspace(db, guard.path())?;
    }
    Ok(snapshot)
}
