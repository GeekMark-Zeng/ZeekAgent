use std::collections::BTreeMap;

use serde_json::Value;

use super::output::{End, Output, count, field, index};
use crate::{DecodeError, ModelEvent, ModelResponse, Usage};

#[derive(Default)]
pub(super) struct Cohere {
    output: Output,
    started: bool,
}

impl Cohere {
    pub fn accept(
        &mut self,
        frame: &Value,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if self.output.status.is_some() {
            return Err(DecodeError::Sequence);
        }
        let delta = &frame["delta"];
        let message = &delta["message"];
        match field(frame, "type")? {
            "error" => self.output.status = Some(End::Failure("provider_error".into())),
            "message-start" if !self.started => {
                self.output.identify(field(frame, "id")?, events)?;
                self.started = true;
            }
            _ if !self.started => return Err(DecodeError::Sequence),
            "content-delta" => self
                .output
                .text(field(&message["content"], "text")?, events),
            "tool-call-start" | "tool-call-delta" => {
                let slot = index(frame)?;
                let call = &message["tool_calls"];
                let function = &call["function"];
                if frame["type"] == "tool-call-start" {
                    if call["type"] != "function" {
                        return Err(DecodeError::ToolCall);
                    }
                    self.output.start(
                        slot,
                        field(call, "id")?,
                        field(function, "name")?,
                        events,
                    )?;
                } else {
                    self.output.matches_call(
                        slot,
                        call["id"].as_str(),
                        function["name"].as_str(),
                    )?;
                }
                if !function["arguments"].is_null() {
                    self.output
                        .append(slot, field(function, "arguments")?, events)?;
                }
            }
            "tool-call-end" => self.output.seal(index(frame)?, false, events)?,
            "message-end" => {
                let tokens = &delta["usage"]["tokens"];
                if let (Ok(Some(input)), Ok(Some(output))) = (
                    whole(&tokens["input_tokens"]),
                    whole(&tokens["output_tokens"]),
                ) && let Some(total) = input.checked_add(output)
                {
                    self.output.usage.input_tokens = Some(input);
                    self.output.usage.output_tokens = Some(output);
                    self.output.usage.total_tokens = Some(total);
                }
                let reason = field(delta, "finish_reason")?;
                self.output.status = Some(if reason == "ERROR" || !delta["error"].is_null() {
                    End::Failure("provider_error".into())
                } else {
                    match reason {
                        "COMPLETE" => End::Text,
                        "TOOL_CALL" => End::Tools,
                        _ => End::Incomplete(reason.into()),
                    }
                });
            }
            "content-start" | "content-end" | "citation-start" | "citation-end"
            | "tool-plan-delta" => {}
            _ => return Err(DecodeError::InvalidMessage),
        }
        Ok(())
    }

    pub fn finish(self) -> Result<ModelResponse, DecodeError> {
        self.output.finish()
    }
}

// Cohere accepts integral token counts encoded as floating-point values.
fn whole(value: &Value) -> Result<Option<u64>, DecodeError> {
    if value.is_null() || value.is_u64() {
        return count(value);
    }
    value
        .as_f64()
        .filter(|n| *n >= 0.0 && *n < (1u64 << 53) as f64 && n.fract() == 0.0)
        .map(|n| Some(n as u64))
        .ok_or(DecodeError::InvalidMessage)
}

#[derive(Default)]
pub(super) struct Gemini {
    output: Output,
    next_call: u64,
    pub signatures: BTreeMap<String, String>,
}

impl Gemini {
    fn usage(value: &Value) -> Result<Usage, DecodeError> {
        let input = count(&value["promptTokenCount"])?;
        let candidates = count(&value["candidatesTokenCount"])?;
        let thoughts = count(&value["thoughtsTokenCount"])?;
        let total = count(&value["totalTokenCount"])?;
        let (Some(input), Some(candidates), Some(total)) = (input, candidates, total) else {
            return Ok(Usage::default());
        };
        // Prompt tokens already include cache hits. Candidate tokens exclude thoughts.
        let output = candidates
            .checked_add(thoughts.unwrap_or_default())
            .ok_or(DecodeError::InvalidMessage)?;
        if input
            .checked_add(output)
            .ok_or(DecodeError::InvalidMessage)?
            != total
        {
            return Ok(Usage::default());
        }
        Ok(Usage {
            input_tokens: Some(input),
            output_tokens: Some(output),
            total_tokens: Some(total),
            cache_read_tokens: value["cachedContentTokenCount"].as_u64(),
            cache_write_tokens: None,
            reasoning_tokens: thoughts,
        })
    }

    pub fn accept(
        &mut self,
        frame: &Value,
        attempt: &str,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if !frame["error"].is_null() {
            self.output.status = Some(End::Failure("provider_error".into()));
            return Ok(());
        }
        if let Some(id) = frame["responseId"].as_str() {
            self.output.identify(id, events)?;
        }
        if let Some(block) = frame["promptFeedback"]["blockReason"].as_str() {
            self.output.status = Some(End::Incomplete(block.into()));
            return Ok(());
        }
        let usage = &frame["usageMetadata"];
        if !usage.is_null() {
            // Each snapshot replaces the previous one, including optional details.
            self.output.usage = Self::usage(usage)?;
            if frame["candidates"].is_null()
                || frame["candidates"].as_array().is_some_and(Vec::is_empty)
            {
                return Ok(());
            }
        }
        if self.output.status.is_some() {
            return Err(DecodeError::Sequence);
        }
        let [candidate] = frame["candidates"]
            .as_array()
            .ok_or(DecodeError::InvalidMessage)?
            .as_slice()
        else {
            return Err(DecodeError::Identity);
        };
        if count(&candidate["index"])?.unwrap_or(0) != 0 {
            return Err(DecodeError::Identity);
        }
        let role = &candidate["content"]["role"];
        if !role.is_null() && role != "model" {
            return Err(DecodeError::Identity);
        }
        if let Some(parts) = candidate["content"]["parts"].as_array() {
            for part in parts {
                if let Some(text) = part["text"].as_str() {
                    if part["thought"] != true {
                        self.output.text(text, events);
                    }
                    continue;
                }
                let call = &part["functionCall"];
                if call.is_null() || part["thought"] == true {
                    return Err(DecodeError::InvalidMessage);
                }
                let slot = self.next_call;
                let generated = format!("call_{attempt}_{slot}");
                let id = call["id"].as_str().unwrap_or(&generated);
                let args = &call["args"];
                let empty = serde_json::json!({});
                self.output.complete_call(
                    slot,
                    id,
                    field(call, "name")?,
                    if args.is_null() { &empty } else { args },
                    events,
                )?;
                if let Some(signature) = part["thoughtSignature"].as_str() {
                    self.signatures.insert(id.into(), signature.into());
                }
                self.next_call += 1;
            }
        }
        if let Some(reason) = candidate["finishReason"].as_str() {
            self.output.status = Some(match reason {
                "STOP" if self.output.has_calls() => End::Tools,
                "STOP" => End::Text,
                _ => End::Incomplete(reason.into()),
            });
        }
        Ok(())
    }

    pub fn finish(self) -> Result<ModelResponse, DecodeError> {
        self.output.finish()
    }
}

#[derive(Default)]
pub(super) struct Ollama {
    output: Output,
    next_call: u64,
}

impl Ollama {
    pub fn accept(
        &mut self,
        frame: &Value,
        attempt: &str,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if self.output.status.is_some() {
            return Err(DecodeError::Sequence);
        }
        if !frame["error"].is_null() {
            self.output.status = Some(End::Failure("provider_error".into()));
            return Ok(());
        }
        let msg = &frame["message"];
        if msg["role"] != "assistant" {
            return Err(DecodeError::Identity);
        }
        if let Some(value) = msg["content"].as_str() {
            self.output.text(value, events);
        }
        if !msg["tool_calls"].is_null() {
            for entry in msg["tool_calls"].as_array().ok_or(DecodeError::ToolCall)? {
                let slot = self.next_call;
                let call = &entry["function"];
                if count(&call["index"])?.is_some_and(|i| i != slot) {
                    return Err(DecodeError::Identity);
                }
                let generated = format!("call_{attempt}_{slot}");
                let id = entry["id"].as_str().unwrap_or(&generated);
                self.output.complete_call(
                    slot,
                    id,
                    field(call, "name")?,
                    &call["arguments"],
                    events,
                )?;
                self.next_call += 1;
            }
        }
        if frame["done"].as_bool().ok_or(DecodeError::InvalidMessage)? {
            let input = count(&frame["prompt_eval_count"])?;
            let output = count(&frame["eval_count"])?;
            let total = match (input, output) {
                (Some(a), Some(b)) => Some(a.checked_add(b).ok_or(DecodeError::InvalidMessage)?),
                _ => None,
            };
            self.output.usage = Usage {
                input_tokens: input,
                output_tokens: output,
                total_tokens: total,
                ..Usage::default()
            };
            let reason = match frame.get("done_reason") {
                None => None,
                Some(value) => Some(value.as_str().ok_or(DecodeError::InvalidMessage)?),
            };
            self.output.status = Some(match reason {
                Some("stop") | None if self.output.has_calls() => End::Tools,
                Some("stop") | None => End::Text,
                Some(reason) => End::Incomplete(reason.into()),
            });
        }
        Ok(())
    }

    pub fn finish(self) -> Result<ModelResponse, DecodeError> {
        self.output.finish()
    }
}
