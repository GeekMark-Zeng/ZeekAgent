//! Hold non-delete-sharing handles for a single user-named directory.
//! The parent must already exist. Creation never traverses into another
//! workspace or recursively creates ancestors.
use super::paths::{self, Pins, Target};
use crate::{Error, Result};
use std::path::{Path, PathBuf};
use std::{fs, io};

pub struct DirectoryPin {
    parents: Pins,
    parent: Target,
    directory: Option<Target>,
    path: PathBuf,
}

fn canonical_key(path: &Path) -> Result<PathBuf> {
    let local = paths::absolute(&path.canonicalize()?)?;
    Ok(PathBuf::from(
        local.to_str().ok_or(Error::FileScope)?.to_lowercase(),
    ))
}

impl DirectoryPin {
    pub fn acquire(path: &Path, profile: &Path) -> Result<Self> {
        let requested = paths::absolute(path)?;
        let parent = requested.parent().ok_or(Error::FileScope)?;
        let mut pins = Pins::default();
        let parent = if parent.parent().is_none() {
            Target {
                identity: pins.pin_directory(parent)?,
                path: parent.to_owned(),
            }
        } else {
            pins.directory(parent)?
        };
        let path = parent
            .path
            .join(requested.file_name().ok_or(Error::FileScope)?);
        let directory = match fs::symlink_metadata(&path) {
            Ok(entry) if entry.is_file() => {
                return Err(io::Error::from(io::ErrorKind::NotADirectory).into());
            }
            Ok(_) => Some(pins.directory(&path)?),
            Err(error) if error.kind() == io::ErrorKind::NotFound => None,
            Err(error) => return Err(error.into()),
        };
        let path = directory.as_ref().map(|d| d.path.clone()).unwrap_or(path);
        let key = PathBuf::from(path.to_str().ok_or(Error::FileScope)?.to_lowercase());
        let image = std::env::current_exe()?;
        for protected in [profile, image.parent().ok_or(Error::FileScope)?] {
            let prefix = canonical_key(protected)?;
            if key.starts_with(&prefix) || prefix.starts_with(&key) {
                return Err(Error::FileScope);
            }
        }
        Ok(Self {
            parents: pins,
            parent,
            directory,
            path,
        })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }
    pub fn parent_version(&self) -> impl serde::Serialize + '_ {
        &self.parent
    }
    pub fn directory_version(&self) -> Option<impl serde::Serialize + '_> {
        self.directory.as_ref()
    }
    pub fn create_leaf(&mut self) -> Result<()> {
        if self.directory.is_some() {
            return Err(Error::FileConflict);
        }
        fs::create_dir(&self.path)?;
        let root = self
            .parents
            .directory(&self.path)
            .map_err(|_| Error::FileRecoveryRequired)?;
        if root.path != self.path {
            return Err(Error::FileRecoveryRequired);
        }
        self.directory = Some(root);
        Ok(())
    }
}
