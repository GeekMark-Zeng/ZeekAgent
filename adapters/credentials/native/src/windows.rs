//! The only unsafe boundary is WinCred. No enumeration, UI or plaintext fallback.
use std::{ptr, slice, sync::Mutex};

use fernet::Fernet;
use windows_sys::Win32::{
    Foundation::{ERROR_NOT_FOUND, GetLastError},
    Security::Credentials::{
        CRED_MAX_CREDENTIAL_BLOB_SIZE, CRED_PERSIST, CRED_PERSIST_LOCAL_MACHINE, CRED_TYPE_GENERIC,
        CREDENTIALW, CredFree, CredReadW, CredWriteW,
    },
};
use zeroize::Zeroizing;

use crate::{Error, Master, Result};

const LEGACY: &str = "ZeekAgent.CoreService";
const PREFIX: &str = "ZeekAgent.CoreService.Rust";
static INITIALIZING: Mutex<()> = Mutex::new(());

fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain([0]).collect()
}

struct Record(*mut CREDENTIALW);

impl Drop for Record {
    fn drop(&mut self) {
        // SAFETY: this is the unique owner of a successful CredReadW allocation.
        unsafe { CredFree(self.0.cast()) }
    }
}

enum Entry {
    Missing,
    OtherOwner,
    Key(Zeroizing<String>),
}

fn read(target: &str, username: &str) -> Result<Entry> {
    let mut raw = ptr::null_mut();
    let target = wide(target);
    // SAFETY: the target is terminated and remains alive for the entire call.
    if unsafe { CredReadW(target.as_ptr(), CRED_TYPE_GENERIC, 0, &mut raw) } == 0 {
        // SAFETY: no intervening API call or thread switch.
        return if unsafe { GetLastError() } == ERROR_NOT_FOUND {
            Ok(Entry::Missing)
        } else {
            Err(Error::Keyring)
        };
    }
    if raw.is_null() {
        return Err(Error::Keyring);
    }
    let record = Record(raw);
    // SAFETY: CredReadW returned a non-null credential owned by record until scope exit.
    let credential = unsafe { &*record.0 };
    if credential.UserName.is_null() {
        return Ok(Entry::OtherOwner);
    }
    for (index, expected) in username.encode_utf16().chain([0]).enumerate() {
        // SAFETY: UserName is NUL-terminated. Stop on the first mismatch or terminator.
        if unsafe { *credential.UserName.add(index) } != expected {
            return Ok(Entry::OtherOwner);
        }
    }
    let size = credential.CredentialBlobSize;
    if credential.CredentialBlob.is_null() || size == 0 || size > CRED_MAX_CREDENTIAL_BLOB_SIZE {
        return Err(Error::Keyring);
    }
    // SAFETY: the read-only slice is confined to the byte extent documented by CredReadW.
    let bytes = unsafe { slice::from_raw_parts(credential.CredentialBlob, size as usize) };
    // Python's Windows keyring stores ASCII Fernet keys as UTF-16LE. An older
    // installation may have used a single byte per character.
    let key = if bytes.len() == 88
        && bytes
            .as_chunks::<2>()
            .0
            .iter()
            .all(|pair| pair[1] == 0 && pair[0].is_ascii())
    {
        bytes.iter().step_by(2).map(|b| char::from(*b)).collect()
    } else if bytes.len() == 44 && bytes.is_ascii() {
        std::str::from_utf8(bytes)
            .map_err(|_| Error::Keyring)?
            .to_owned()
    } else {
        return Err(Error::Keyring);
    };
    Ok(Entry::Key(Zeroizing::new(key)))
}

fn write(target: &str, username: &str, value: &str, persist: CRED_PERSIST) -> Result<()> {
    let mut target = wide(target);
    let mut username = wide(username);
    let mut blob = Zeroizing::new(value.encode_utf16().collect::<Vec<_>>());
    let credential = CREDENTIALW {
        Type: CRED_TYPE_GENERIC,
        TargetName: target.as_mut_ptr(),
        UserName: username.as_mut_ptr(),
        CredentialBlob: blob.as_mut_ptr().cast(),
        CredentialBlobSize: u32::try_from(blob.len() * 2).map_err(|_| Error::Keyring)?,
        Persist: persist,
        ..Default::default()
    };
    // SAFETY: both strings are NUL-terminated. The non-terminated blob length is
    // in bytes and all three buffers remain alive through this synchronous call.
    if unsafe { CredWriteW(&credential, 0) } == 0 {
        return Err(Error::Keyring);
    }
    Ok(())
}

fn get_or_create(target: &str, username: &str, persist: CRED_PERSIST) -> Result<Master> {
    let _lock = INITIALIZING.lock().map_err(|_| Error::Keyring)?;
    match read(target, username)? {
        Entry::Key(key) => return Master::from_encoded(&key),
        Entry::OtherOwner => return Err(Error::Keyring),
        Entry::Missing => (),
    }
    let generated = Zeroizing::new(Fernet::generate_key());
    write(target, username, &generated, persist)?;
    match read(target, username)? {
        Entry::Key(key) if key == generated => Master::from_encoded(&key),
        _ => Err(Error::Keyring),
    }
}

pub fn initialize(id: &str) -> Result<Master> {
    get_or_create(&format!("{PREFIX}/{id}"), id, CRED_PERSIST_LOCAL_MACHINE)
}

pub fn load(id: &str) -> Result<Master> {
    match read(&format!("{PREFIX}/{id}"), id)? {
        Entry::Key(key) => Master::from_encoded(&key),
        _ => Err(Error::Keyring),
    }
}

fn read_legacy(service: &str, id: &str) -> Result<Master> {
    match read(service, id)? {
        Entry::Key(key) => Master::from_encoded(&key),
        _ => match read(&format!("{id}@{service}"), id)? {
            Entry::Key(key) => Master::from_encoded(&key),
            _ => Err(Error::Keyring),
        },
    }
}

pub fn legacy(id: &str) -> Result<Master> {
    read_legacy(LEGACY, id)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Identity, Kind, Secret};
    use windows_sys::Win32::Security::Credentials::{CRED_PERSIST_SESSION, CredDeleteW};

    struct TestTarget(String, String);

    impl TestTarget {
        fn new(target: String, username: &str) -> Self {
            assert!(target.contains("ZeekAgent.CoreService.Tests."));
            assert!(matches!(read(&target, username), Ok(Entry::Missing)));
            Self(target, username.to_string())
        }

        fn key(&self) -> Master {
            get_or_create(&self.0, &self.1, CRED_PERSIST_SESSION).expect("private test session")
        }
    }

    impl Drop for TestTarget {
        fn drop(&mut self) {
            if matches!(read(&self.0, &self.1), Ok(Entry::Key(_))) {
                let target = wide(&self.0);
                // SAFETY: the unique target was absent at test start. Its test-only
                // owner was verified above and the buffer lives throughout this call.
                let deleted = unsafe { CredDeleteW(target.as_ptr(), CRED_TYPE_GENERIC, 0) };
                assert_ne!(deleted, 0);
            }
        }
    }

    #[test]
    fn keyring_resumes_its_own_pending_reservation_and_never_overwrites_another_owner() {
        let test = TestTarget::new(
            format!("ZeekAgent.CoreService.Tests.{}", uuid::Uuid::new_v4()),
            "owner",
        );
        let identity = Identity {
            credential_id: "test",
            workspace_id: None,
            kind: Kind::ProviderApiKey,
        };
        let secret = Secret::new("synthetic".into()).unwrap();
        let sealed = test.key().seal(identity, &secret).unwrap();
        assert!(get_or_create(&test.0, "other", CRED_PERSIST_SESSION).is_err());
        assert_eq!(
            test.key().open(identity, 1, &sealed).unwrap().expose(),
            "synthetic"
        );
    }

    #[test]
    fn historical_keyring_resolves_only_matching_compound_targets() {
        let service = TestTarget::new(
            format!("ZeekAgent.CoreService.Tests.{}", uuid::Uuid::new_v4()),
            "primary",
        );
        let other = TestTarget::new(format!("other@{}", service.0), "other");
        let identity = Identity {
            credential_id: "test",
            workspace_id: None,
            kind: Kind::ProviderApiKey,
        };
        let secret = Secret::new("synthetic".into()).unwrap();
        let sealed = other.key().seal(identity, &secret).unwrap();
        let _primary = service.key();
        assert!(read_legacy(&service.0, "missing").is_err());
        assert!(
            read_legacy(&service.0, "primary")
                .unwrap()
                .open(identity, 1, &sealed)
                .is_err()
        );
        assert_eq!(
            read_legacy(&service.0, "other")
                .unwrap()
                .open(identity, 1, &sealed)
                .unwrap()
                .expose(),
            "synthetic"
        );
    }
}
