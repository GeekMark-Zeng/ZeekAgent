use crate::profile::reject;
use std::{collections::BTreeSet, io, ptr};
use windows_sys::Win32::{
    Foundation::{ERROR_NOT_FOUND, GetLastError},
    Security::Credentials::{CRED_TYPE_GENERIC, CredDeleteW, CredFree, CredReadW},
};

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}

// Look up a specific reservation. Never enumerate the vault or read CredentialBlob.
fn belongs(target: &str, id: &str) -> io::Result<bool> {
    let mut ptr = ptr::null_mut();
    let name = wide(target);
    let owner = wide(id);
    // SAFETY: the name is terminated. Only read the owner before freeing the record once.
    unsafe {
        if CredReadW(name.as_ptr(), CRED_TYPE_GENERIC, 0, &mut ptr) == 0 {
            if GetLastError() == ERROR_NOT_FOUND {
                return Ok(false);
            }
            return Err(reject("vault unavailable"));
        }
        if ptr.is_null() {
            return Err(reject("vault unavailable"));
        }
        let user = (*ptr).UserName;
        let matches = !user.is_null() && owner.iter().enumerate().all(|(i, c)| *user.add(i) == *c);
        CredFree(ptr.cast());
        Ok(matches)
    }
}

pub fn remove(ids: &BTreeSet<String>) -> io::Result<()> {
    for id in ids {
        let names = if id.starts_with("master_native_") {
            vec![format!("ZeekAgent.CoreService.Rust/{id}")]
        } else {
            vec![
                "ZeekAgent.CoreService".to_string(),
                format!("{id}@ZeekAgent.CoreService"),
            ]
        };
        for name in names {
            #[cfg(test)]
            let name = format!("ZeekAgent.CoreService.Tests.Maintenance.{name}");
            if belongs(&name, id)? {
                // SAFETY: exact generic target and owner checked immediately above.
                if unsafe { CredDeleteW(wide(&name).as_ptr(), CRED_TYPE_GENERIC, 0) } == 0 {
                    return Err(reject("vault cleanup"));
                }
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use windows_sys::Win32::Security::Credentials::{
        CRED_PERSIST_SESSION, CREDENTIALW, CredWriteW,
    };

    #[test]
    fn session_vault_only_clears_matching_owners() {
        let temp = tempfile::tempdir().unwrap();
        let id = format!(
            "master_native_{}",
            temp.path().file_name().unwrap().to_string_lossy()
        );
        let name =
            format!("ZeekAgent.CoreService.Tests.Maintenance.ZeekAgent.CoreService.Rust/{id}");
        let mut target = wide(&name);
        let mut owner = wide(&id);
        let mut ptr = ptr::null_mut();
        // SAFETY: use terminated strings, a unique test-only name and no credential payload.
        unsafe {
            assert_eq!(
                CredReadW(target.as_ptr(), CRED_TYPE_GENERIC, 0, &mut ptr),
                0
            );
            assert_eq!(GetLastError(), ERROR_NOT_FOUND);
            let entry = CREDENTIALW {
                Type: CRED_TYPE_GENERIC,
                Persist: CRED_PERSIST_SESSION,
                UserName: owner.as_mut_ptr(),
                TargetName: target.as_mut_ptr(),
                ..Default::default()
            };
            assert_ne!(CredWriteW(&entry, 0), 0, "Test session unavailable");
        }
        let matched = belongs(&name, &id);
        let unrelated = belongs(&name, "other");
        remove(&BTreeSet::from([id.clone()])).unwrap();
        assert!(matched.unwrap());
        assert!(!unrelated.unwrap());
        assert!(!belongs(&name, &id).unwrap());
    }
}
