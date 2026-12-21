//! Provider-independent model requests and output. Only a settled completion can propose tool invocations.
//! The runtime checks ownership, policy, schema and current grants before issuing any effect.

#![forbid(unsafe_code)]

mod profile;
mod request;

pub use profile::{CapabilitySource, ModelProfile, Protocol, WindowKind};
pub use request::{
    Content, ImageDetail, Message, ModelRequest, OutputFormat, Parameter, ToolChoice,
    ToolDefinition,
};

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

/// A preview of provider output. None of these events authorize dispatch, accounting or success.
/// The consumer stores the final response once under its own operation/attempt identity.
#[derive(Clone, PartialEq, Eq)]
pub enum ModelEvent {
    ResponseStarted { id: String },
    TextDelta(String),
    ReasoningSummaryDelta(String),
    ToolCallStarted { call_id: String, name: String },
    ToolArgumentsDelta { call_id: String, delta: String },
    ToolCallCompleted { call_id: String },
}

/// Observed counts only. Protocols with disjoint input and output categories may
/// combine the complete pair. Missing components are never estimated.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Usage {
    pub input_tokens: Option<u64>,
    pub output_tokens: Option<u64>,
    pub total_tokens: Option<u64>,
    pub cache_read_tokens: Option<u64>,
    pub cache_write_tokens: Option<u64>,
    pub reasoning_tokens: Option<u64>,
}

#[derive(Clone, PartialEq, Eq)]
pub struct ToolCall {
    pub call_id: String,
    pub name: String,
    pub arguments: Map<String, Value>,
}

/// Incomplete and failed responses preserve their provider's reason without any executable calls.
#[derive(Clone, PartialEq, Eq)]
pub enum Completion {
    Completed { tool_calls: Vec<ToolCall> },
    Incomplete { reason: Option<String> },
    Failed { code: Option<String> },
}

/// A model attempt's outcome. This may contain private output and deliberately has no Debug or Serialize.
#[derive(Clone, PartialEq, Eq)]
pub struct ModelResponse {
    pub response_id: Option<String>,
    pub text: String,
    pub reasoning_summary: String,
    pub usage: Usage,
    pub completion: Completion,
}

impl ModelResponse {
    /// These are untrusted proposals, never authorizations.
    pub fn tool_calls(&self) -> &[ToolCall] {
        match &self.completion {
            Completion::Completed { tool_calls } => tool_calls,
            Completion::Incomplete { .. } | Completion::Failed { .. } => &[],
        }
    }
}
