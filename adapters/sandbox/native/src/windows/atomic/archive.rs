//! A retired Studio profile may only move into its own private sibling.
//! The online service has no route to this offline maintenance primitive.
use super::super::paths::{Pins, WorkspaceIdentity, absolute, identity};
use crate::{Error, Result};
use std::fs::{File, OpenOptions};
use std::os::windows::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use windows_sys::Win32::Storage::FileSystem::{
    DELETE, FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, FILE_READ_ATTRIBUTES,
    FILE_SHARE_READ, FILE_SHARE_WRITE, FILE_TRAVERSE,
};

/// Hold the exact approved directory, its ancestors and the independent
/// archive folder while the caller drains the candidate's SQLite handles.
pub struct RetiredCandidate {
    directory: File,
    destination: PathBuf,
    owner: WorkspaceIdentity,
    _parents: Pins,
}

impl RetiredCandidate {
    pub fn pin(
        source: &Path,
        owner: WorkspaceIdentity,
        archive: WorkspaceIdentity,
        binding: &str,
    ) -> Result<Self> {
        let source = absolute(source)?;
        if !matches!(
            source.file_name().and_then(|s| s.to_str()),
            Some("core.native" | "core-dev.native")
        ) || binding.len() != 64
            || !binding
                .bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
        {
            return Err(Error::FileConflict);
        }
        let mut parents = Pins::default();
        let storage = parents.directory(&source.with_extension("retired"))?;
        if storage.identity.directory_id() != archive
            || storage.path != source.with_extension("retired")
        {
            return Err(Error::FileConflict);
        }
        let directory = OpenOptions::new()
            .access_mode(DELETE | FILE_READ_ATTRIBUTES | FILE_TRAVERSE)
            .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS)
            .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE)
            .open(&source)?;
        if identity(&directory, true)?.directory_id() != owner
            || absolute(&source.canonicalize()?)? != source
        {
            return Err(Error::FileConflict);
        }
        Ok(Self {
            directory,
            destination: storage.path.join(binding),
            owner,
            _parents: parents,
        })
    }

    pub fn archive(self) -> Result<()> {
        super::publish(&self.directory, &self.destination, false)?;
        if identity(&self.directory, true)?.directory_id() != self.owner
            || absolute(&self.destination.canonicalize()?)? != self.destination
        {
            return Err(Error::FileConflict);
        }
        Ok(())
    }
}
