//! Shared local container engine. Project commands and MCP use separate
//! admission policies on top of this single, non-networked engine driver.
#![forbid(unsafe_code)]
mod container;
pub use container::*;
use std::{net::IpAddr, pin::Pin};

const LIMIT: usize = 4 * 1024 * 1024;
pub type Result<T> = std::result::Result<T, Error>;
pub type Pending<'a, T> = Pin<Box<dyn Future<Output = Result<T>> + Send + 'a>>;

#[derive(Debug, Clone, Copy, PartialEq, Eq, thiserror::Error)]
pub enum Error {
    #[error("Invalid container configuration.")]
    Definition,
    #[error("Invalid container protocol message.")]
    Protocol,
    #[error("Container limit exceeded.")]
    Limit,
    #[error("The execution grant or container identity changed.")]
    Authority,
    #[error("The container transport failed.")]
    Transport,
    #[error("The container operation timed out.")]
    Timeout,
    #[error("The configured engine or image is not available.")]
    Unsupported,
}

pub fn canonical_host(value: &str) -> Result<String> {
    if let Ok(ip) = value.parse::<IpAddr>() {
        return Ok(ip.to_string());
    }
    let name = value.trim_end_matches('.');
    let url::Host::Domain(domain) = url::Host::parse(name).map_err(|_| Error::Definition)? else {
        return Err(Error::Definition);
    };
    if domain.len() > 253
        || domain.split('.').any(|segment| {
            segment.is_empty()
                || segment.len() > 63
                || segment.starts_with('-')
                || segment.ends_with('-')
                || segment
                    .bytes()
                    .any(|b| !b.is_ascii_alphanumeric() && b != b'-')
        })
    {
        return Err(Error::Definition);
    }
    Ok(domain)
}
