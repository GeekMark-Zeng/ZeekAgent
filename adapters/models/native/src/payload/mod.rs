//! Translate a validated request into a fresh wire body. No secret resolver is reachable here.

mod builders;
mod channels;
mod oci;
pub(crate) mod target;

use std::collections::BTreeSet;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde::Serialize;
use serde_json::{Value, json};
use url::Url;

use crate::binding::Result;
use crate::{
    Binding, ConfigError, Content, Message, ModelProfile, ModelRequest, OutputFormat, Parameter,
    Protocol, ToolChoice,
};

pub struct Payload {
    pub(crate) url: Url,
    pub(crate) body: Value,
    pub(crate) stream: bool,
}

impl Payload {
    pub fn endpoint(&self) -> &Url {
        &self.url
    }

    /// The caller already owns the model input. Do not put this body in logs or diagnostics.
    pub fn body(&self) -> &Value {
        &self.body
    }

    pub fn streaming(&self) -> bool {
        self.stream
    }
}

/// This is a request preview. Execution always rebuilds from a frozen binding and live authority.
pub fn prepare(binding: &Binding, request: &ModelRequest) -> Result<Payload> {
    encode(binding, request, &[])
}

pub(crate) fn encode(
    binding: &Binding,
    request: &ModelRequest,
    signatures: &[(&str, &str)],
) -> Result<Payload> {
    let profile = binding.model().ok_or(ConfigError::Profile)?;
    let route = binding.definition().route();
    validate(request, profile, route)?;
    let url = target::chat(binding)?;
    let body = builders::model(binding, profile, request, signatures)?;
    let stream = body["stream"].as_bool().unwrap_or(matches!(
        route.protocol,
        Protocol::GoogleGenai
            | Protocol::GoogleVertex
            | Protocol::AnthropicVertex
            | Protocol::BedrockConverse
            | Protocol::WatsonxChat
            | Protocol::OciChat
            | Protocol::OciDeployment
    ));
    Ok(Payload { url, body, stream })
}

fn tool_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 256
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-:".contains(&b))
}

fn validate(
    request: &ModelRequest,
    profile: &ModelProfile,
    route: crate::catalog::Route<'_>,
) -> Result<()> {
    let out = request
        .max_output_tokens
        .unwrap_or(profile.max_output_tokens);
    if request.messages.is_empty() || profile.input_capacity(out).is_none() {
        return Err(ConfigError::Profile);
    }
    let mut names = BTreeSet::new();
    if !request.tools.is_empty() && !profile.tool_calling {
        return Err(ConfigError::Capability);
    }
    for tool in &request.tools {
        if !tool_name(&tool.name)
            || !names.insert(&tool.name)
            || tool.parameters.get("type").and_then(Value::as_str) != Some("object")
        {
            return Err(ConfigError::Definition);
        }
    }
    match &request.tool_choice {
        ToolChoice::Required
            if route.protocol == Protocol::CohereChat && !request.tools.is_empty() => {}
        ToolChoice::Required | ToolChoice::Named(_)
            if !route.forced_tools || request.tools.is_empty() =>
        {
            return Err(ConfigError::Capability);
        }
        ToolChoice::Named(name) if !names.contains(name) => return Err(ConfigError::Definition),
        _ => {}
    }
    match &request.output {
        OutputFormat::Schema { name, .. }
            if !profile.structured_output
                || !route.accepts_explicit_schema()
                || !tool_name(name) =>
        {
            return Err(ConfigError::Capability);
        }
        OutputFormat::Json if !route.json_mode => return Err(ConfigError::Capability),
        _ => {}
    }
    if !matches!(
        route.protocol,
        Protocol::OpenaiChat | Protocol::OpenaiResponses
    ) && (!matches!(request.parallel_tool_calls, Parameter::Omitted)
        || !matches!(request.prompt_cache_retention, Parameter::Omitted))
    {
        return Err(ConfigError::Capability);
    }
    if !matches!(request.parallel_tool_calls, Parameter::Omitted) && request.tools.is_empty() {
        return Err(ConfigError::Definition);
    }
    let mut pending = BTreeSet::new();
    let mut issued = BTreeSet::new();
    for message in &request.messages {
        if !pending.is_empty() && !matches!(message, Message::Tool { .. }) {
            return Err(ConfigError::Definition);
        }
        let parts = match message {
            Message::Assistant { calls, .. } => {
                for call in calls {
                    if !tool_name(&call.name)
                        || !crate::streams::valid_id(&call.call_id)
                        || !issued.insert(&call.call_id)
                        || !pending.insert(&call.call_id)
                    {
                        return Err(ConfigError::Definition);
                    }
                }
                continue;
            }
            Message::Tool {
                call_id, content, ..
            } => {
                if !pending.remove(call_id) {
                    return Err(ConfigError::Definition);
                }
                content
            }
            Message::User(content) => content,
            _ => continue,
        };
        if parts.is_empty() {
            return Err(ConfigError::Definition);
        }
        for part in parts {
            if let Content::Image {
                media_type, bytes, ..
            } = part
                && (!profile.vision
                    || bytes.is_empty()
                    || !matches!(
                        media_type.as_str(),
                        "image/png" | "image/jpeg" | "image/webp" | "image/gif"
                    )
                    || !profile.image_media_types.is_empty()
                        && !profile.image_media_types.contains(media_type))
            {
                return Err(ConfigError::Capability);
            }
        }
    }
    if !pending.is_empty() {
        return Err(ConfigError::Definition);
    }
    Ok(())
}

fn set<T: Serialize>(object: &mut Value, name: &str, value: &Parameter<T>) {
    match value {
        Parameter::Omitted => {}
        Parameter::Null => object[name] = Value::Null,
        Parameter::Value(v) => object[name] = json!(v),
    }
}

fn image_url(media_type: &str, bytes: &[u8]) -> String {
    format!("data:{media_type};base64,{}", STANDARD.encode(bytes))
}

fn text(parts: &[Content]) -> Result<String> {
    let mut value = String::new();
    for part in parts {
        if let Content::Text(t) = part {
            value.push_str(t);
        } else {
            return Err(ConfigError::Capability);
        }
    }
    Ok(value)
}
