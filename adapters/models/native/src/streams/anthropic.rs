use serde_json::Value;

use super::output::{End, Output, count, field, index};
use crate::{DecodeError, ModelEvent, ModelResponse};

enum Block {
    Text,
    Tool,
    Private,
}

#[derive(Default)]
pub(super) struct Anthropic {
    output: Output,
    started: bool,
    ended: bool,
    block: Option<Block>,
    slot: u64,
}

impl Anthropic {
    fn record_usage(&mut self, value: &Value) -> Result<(), DecodeError> {
        // Anthropic reports cumulative deltas and can omit the initial input counts later.
        let counts = &mut self.output.usage;
        for (field, key) in [
            (&mut counts.input_tokens, "input_tokens"),
            (&mut counts.output_tokens, "output_tokens"),
            (&mut counts.total_tokens, "total_tokens"),
            (&mut counts.cache_read_tokens, "cache_read_input_tokens"),
            (
                &mut counts.cache_write_tokens,
                "cache_creation_input_tokens",
            ),
        ] {
            if let Some(n) = count(&value[key])? {
                *field = Some(n);
            }
        }
        Ok(())
    }

    fn begin(&mut self, item: &Value, events: &mut Vec<ModelEvent>) -> Result<(), DecodeError> {
        if self.block.is_some() {
            return Err(DecodeError::Sequence);
        }
        self.block = Some(match field(item, "type")? {
            "text" => {
                self.output.text(field(item, "text")?, events);
                Block::Text
            }
            "tool_use" => {
                self.output
                    .start(self.slot, field(item, "id")?, field(item, "name")?, events)?;
                let input = item["input"].as_object().ok_or(DecodeError::ToolCall)?;
                if !input.is_empty() {
                    self.output
                        .append(self.slot, &item["input"].to_string(), events)?;
                }
                Block::Tool
            }
            "thinking" | "redacted_thinking" => Block::Private,
            _ => return Err(DecodeError::InvalidMessage),
        });
        Ok(())
    }

    fn stop(&mut self, events: &mut Vec<ModelEvent>) -> Result<(), DecodeError> {
        if matches!(self.block.take().ok_or(DecodeError::Sequence)?, Block::Tool) {
            self.output.seal(self.slot, true, events)?;
        }
        self.slot += 1;
        Ok(())
    }

    fn terminal(&mut self, reason: &str) -> Result<(), DecodeError> {
        if self.block.is_some() || self.output.status.is_some() {
            return Err(DecodeError::Sequence);
        }
        self.output.status = Some(match reason {
            "end_turn" | "stop_sequence" => End::Text,
            "tool_use" => End::Tools,
            _ => End::Incomplete(reason.into()),
        });
        Ok(())
    }

    pub fn accept(
        &mut self,
        frame: &Value,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let ty = field(frame, "type")?;
        if ty == "ping" {
            return Ok(());
        }
        if self.ended {
            return Err(DecodeError::Sequence);
        }
        if ty == "error" {
            self.output.status = Some(End::Failure(
                frame["error"]["type"]
                    .as_str()
                    .unwrap_or("provider_error")
                    .into(),
            ));
            self.ended = true;
            return Ok(());
        }
        if matches!(ty, "message_start" | "message") {
            if self.started {
                return Err(DecodeError::Sequence);
            }
            let msg = if ty == "message" {
                frame
            } else {
                &frame["message"]
            };
            if msg["role"] != "assistant" {
                return Err(DecodeError::Identity);
            }
            self.output.identify(field(msg, "id")?, events)?;
            self.record_usage(&msg["usage"])?;
            self.started = true;
            for part in msg["content"]
                .as_array()
                .ok_or(DecodeError::InvalidMessage)?
            {
                self.begin(part, events)?;
                self.stop(events)?;
            }
            if ty == "message" {
                self.terminal(field(msg, "stop_reason")?)?;
                self.ended = true;
            } else if !msg["stop_reason"].is_null() {
                return Err(DecodeError::Status);
            }
            return Ok(());
        }
        if !self.started {
            return Err(DecodeError::Sequence);
        }
        if ty == "message_stop" {
            if self.output.status.is_none() {
                return Err(DecodeError::Interrupted);
            }
            self.ended = true;
            return Ok(());
        }
        if self.output.status.is_some() {
            return Err(DecodeError::Sequence);
        }
        if ty == "message_delta" {
            self.record_usage(&frame["usage"])?;
            if !frame["delta"]["stop_reason"].is_null() {
                self.terminal(field(&frame["delta"], "stop_reason")?)?;
            }
            return Ok(());
        }
        if index(frame)? != self.slot {
            return Err(DecodeError::Identity);
        }
        match ty {
            "content_block_start" => self.begin(&frame["content_block"], events),
            "content_block_stop" => self.stop(events),
            "content_block_delta" => {
                let delta = &frame["delta"];
                match (&self.block, field(delta, "type")?) {
                    (Some(Block::Text), "text_delta") => {
                        self.output.text(field(delta, "text")?, events)
                    }
                    (Some(Block::Tool), "input_json_delta") => {
                        self.output
                            .append(self.slot, field(delta, "partial_json")?, events)?
                    }
                    (Some(Block::Private), "thinking_delta" | "signature_delta") => {}
                    (Some(Block::Text), "citations_delta") => {}
                    _ => return Err(DecodeError::Sequence),
                }
                Ok(())
            }
            _ => Err(DecodeError::InvalidMessage),
        }
    }

    pub fn finish(self) -> Result<ModelResponse, DecodeError> {
        if !self.ended {
            return Err(DecodeError::Interrupted);
        }
        self.output.finish()
    }
}
