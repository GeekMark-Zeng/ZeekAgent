//! Environment defaults are a standalone CLI feature. Owned services receive
//! the exact address, data root, and pairing supplied by their supervisor.
use clap::Parser;
use std::{env, path::PathBuf};
use zeekagent_api::DocumentLimits;
use zeekagent_storage::{Error, Result, settings::LaunchPolicy};

#[derive(Parser)]
#[command(
    version,
    about = "Run an isolated native ZeekAgent core service on loopback"
)]
pub(super) struct Options {
    #[arg(long)]
    pub(super) host: Option<String>,
    #[arg(long)]
    pub(super) port: Option<u16>,
    /// A separate absolute native directory. No startup migration is performed.
    #[arg(long)]
    pub(super) data_dir: Option<PathBuf>,
    #[arg(long = "allowed-origin")]
    pub(super) origins: Vec<String>,
    #[arg(long, hide = true)]
    pub(super) nonce: Option<String>,
    /// Open a verified, inactive import for read-only review, without workers.
    #[arg(long, requires="data_dir", conflicts_with_all=["host","origins","surface","nonce","measure"])]
    pub(super) review_sha256: Option<String>,
    /// Print the registered operation inventory without opening a profile.
    #[arg(long)]
    pub(super) surface: bool,
    /// Enable aggregate timing samples over a paired test supervisor pipe.
    #[arg(long, hide = true, requires = "nonce")]
    pub(super) measure: bool,
}

fn read(name: &str) -> Result<Option<String>> {
    env::var_os(name)
        .map(|raw| raw.into_string().map_err(|_| invalid()))
        .transpose()
}
fn invalid() -> Error {
    Error::invalid("Invalid launch settings. Check profile, host, port, limits and origins.")
}
fn number<T: std::str::FromStr>(name: &str, fallback: T) -> Result<T> {
    match read(name)? {
        Some(value) => value.parse().map_err(|_| invalid()),
        None => Ok(fallback),
    }
}

impl Options {
    pub(super) fn configure(&mut self) -> Result<DocumentLimits> {
        let mut limits = DocumentLimits::default();
        if self.nonce.is_some() {
            if self.data_dir.is_none()
                || self.host.as_deref().is_some_and(|host| host != "127.0.0.1")
                || self.port != Some(0)
                || !self.origins.is_empty()
            {
                return Err(invalid());
            }
            return Ok(limits);
        }
        if self.data_dir.is_none() {
            self.data_dir = env::var_os("ZEEK_DATA_DIR")
                .map(PathBuf::from)
                .or_else(|| env::home_dir().map(|p| p.join(".zeek")));
        }
        if self
            .data_dir
            .as_deref()
            .is_none_or(|p| p.as_os_str().is_empty())
        {
            return Err(invalid());
        }
        if self.host.is_none() {
            self.host = read("ZEEK_HOST")?;
        }
        if self.port.is_none() {
            let port = number("ZEEK_PORT", 8765u16)?;
            if port == 0 {
                return Err(invalid());
            }
            self.port = Some(port);
        }
        if self.origins.is_empty()
            && let Some(raw) = read("ZEEK_ALLOWED_ORIGINS")?
        {
            self.origins = serde_json::from_str(&raw).map_err(|_| invalid())?;
        }
        limits.max_depth = number("ZEEK_MAX_DOCUMENT_DEPTH", limits.max_depth)?;
        limits.max_items = number("ZEEK_MAX_DOCUMENT_ITEMS", limits.max_items)?;
        LaunchPolicy {
            user_home: env::var_os("ZEEK_USER_HOME").map(PathBuf::from),
            fallback_model: read("ZEEK_DEFAULT_MODEL")?,
            disabled: read("ZEEK_HARNESS_DISABLED")?
                .unwrap_or_default()
                .split(',')
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(str::to_owned)
                .collect(),
        }
        .install()?;
        Ok(limits)
    }
}
