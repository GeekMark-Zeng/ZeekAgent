//! MCP configuration and protocol execution for authorized local connections.
//! Parsing a declaration or discovering a tool does not grant execution.
#![forbid(unsafe_code)]
pub mod container;
mod definition;
pub mod elicitation;
mod http;
pub mod oauth;
mod protocol;
pub use definition::{Definition, Servers, parse, reference, render};
pub use http::{PreparedHttp, references};
pub use protocol::{Channel, Pending, Session, accepts_arguments, model_schema, terminal};

pub const LIMIT: usize = 4 * 1024 * 1024;

pub fn digest(value: &serde_json::Value) -> Result<String> {
    use sha2::{Digest, Sha256};
    let mut canonical = value.clone();
    canonical.sort_all_objects();
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &canonical).map_err(|_| Error::Definition)?;
    Ok(format!("sha256:{}", hex::encode(hash.finalize())))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, thiserror::Error)]
pub enum Error {
    #[error("Invalid MCP server configuration.")]
    Definition,
    #[error("Invalid or inconsistent MCP message.")]
    Protocol,
    #[error("The MCP resource exceeded a declared safety limit.")]
    Limit,
    #[error("MCP access was denied or the approved binding changed.")]
    Authority,
    #[error("The MCP transport failed or was interrupted.")]
    Transport,
    #[error("The MCP request timed out.")]
    Timeout,
    #[error("The selected MCP transport cannot support this operation.")]
    Unsupported,
    #[error("The MCP tool catalog changed. Review the new definition.")]
    Catalog,
    #[error("The MCP request was rejected by the server.")]
    Rejected,
    #[error("The MCP authentication reference is not available.")]
    Credential,
}

pub type Result<T> = std::result::Result<T, Error>;
