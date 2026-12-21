use serde_json::Value;

use super::output::{End, Output, count, field, index};
use crate::{DecodeError, ModelEvent, ModelResponse, Usage};

#[derive(Default)]
pub(super) struct Chat {
    output: Output,
    refusal: bool,
}

fn usage(value: &Value) -> Result<Usage, DecodeError> {
    if !value.is_object() {
        return Err(DecodeError::InvalidMessage);
    }
    Ok(Usage {
        input_tokens: count(&value["prompt_tokens"])?,
        output_tokens: count(&value["completion_tokens"])?,
        total_tokens: count(&value["total_tokens"])?,
        cache_read_tokens: count(&value["prompt_tokens_details"]["cached_tokens"])?
            .or(count(&value["prompt_cache_hit_tokens"])?),
        cache_write_tokens: count(&value["prompt_tokens_details"]["cache_write_tokens"])?,
        reasoning_tokens: count(&value["completion_tokens_details"]["reasoning_tokens"])?,
    })
}

impl Chat {
    pub fn accept(
        &mut self,
        frame: &Value,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if !frame["id"].is_null() {
            self.output.identify(field(frame, "id")?, events)?;
        }
        if !frame["error"].is_null() {
            self.output.status = Some(End::Failure(
                frame["error"]["code"]
                    .as_str()
                    .unwrap_or("provider_error")
                    .into(),
            ));
            return Ok(());
        }
        let raw_usage = if frame["usage"].is_null() {
            &frame["x_groq"]["usage"]
        } else {
            &frame["usage"]
        };
        if !raw_usage.is_null() {
            self.output.usage = usage(raw_usage)?;
        }
        let choices = frame["choices"]
            .as_array()
            .ok_or(DecodeError::InvalidMessage)?;
        let choice = match choices.as_slice() {
            [] if !raw_usage.is_null() => return Ok(()),
            [choice] if count(&choice["index"])?.unwrap_or(0) == 0 => choice,
            _ => return Err(DecodeError::Identity),
        };
        if self.output.status.is_some() {
            return Err(DecodeError::Sequence);
        }
        let item = match (choice.get("message"), choice.get("delta")) {
            (Some(value), None) | (None, Some(value)) if value.is_object() => value,
            _ => return Err(DecodeError::InvalidMessage),
        };
        if !item["role"].is_null() && item["role"] != "assistant" {
            return Err(DecodeError::Identity);
        }
        match &item["content"] {
            Value::String(text) => self.output.text(text, events),
            Value::Array(parts) => {
                for part in parts {
                    match field(part, "type")? {
                        "text" | "output_text" => self.output.text(field(part, "text")?, events),
                        "refusal" => self.refusal = true,
                        _ => return Err(DecodeError::InvalidMessage),
                    }
                }
            }
            Value::Null => {}
            _ => return Err(DecodeError::InvalidMessage),
        }
        if !item["refusal"].is_null() {
            self.refusal = true;
        }
        if let Some(summary) = item["reasoning_summary"].as_str() {
            self.output.summary(summary, events);
        }
        if !item["function_call"].is_null() {
            return Err(DecodeError::ToolCall);
        }
        if !item["tool_calls"].is_null() {
            let calls = item["tool_calls"].as_array().ok_or(DecodeError::ToolCall)?;
            for (pos, entry) in calls.iter().enumerate() {
                let slot = if choice.get("message").is_some() {
                    pos as u64
                } else {
                    index(entry)?
                };
                if !entry["type"].is_null() && entry["type"] != "function" {
                    return Err(DecodeError::ToolCall);
                }
                let function = &entry["function"];
                let id = entry["id"].as_str();
                let name = function["name"].as_str();
                if !self.output.has_call(slot) {
                    self.output.start(
                        slot,
                        id.ok_or(DecodeError::ToolCall)?,
                        name.ok_or(DecodeError::ToolCall)?,
                        events,
                    )?;
                } else {
                    self.output.matches_call(slot, id, name)?;
                }
                if !function["arguments"].is_null() {
                    self.output
                        .append(slot, field(function, "arguments")?, events)?;
                }
            }
        }
        if !choice["finish_reason"].is_null() {
            let reason = field(choice, "finish_reason")?;
            self.output.status = Some(if self.refusal {
                End::Incomplete("refusal".into())
            } else {
                match reason {
                    "stop" => End::Text,
                    "tool_calls" => {
                        self.output.seal_batch(events)?;
                        End::Tools
                    }
                    _ => End::Incomplete(reason.into()),
                }
            });
        }
        Ok(())
    }

    pub fn finish(self) -> Result<ModelResponse, DecodeError> {
        self.output.finish()
    }
}
