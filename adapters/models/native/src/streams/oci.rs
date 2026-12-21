use std::collections::BTreeMap;

use serde_json::Value;

use super::output::{End, Output, field};
use crate::{DecodeError, ModelEvent, ModelResponse, Usage};

#[derive(Default)]
pub(super) struct Oci {
    output: Output,
    calls: BTreeMap<String, u64>,
    usage: Option<Value>,
    inconsistent_usage: bool,
}

fn confirmed(usage: &Value) -> Option<Usage> {
    let input = usage["promptTokens"].as_u64()?;
    let output = usage["completionTokens"].as_u64()?;
    let total = usage["totalTokens"].as_u64()?;
    if input.checked_add(output)? != total {
        return None;
    }
    Some(Usage {
        input_tokens: Some(input),
        output_tokens: Some(output),
        total_tokens: Some(total),
        ..Usage::default()
    })
}

impl Oci {
    pub fn accept(
        &mut self,
        frame: &Value,
        attempt: &str,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if !frame.is_object()
            || !frame["error"].is_null()
            || !frame["refusal"].is_null()
            || !frame["incompleteDetails"].is_null()
            || frame.get("errorCode").is_some()
        {
            return Err(DecodeError::InvalidMessage);
        }
        if let Some(usage) = frame.get("usage").filter(|value| !value.is_null()) {
            if let Some(old) = &self.usage {
                self.inconsistent_usage |= old != usage;
            } else {
                self.usage = Some(usage.clone());
            }
        }
        if self.output.status.is_some() {
            if frame
                .as_object()
                .is_some_and(|v| v.len() == 1 && v.contains_key("usage"))
            {
                return Ok(());
            }
            return Err(DecodeError::Sequence);
        }
        let message = frame.get("message").unwrap_or(frame);
        if !message.is_object()
            || !message["refusal"].is_null()
            || message
                .get("role")
                .is_some_and(|role| role != "ASSISTANT" && role != "CHATBOT")
        {
            return Err(DecodeError::Identity);
        }
        if let Some(text) = message["text"].as_str() {
            self.output.text(text, events);
        }
        if let Some(parts) = message.get("content").filter(|v| !v.is_null()) {
            for part in parts.as_array().ok_or(DecodeError::InvalidMessage)? {
                match field(part, "type")? {
                    "TEXT" => self.output.text(field(part, "text")?, events),
                    "THINKING" | "REASONING" => (),
                    _ => return Err(DecodeError::InvalidMessage),
                }
            }
        }
        if let Some(calls) = message.get("toolCalls").filter(|v| !v.is_null()) {
            for call in calls.as_array().ok_or(DecodeError::ToolCall)? {
                if call.get("type").is_some_and(|v| v != "FUNCTION") {
                    return Err(DecodeError::ToolCall);
                }
                let slot = self.calls.len() as u64;
                let fallback = format!("call_{attempt}_{slot}");
                let id = match call.get("id") {
                    Some(id) => id.as_str().ok_or(DecodeError::ToolCall)?,
                    None if call["parameters"].is_object() => fallback.as_str(),
                    _ => return Err(DecodeError::ToolCall),
                };
                let index = if let Some(index) = self.calls.get(id) {
                    self.output
                        .matches_call(*index, Some(id), call["name"].as_str())?;
                    *index
                } else {
                    self.output.start(slot, id, field(call, "name")?, events)?;
                    self.calls.insert(id.to_owned(), slot);
                    slot
                };
                let args = match (call.get("arguments"), call.get("parameters")) {
                    (Some(Value::String(raw)), None) => raw.to_owned(),
                    (None, Some(value)) if value.is_object() => value.to_string(),
                    _ => return Err(DecodeError::ToolCall),
                };
                self.output.append(index, &args, events)?;
            }
        }
        if let Some(reason) = frame.get("finishReason").filter(|v| !v.is_null()) {
            self.output.status = Some(match reason.as_str().ok_or(DecodeError::Status)? {
                "STOP" | "COMPLETE" if self.calls.is_empty() => End::Text,
                "TOOL_CALLS" | "TOOL_CALL" | "COMPLETE" => {
                    self.output.seal_batch(events)?;
                    End::Tools
                }
                other => End::Incomplete(other.into()),
            });
        }
        Ok(())
    }

    pub fn finish(mut self) -> Result<ModelResponse, DecodeError> {
        if !self.inconsistent_usage {
            self.output.usage = self.usage.as_ref().and_then(confirmed).unwrap_or_default();
        }
        self.output.finish()
    }
}
