//! Publish or unlink an exact open file. Never delete by a path looked up after a failed rename.

mod archive;
pub use archive::RetiredCandidate;

use std::fs::{File, OpenOptions};
use std::io::{self, Write};
use std::mem::{offset_of, size_of};
use std::os::windows::ffi::OsStrExt;
use std::os::windows::fs::OpenOptionsExt;
use std::os::windows::io::AsRawHandle;
use std::path::Path;

use windows_sys::Wdk::Storage::FileSystem::{
    FILE_RENAME_POSIX_SEMANTICS, FILE_RENAME_REPLACE_IF_EXISTS,
};
use windows_sys::Win32::Foundation::{GENERIC_READ, GENERIC_WRITE};
use windows_sys::Win32::Storage::FileSystem::{
    DELETE, FILE_DISPOSITION_FLAG_DELETE, FILE_DISPOSITION_FLAG_POSIX_SEMANTICS,
    FILE_DISPOSITION_INFO_EX, FILE_FLAG_OPEN_REPARSE_POINT, FILE_RENAME_INFO,
    FileDispositionInfoEx, FileRenameInfoEx, SetFileInformationByHandle,
};

use super::paths::{Pins, WorkspaceIdentity, unique_file};
use crate::{Error, Result};

pub(super) fn remove(file: &File) -> Result<()> {
    let disposition = FILE_DISPOSITION_INFO_EX {
        Flags: FILE_DISPOSITION_FLAG_DELETE | FILE_DISPOSITION_FLAG_POSIX_SEMANTICS,
    };
    // SAFETY: our handle has DELETE permission on a validated file or directory. The kernel
    // receives the matching information class and size for this stack-allocated value.
    let removed = unsafe {
        SetFileInformationByHandle(
            file.as_raw_handle(),
            FileDispositionInfoEx,
            (&disposition as *const FILE_DISPOSITION_INFO_EX).cast(),
            size_of::<FILE_DISPOSITION_INFO_EX>() as u32,
        )
    };
    if removed == 0 {
        return Err(io::Error::last_os_error().into());
    }
    Ok(())
}

/// Offline handoff only. The service holds the old profile lock and has
/// durably retired the candidate. Never unlink a path after verifying it
/// through a different handle: a user's recovery plan could appear there.
pub fn remove_cutover_guard(root: &Path, identity: WorkspaceIdentity, binding: &str) -> Result<()> {
    if binding.len() != 64
        || !binding
            .bytes()
            .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
    {
        return Err(Error::FileConflict);
    }
    let expected = serde_json::to_vec(&serde_json::json!({
        "guard":"zeekagent.retired-writer.v1", "binding_sha256":binding
    }))
    .map_err(io::Error::other)?;
    remove_guard(root, identity, "restore.pending.json", &expected)
}

/// Only a typed, fixed-name handoff reservation may be released here.
pub fn remove_runtime_reservation(
    parent: &Path,
    identity: WorkspaceIdentity,
    reservation: &crate::RuntimeReservation,
) -> Result<()> {
    remove_guard(parent, identity, reservation.name(), reservation.stamp())
}

fn remove_guard(
    root: &Path,
    identity: WorkspaceIdentity,
    name: &str,
    expected: &[u8],
) -> Result<()> {
    use std::io::Read;
    let mut parents = Pins::default();
    let directory = parents.directory(root)?;
    if directory.identity.directory_id() != identity {
        return Err(Error::FileConflict);
    }
    let mut guard = OpenOptions::new()
        .access_mode(GENERIC_READ | DELETE)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .share_mode(0)
        .open(directory.path.join(name))?;
    unique_file(&guard)?;
    let mut actual = Vec::with_capacity(expected.len() + 1);
    (&mut guard)
        .take(expected.len() as u64 + 1)
        .read_to_end(&mut actual)?;
    if actual != expected {
        return Err(Error::FileConflict);
    }
    remove(&guard)
}

fn publish(file: &File, path: &Path, replace: bool) -> Result<()> {
    let target: Vec<u16> = path.as_os_str().encode_wide().collect();
    if target.is_empty() || target.len() >= 32767 || target.contains(&0) {
        return Err(Error::Invalid("Invalid publication path."));
    }
    let bytes = target.len() * size_of::<u16>();
    let size = size_of::<FILE_RENAME_INFO>() + bytes;
    let mut backing = vec![0usize; size.div_ceil(size_of::<usize>())];
    let info = backing.as_mut_ptr().cast::<FILE_RENAME_INFO>();
    // SAFETY: the backing store is pointer-aligned and holds the header, complete UTF-16
    // filename and terminator. FileNameLength excludes the terminator. Neither the input
    // handle nor the owned buffer is released before SetFileInformationByHandle returns.
    let renamed = unsafe {
        (*info).Anonymous.Flags = if replace {
            FILE_RENAME_REPLACE_IF_EXISTS | FILE_RENAME_POSIX_SEMANTICS
        } else {
            0
        };
        (*info).FileNameLength = bytes as u32;
        let name = info
            .byte_add(offset_of!(FILE_RENAME_INFO, FileName))
            .cast::<u16>();
        name.copy_from_nonoverlapping(target.as_ptr(), target.len());
        SetFileInformationByHandle(
            file.as_raw_handle(),
            FileRenameInfoEx,
            info.cast(),
            size as u32,
        )
    };
    if renamed == 0 {
        let error = io::Error::last_os_error();
        if error.kind() == io::ErrorKind::AlreadyExists {
            return Err(Error::FileConflict);
        }
        return Err(error.into());
    }
    Ok(())
}

/// Parents and the previous target stay pinned during the write and final name transfer.
/// Create-only writes never permit replacement. A failure to clean up a staged artifact
/// is an unresolved effect and must retain the operation's recovery protection.
pub(super) fn write(
    path: &Path,
    stage: &Path,
    bytes: &[u8],
    replace: bool,
    before_publish: impl FnOnce() -> Result<()>,
) -> Result<()> {
    let mut file = OpenOptions::new()
        .access_mode(GENERIC_READ | GENERIC_WRITE | DELETE)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .create_new(true)
        .write(true)
        .share_mode(0)
        .open(stage)?;
    let result = (|| {
        file.write_all(bytes)?;
        file.sync_all()?;
        unique_file(&file)?;
        before_publish()?;
        publish(&file, path, replace)
    })();
    if result.is_err() {
        remove(&file).map_err(|_| Error::FileRecoveryRequired)?;
    }
    result
}

#[cfg(test)]
#[test]
fn a_shared_retirement_marker_cannot_unlink_another_users_file() {
    use std::fs;

    let profile = tempfile::tempdir().unwrap();
    let owner = Pins::default()
        .directory(profile.path())
        .unwrap()
        .identity
        .directory_id();
    let binding = "9".repeat(64);
    let marker = profile.path().join("restore.pending.json");
    let other = profile.path().join("keep.json");
    let raw = serde_json::to_vec(&serde_json::json!({
        "guard":"zeekagent.retired-writer.v1", "binding_sha256":binding,
    }))
    .unwrap();
    fs::write(&other, &raw).unwrap();
    fs::hard_link(&other, &marker).unwrap();
    assert!(remove_cutover_guard(profile.path(), owner, &binding).is_err());
    assert_eq!(fs::read(marker).unwrap(), raw);
    assert_eq!(fs::read(other).unwrap(), raw);
}
