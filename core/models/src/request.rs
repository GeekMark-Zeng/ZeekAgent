//! A runtime constructs these from its authorized context view. There is no unrestricted
//! HTTP body, endpoint, credential, header, routing or transport option in a model request.

use serde_json::{Map, Value};

use crate::ToolCall;

/// Some SDKs silently insert a default for an omitted field. Keep the three wire states explicit.
#[derive(Default, Clone, PartialEq, Eq)]
pub enum Parameter<T> {
    #[default]
    Omitted,
    Null,
    Value(T),
}

#[derive(Clone, Copy, Default, PartialEq, Eq)]
pub enum ImageDetail {
    #[default]
    Auto,
    Low,
    High,
}

impl ImageDetail {
    pub fn explicit(self) -> Option<&'static str> {
        match self {
            Self::Auto => None,
            Self::Low => Some("low"),
            Self::High => Some("high"),
        }
    }
}

#[derive(Clone)]
pub enum Content {
    Text(String),
    /// Already acquired through the session's file or browser authorization boundary.
    Image {
        media_type: String,
        bytes: Vec<u8>,
        detail: ImageDetail,
    },
}

impl From<&str> for Content {
    fn from(text: &str) -> Self {
        Self::Text(text.to_owned())
    }
}

#[derive(Clone)]
pub enum Message {
    System(String),
    User(Vec<Content>),
    /// Runtime-generated projection only, separate from ordinary user messages.
    RuntimeContext(String),
    Assistant {
        text: String,
        calls: Vec<ToolCall>,
    },
    Tool {
        call_id: String,
        content: Vec<Content>,
        failed: bool,
    },
}

impl Message {
    pub fn user(text: impl Into<String>) -> Self {
        Message::User(vec![Content::Text(text.into())])
    }
}

#[derive(Clone)]
pub struct ToolDefinition {
    pub name: String,
    pub description: String,
    pub parameters: Map<String, Value>,
    pub strict: Parameter<bool>,
}

#[derive(Default, Clone)]
pub enum ToolChoice {
    #[default]
    Auto,
    None,
    Required,
    Named(String),
}

#[derive(Default, Clone)]
pub enum OutputFormat {
    #[default]
    Text,
    Json,
    Schema {
        name: String,
        schema: Map<String, Value>,
        strict: Parameter<bool>,
    },
}

#[derive(Default, Clone)]
pub struct ModelRequest {
    pub messages: Vec<Message>,
    pub tools: Vec<ToolDefinition>,
    pub tool_choice: ToolChoice,
    pub parallel_tool_calls: Parameter<bool>,
    pub output: OutputFormat,
    /// If absent, use the profile's declared maximum without applying a separate task budget.
    pub max_output_tokens: Option<u64>,
    /// Explicit retention takes precedence over automatic cache placement.
    pub prompt_cache_retention: Parameter<String>,
}

impl ModelRequest {
    pub fn chat(messages: Vec<Message>) -> Self {
        Self {
            messages,
            ..Self::default()
        }
    }
}
