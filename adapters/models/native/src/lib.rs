//! Native provider adapters. Decoders perform no network, storage or tool I/O.

#![forbid(unsafe_code)]

mod json;
mod responses;
mod sse;

pub use responses::ResponsesDecoder;
pub use sse::StreamLimits;
pub use zeekagent_model_api::{Completion, ModelEvent, ModelResponse, ToolCall, Usage};

/// Stable diagnostics. Do not include provider payloads, tool arguments, cookies or credentials.
#[derive(Debug, thiserror::Error, Clone, Copy, PartialEq, Eq)]
pub enum DecodeError {
    #[error("model stream exceeded its configured byte or event limit")]
    Limit,
    #[error("invalid model event encoding")]
    Encoding,
    #[error("invalid provider message")]
    InvalidMessage,
    #[error("unexpected or conflicting provider event")]
    Sequence,
    #[error("inconsistent response or output identity")]
    Identity,
    #[error("invalid or inconsistent function call")]
    ToolCall,
    #[error("unexpected completion state")]
    Status,
    #[error("stream ended before the final response was confirmed")]
    Interrupted,
}
