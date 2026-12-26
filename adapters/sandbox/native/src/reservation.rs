//! An opaque, sibling reservation for a runtime needed by an offline handoff.
//! Neither the file name nor its contents disclose a profile or select a path.
use crate::{Error, Result};
use sha2::{Digest, Sha256};
use std::path::Path;

pub struct RuntimeReservation {
    name: String,
    stamp: Vec<u8>,
}

impl RuntimeReservation {
    pub fn prefix(directory: &Path) -> Result<String> {
        let name = directory
            .file_name()
            .and_then(|value| value.to_str())
            .ok_or(Error::FileConflict)?;
        let slot = hex::encode(Sha256::digest(name.to_lowercase().as_bytes()));
        Ok(format!(".zeekagent-runtime-{slot}-"))
    }

    pub fn new(directory: &Path, binding: &str) -> Result<Self> {
        if binding.len() != 64
            || !binding
                .bytes()
                .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
        {
            return Err(Error::FileConflict);
        }
        let name = format!("{}{binding}.hold", Self::prefix(directory)?);
        let stamp = format!("zeekagent.runtime-reservation.v1\n{name}\n").into_bytes();
        Ok(Self { name, stamp })
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    pub fn stamp(&self) -> &[u8] {
        &self.stamp
    }
}

/// Advertise a handoff before inspecting an installation. The installer
/// advertises first too, so overlapping publication cannot pass both checks.
/// No lock is held by a running agent. Process exit drops the last handle.
#[cfg(windows)]
pub fn register_runtime() -> Result<std::os::windows::io::OwnedHandle> {
    use std::os::windows::io::{FromRawHandle, OwnedHandle};
    use windows_sys::Win32::{
        Foundation::{ERROR_FILE_NOT_FOUND, GetLastError},
        System::Threading::{CreateMutexW, OpenMutexW, SYNCHRONIZATION_SYNCHRONIZE},
    };
    use windows_sys::core::w;

    // SAFETY: default security, no ownership, and valid static UTF-16 names.
    let handle = unsafe {
        CreateMutexW(
            std::ptr::null(),
            0,
            w!("Global\\dev.zeekagent.studio.RegisteringRuntime.v1"),
        )
    };
    if handle.is_null() {
        return Err(Error::FileConflict);
    }
    // SAFETY: this non-null mutex handle belongs to the current process.
    let active = unsafe { OwnedHandle::from_raw_handle(handle) };
    // SAFETY: a non-inheritable handle is requested for a static name.
    let publisher = unsafe {
        OpenMutexW(
            SYNCHRONIZATION_SYNCHRONIZE,
            0,
            w!("Global\\dev.zeekagent.studio.ReplacingRuntime.v1"),
        )
    };
    if !publisher.is_null() {
        // SAFETY: close only our handle to the existing publisher.
        drop(unsafe { OwnedHandle::from_raw_handle(publisher) });
        return Err(Error::FileConflict);
    }
    // SAFETY: immediate thread-local error for the failed OpenMutexW.
    if unsafe { GetLastError() } != ERROR_FILE_NOT_FOUND {
        return Err(Error::FileConflict);
    }
    Ok(active)
}
