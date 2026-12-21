//! Scope-bound credential envelopes and operating-system key storage.
//! The service owns authorization, revocation, credential versions and database epochs.
#![deny(unsafe_code)]

mod envelope;
#[cfg(windows)]
#[allow(unsafe_code)]
mod windows;

pub use envelope::{Identity, Kind, Master, Secret};

#[derive(Clone, Copy, Debug, PartialEq, Eq, thiserror::Error)]
pub enum Error {
    #[error("Invalid credential input.")]
    Invalid,
    #[error("A supported system keyring is unavailable.")]
    Keyring,
    #[error("The encrypted credential could not be verified.")]
    Unavailable,
    #[error("The configured environment variable is missing.")]
    EnvMissing,
}

pub type Result<T> = std::result::Result<T, Error>;

pub fn valid_variable(name: &str) -> bool {
    !name.is_empty()
        && name.bytes().enumerate().all(|(index, byte)| {
            byte.is_ascii_alphabetic() || byte == b'_' || (index != 0 && byte.is_ascii_digit())
        })
}

/// Resolve only the named environment reference, after the caller verifies scope and purpose.
pub fn environment(name: &str) -> Result<Secret> {
    if !valid_variable(name) {
        return Err(Error::Invalid);
    }
    let token = std::env::var(name).map_err(|_| Error::EnvMissing)?;
    Secret::new(serde_json::Value::String(token)).map_err(|_| Error::EnvMissing)
}

fn validate_key_id(name: &str, prefix: &str) -> Result<()> {
    if name.strip_prefix(prefix).is_some_and(|id| {
        id.len() == 32
            && id
                .bytes()
                .all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
    }) {
        Ok(())
    } else {
        Err(Error::Invalid)
    }
}

/// Each profile reserves a random id in durable storage before starting keyring I/O.
/// Calls are blocking. Run them on a blocking worker, outside the SQLite writer.
pub struct SystemVault;

impl SystemVault {
    pub fn new_key_id() -> String {
        zeekagent_domain::new_id("master_native")
    }

    /// For an uninitialized reservation with no existing ciphertext only.
    /// Idempotent after an interruption between key creation and DB commit.
    pub fn initialize(key_id: &str) -> Result<Master> {
        validate_key_id(key_id, "master_native_")?;
        #[cfg(windows)]
        return windows::initialize(key_id);
        #[cfg(not(windows))]
        Err(Error::Keyring)
    }

    /// Once initialized, a missing master key is never replaced.
    pub fn load(key_id: &str) -> Result<Master> {
        validate_key_id(key_id, "master_native_")?;
        #[cfg(windows)]
        return windows::load(key_id);
        #[cfg(not(windows))]
        Err(Error::Keyring)
    }

    /// Read-only migration for the master explicitly authorized by the source profile.
    pub fn load_legacy(key_id: &str) -> Result<Master> {
        validate_key_id(key_id, "master_")?;
        #[cfg(windows)]
        return windows::legacy(key_id);
        #[cfg(not(windows))]
        Err(Error::Keyring)
    }
}
