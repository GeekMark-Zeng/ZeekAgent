//! Authenticated browser transport for an owned Electron instance. The page,
//! renderer and model never receive the service's pairing key or host epoch.
#![forbid(unsafe_code)]

#[cfg(windows)]
mod application;
mod artifacts;
mod assets;
mod execution;
mod flow;
mod host;
mod receipts;
mod scenario;
#[cfg(windows)]
mod webkit;

pub use assets::{Capability, asset_digest, sdk_version, webkit_digest};
pub use execution::{Artifact, BrowserJournal, Entry, JournalResult, Prepared, Verification};
pub use host::{Control, Events, Host};
pub use scenario::{Scenario, Service};
use thiserror::Error;

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Debug, Clone, Copy, Eq, PartialEq, Error)]
pub enum Error {
    #[error("Desktop browser pairing is required.")]
    Pairing,
    #[error("This browser lease is unavailable.")]
    Denied,
    #[error("The browser control request is invalid.")]
    Invalid,
    #[error("The browser protocol or packaged assets do not match.")]
    Capability,
    #[error("This browser action cannot be admitted in the current state.")]
    Conflict,
    #[error("The browser host is unavailable. No new page was started.")]
    Unavailable,
    #[error("The browser receipt queue is at capacity.")]
    Busy,
    #[error("The browser operation requires reconciliation before continuing.")]
    Unknown,
}
