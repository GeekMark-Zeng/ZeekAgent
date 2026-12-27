//! Pin every directory on the way to a policy target. A text prefix and a late
//! canonicalize alone cannot rule out replacement between admission and execution.

use std::ffi::OsStr;
use std::fs::{File, OpenOptions};
use std::io;
use std::os::windows::fs::OpenOptionsExt;
use std::os::windows::io::AsRawHandle;
use std::path::{Component, Path, PathBuf, Prefix};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use windows_sys::Win32::Storage::FileSystem::{
    BY_HANDLE_FILE_INFORMATION, FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT,
    FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, FILE_READ_ATTRIBUTES,
    FILE_SHARE_READ, FILE_SHARE_WRITE, FILE_TRAVERSE, GetFileInformationByHandle,
};

use crate::{Error, Result};

#[derive(Debug, Clone, Eq, PartialEq, Serialize)]
pub(super) struct Identity {
    volume: u32,
    index: u64,
    created: u64,
}

/// Persisted workspace identity shared with the current-26 directory catalogue.
#[derive(Debug, Clone, Copy, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WorkspaceIdentity {
    pub device: u64,
    pub inode: u64,
}

impl Identity {
    pub fn directory_id(&self) -> WorkspaceIdentity {
        WorkspaceIdentity {
            device: self.volume as u64,
            inode: self.index,
        }
    }
}

#[derive(Debug, Clone, Eq, PartialEq, Serialize)]
pub(super) struct Target {
    pub path: PathBuf,
    pub identity: Identity,
}

#[derive(Default)]
pub(super) struct Pins(Vec<File>);

fn safe_name(name: &OsStr) -> Result<&str> {
    let Some(name) = name.to_str() else {
        return Err(Error::Invalid("A target must have a Unicode path."));
    };
    let base = name
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end()
        .to_ascii_uppercase();
    let numbered_device = base
        .strip_prefix("COM")
        .or_else(|| base.strip_prefix("LPT"))
        .is_some_and(|rest| {
            matches!(
                rest,
                "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "¹" | "²" | "³"
            )
        });
    if name.ends_with([' ', '.'])
        || name
            .chars()
            .any(|ch| ch.is_control() || r#"<>:"/\|?*"#.contains(ch))
        || numbered_device
        || matches!(
            base.as_str(),
            "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
        )
    {
        return Err(Error::Invalid(
            "The path includes an ambiguous Windows component.",
        ));
    }
    Ok(name)
}

/// Normalize paths before presenting them to PSEC or a child command line. No UNC/device
/// access, ADS lookup, lexical parent traversal or drive-relative interpretation is allowed.
pub(super) fn absolute(path: &Path) -> Result<PathBuf> {
    let mut components = path.components();
    let Some(Component::Prefix(prefix)) = components.next() else {
        return Err(Error::Invalid("An absolute local path is required."));
    };
    let (Prefix::Disk(letter) | Prefix::VerbatimDisk(letter)) = prefix.kind() else {
        return Err(Error::Invalid(
            "A local drive is required for native isolation.",
        ));
    };
    if components.next() != Some(Component::RootDir) {
        return Err(Error::Invalid("Drive-relative paths are prohibited."));
    }
    let mut result = PathBuf::from(format!("{}:\\", char::from(letter.to_ascii_uppercase())));
    for component in components {
        match component {
            Component::Normal(part) => result.push(safe_name(part)?),
            Component::CurDir => (),
            _ => {
                return Err(Error::Invalid(
                    "A local target cannot contain parent traversal.",
                ));
            }
        }
    }
    if result.parent().is_none() {
        return Err(Error::Invalid(
            "A drive root cannot be an isolation target.",
        ));
    }
    Ok(result)
}

pub(super) fn inside(root: &Path, relative: &Path) -> Result<PathBuf> {
    if relative
        .components()
        .any(|p| !matches!(p, Component::Normal(_) | Component::CurDir))
    {
        return Err(Error::Invalid("Expected a workspace-relative target."));
    }
    absolute(&root.join(relative))
}

fn information(file: &File) -> Result<BY_HANDLE_FILE_INFORMATION> {
    let mut info = BY_HANDLE_FILE_INFORMATION::default();
    // SAFETY: the borrowed, opened handle stays valid and the output is the declared Win32 type.
    if unsafe { GetFileInformationByHandle(file.as_raw_handle(), &mut info) } == 0 {
        return Err(io::Error::last_os_error().into());
    }
    Ok(info)
}

pub(super) fn identity(file: &File, directory: bool) -> Result<Identity> {
    let info = information(file)?;
    if (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0
        || (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY != 0) != directory
    {
        return Err(Error::Invalid("Unexpected target type or reparse point."));
    }
    let index = (u64::from(info.nFileIndexHigh) << 32) | u64::from(info.nFileIndexLow);
    if index == 0 {
        return Err(Error::Invalid("Missing Windows file identity."));
    }
    Ok(Identity {
        volume: info.dwVolumeSerialNumber,
        index,
        created: (u64::from(info.ftCreationTime.dwHighDateTime) << 32)
            | u64::from(info.ftCreationTime.dwLowDateTime),
    })
}

pub(super) fn unique_file(file: &File) -> Result<Identity> {
    let id = identity(file, false)?;
    if information(file)?.nNumberOfLinks != 1 {
        return Err(Error::Invalid(
            "Shared files cannot be treated as private workspace input.",
        ));
    }
    Ok(id)
}

/// Only for registered runtime assets below an already-pinned directory.
pub(super) fn private_asset(path: &Path) -> Result<File> {
    let file = OpenOptions::new()
        .read(true)
        .share_mode(FILE_SHARE_READ)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .open(path)?;
    unique_file(&file)?;
    Ok(file)
}

impl Pins {
    pub fn directory(&mut self, path: &Path) -> Result<Target> {
        let path = absolute(path)?;
        let mut chain: Vec<_> = path.ancestors().filter(|p| p.parent().is_some()).collect();
        let mut leaf = None;
        while let Some(directory) = chain.pop() {
            leaf = Some(self.pin_directory(directory)?);
        }
        let canonical = absolute(&path.canonicalize()?)?;
        Ok(Target {
            path: canonical,
            identity: leaf.ok_or(Error::Invalid("Missing directory."))?,
        })
    }

    /// Called only after all ancestors have already been opened and pinned.
    pub fn pin_directory(&mut self, path: &Path) -> Result<Identity> {
        // Attribute-only handles do not participate in delete sharing. Include
        // traversal so a concurrent rename cannot exchange a checked ancestor.
        // Renaming a child into this directory needs FILE_ADD_FILE. Share
        // directory writes only, never deletion of the pinned directory.
        let file = OpenOptions::new()
            .access_mode(FILE_READ_ATTRIBUTES | FILE_TRAVERSE)
            .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS)
            .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE)
            .open(path)?;
        let result = identity(&file, true)?;
        self.0.push(file);
        Ok(result)
    }

    pub fn executable(&mut self, path: &Path) -> Result<(Target, [u8; 32])> {
        self.verified_executable(path, None)
    }

    pub(super) fn verified_executable(
        &mut self,
        path: &Path,
        expected: Option<[u8; 32]>,
    ) -> Result<(Target, [u8; 32])> {
        let path = absolute(path)?;
        if !path
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("exe"))
        {
            return Err(Error::Invalid("A native executable is required."));
        }
        self.pin_image(path, expected)
    }

    pub fn library(&mut self, path: &Path) -> Result<(Target, [u8; 32])> {
        let path = absolute(path)?;
        if path.extension() != Some(OsStr::new("dll")) {
            return Err(Error::Invalid("A native library is required."));
        }
        self.pin_image(path, None)
    }

    fn pin_image(
        &mut self,
        path: PathBuf,
        expected: Option<[u8; 32]>,
    ) -> Result<(Target, [u8; 32])> {
        self.directory(
            path.parent()
                .ok_or(Error::Invalid("Missing executable parent."))?,
        )?;
        let (target, sha256) = self.pin_file(&path, expected.is_some())?;
        if expected.is_some_and(|pin| pin != sha256) {
            return Err(Error::Unsupported);
        }
        Ok((target, sha256))
    }

    /// The caller holds the complete chain of parent directories.
    pub(super) fn pin_file(&mut self, path: &Path, unique: bool) -> Result<(Target, [u8; 32])> {
        let mut image = OpenOptions::new()
            .read(true)
            .share_mode(FILE_SHARE_READ)
            .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
            .open(path)?;
        let target = Target {
            path: absolute(&path.canonicalize()?)?,
            identity: if unique {
                unique_file(&image)?
            } else {
                identity(&image, false)?
            },
        };
        let mut hash = Sha256::new();
        io::copy(&mut image, &mut hash)?;
        let sha256 = hash.finalize().into();
        self.0.push(image);
        Ok((target, sha256))
    }
}
