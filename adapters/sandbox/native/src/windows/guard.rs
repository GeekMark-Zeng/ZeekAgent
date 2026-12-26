//! Resolve a scope-approved workspace key without following reparse points. Only
//! metadata is inspected before authorization. Reopen and compare before access.

use std::fs::{File, OpenOptions};
use std::io::{self, Read};
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

use serde::Serialize;
use windows_sys::Win32::Foundation::{ERROR_SHARING_VIOLATION, GENERIC_READ, GENERIC_WRITE};
use windows_sys::Win32::Storage::FileSystem::{
    DELETE, FILE_FLAG_OPEN_REPARSE_POINT, FILE_READ_ATTRIBUTES, FILE_SHARE_DELETE, FILE_SHARE_READ,
    FILE_SHARE_WRITE,
};

use super::paths::{self, Identity, Pins, Target, unique_file};
use crate::{Error, MAX_FILE_BYTES, Result};

#[derive(Clone, Copy, PartialEq)]
pub(super) enum OpenAs {
    Metadata,
    Read,
    Replace,
    Delete,
}

#[derive(Serialize, Eq, PartialEq)]
struct Version {
    id: Identity,
    modified: u64,
    bytes: u64,
}

#[derive(Serialize, Eq, PartialEq)]
pub(super) struct Binding {
    ancestors: Vec<Identity>,
    file: Option<Version>,
    missing: Vec<PathBuf>,
}

impl Binding {
    /// A previous output may have created a shared parent between batch
    /// preflight and this file's turn. Every existing ancestor and leaf
    /// must still have the original identity and version.
    pub(super) fn check_publication(&self, initial: &Self) -> Result<()> {
        let created = self.ancestors.len().saturating_sub(initial.ancestors.len());
        if self.file != initial.file
            || !self.ancestors.starts_with(&initial.ancestors)
            || initial.missing.get(created..) != Some(self.missing.as_slice())
        {
            return Err(Error::FileConflict);
        }
        Ok(())
    }

    pub(super) fn directory_identity(&self) -> Option<&Identity> {
        if self.file.is_some() || !self.missing.is_empty() {
            return None;
        }
        self.ancestors.last()
    }
}

pub(super) struct Guard {
    pins: Pins,
    file: Option<File>,
    pub path: PathBuf,
    pub binding: Binding,
}

fn version(file: &File) -> Result<Version> {
    let info = file.metadata()?;
    Ok(Version {
        id: unique_file(file)?,
        modified: info.last_write_time(),
        bytes: info.len(),
    })
}

fn unaliased(path: &Path) -> Result<()> {
    if paths::absolute(&path.canonicalize()?)? != path {
        return Err(Error::FileScope);
    }
    Ok(())
}

impl Guard {
    /// Require a visible scope and an authorized path before asking for file contents.
    pub fn open(
        root: &Target,
        denied: &[Target],
        logical: &str,
        directory: bool,
        mode: OpenAs,
    ) -> Result<Self> {
        let mut pins = Pins::default();
        let path = paths::inside(&root.path, Path::new(logical))?;
        if denied.iter().any(|item| path.starts_with(&item.path)) {
            return Err(Error::FileScope);
        }
        if pins.directory(&root.path)? != *root {
            return Err(Error::FileConflict);
        }
        let mut current = root.path.clone();
        let mut ancestors = vec![root.identity.clone()];
        let mut missing = Vec::new();
        let mut file = None;
        let mut captured = None;
        let mut parts = logical.split('/').peekable();
        while let Some(name) = parts.next() {
            if logical == "." && directory {
                break;
            }
            if name == "."
                || name.is_empty()
                || name.eq_ignore_ascii_case(".git")
                || name.eq_ignore_ascii_case(".zeek")
                || name.contains('\\')
            {
                return Err(Error::FileScope);
            }
            current.push(name);
            if parts.peek().is_none() && !directory {
                if missing.is_empty() {
                    let target = OpenOptions::new()
                        .access_mode(match mode {
                            OpenAs::Metadata => FILE_READ_ATTRIBUTES,
                            OpenAs::Read => GENERIC_READ,
                            OpenAs::Replace => GENERIC_READ | GENERIC_WRITE,
                            OpenAs::Delete => GENERIC_READ | DELETE,
                        })
                        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
                        // Windows requires delete sharing on the destination even for an
                        // atomic POSIX replacement. Keep other writers out and recheck
                        // the current name against this pinned handle at publication.
                        .share_mode(if mode == OpenAs::Replace {
                            FILE_SHARE_READ | FILE_SHARE_DELETE
                        } else {
                            FILE_SHARE_READ
                        })
                        .open(&path);
                    match target {
                        Ok(handle) => {
                            captured = Some(version(&handle)?);
                            unaliased(&path)?;
                            file = Some(handle);
                        }
                        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
                        Err(error)
                            if error.raw_os_error() == Some(ERROR_SHARING_VIOLATION as i32) =>
                        {
                            return Err(Error::FileConflict);
                        }
                        Err(error) => return Err(error.into()),
                    }
                }
                break;
            }
            if !missing.is_empty() {
                missing.push(current.clone());
                continue;
            }
            match pins.pin_directory(&current) {
                Ok(id) => {
                    unaliased(&current)?;
                    ancestors.push(id);
                }
                Err(Error::Preparation(error))
                    if !directory && error.kind() == io::ErrorKind::NotFound =>
                {
                    missing.push(current.clone());
                }
                Err(error) => return Err(error),
            }
        }
        Ok(Self {
            pins,
            file,
            path,
            binding: Binding {
                ancestors,
                file: captured,
                missing,
            },
        })
    }

    pub fn ensure(&self, expected: &Binding) -> Result<()> {
        if self.binding != *expected {
            return Err(Error::FileConflict);
        }
        Ok(())
    }

    pub fn existing(&self) -> Option<&File> {
        self.file.as_ref()
    }

    pub fn verify_replacement(&self) -> Result<()> {
        if let Some(expected) = &self.binding.file {
            let file = OpenOptions::new()
                .access_mode(FILE_READ_ATTRIBUTES)
                .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
                .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE)
                .open(&self.path)
                .map_err(|_| Error::FileConflict)?;
            if version(&file)? != *expected {
                return Err(Error::FileConflict);
            }
        }
        Ok(())
    }

    pub fn parent_changes(&self, root: &Path) -> Result<Vec<String>> {
        self.binding
            .missing
            .iter()
            .map(|name| {
                let relative = name.strip_prefix(root).map_err(|_| Error::FileScope)?;
                Ok(relative
                    .to_str()
                    .ok_or(Error::FileScope)?
                    .replace('\\', "/"))
            })
            .collect()
    }

    pub fn create_parents(&mut self) -> Result<()> {
        for (index, path) in self.binding.missing.iter().enumerate() {
            if let Err(error) = std::fs::create_dir(path) {
                return Err(if index == 0 {
                    error.into()
                } else {
                    Error::FileRecoveryRequired
                });
            }
            self.pins
                .pin_directory(path)
                .map_err(|_| Error::FileRecoveryRequired)?;
            unaliased(path).map_err(|_| Error::FileRecoveryRequired)?;
        }
        Ok(())
    }

    pub fn bytes(&self) -> Result<Vec<u8>> {
        self.bounded_bytes(MAX_FILE_BYTES)
    }

    pub fn bounded_bytes(&self, limit: usize) -> Result<Vec<u8>> {
        let file = self.existing().ok_or(Error::FileConflict)?;
        let expected = self.binding.file.as_ref().ok_or(Error::FileConflict)?;
        if expected.bytes > limit as u64 {
            return Err(Error::FileLimit);
        }
        let mut bytes = Vec::with_capacity(expected.bytes as usize);
        file.take(expected.bytes.saturating_add(1))
            .read_to_end(&mut bytes)?;
        if bytes.len() as u64 != expected.bytes || version(file)? != *expected {
            return Err(Error::FileConflict);
        }
        Ok(bytes)
    }
}
