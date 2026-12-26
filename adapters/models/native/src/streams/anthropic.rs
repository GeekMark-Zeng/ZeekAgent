use serde_json::Value;

use super::output::{End, Output, count, field, index};
use crate::{DecodeError, ModelEvent, ModelResponse, Usage};

enum Block {
    Text,
    Tool,
    Private,
}

// Anthropic excludes both cache categories from input_tokens. Only these
// input measurements can carry over from message_start to the final delta.
#[derive(Default)]
struct InputCounts {
    uncached: Option<u64>,
    read: Option<u64>,
    created: Option<u64>,
}

impl InputCounts {
    fn parse(value: &Value) -> Result<Self, DecodeError> {
        let detail = &value["cache_creation"];
        let short = count(&detail["ephemeral_5m_input_tokens"])?;
        let long = count(&detail["ephemeral_1h_input_tokens"])?;
        let by_ttl = match (short, long) {
            (Some(a), Some(b)) => Some(a.checked_add(b).ok_or(DecodeError::InvalidMessage)?),
            _ => short.or(long),
        };
        // The aggregate and its TTL breakdown describe the same cache writes.
        let created = count(&value["cache_creation_input_tokens"])?.or(by_ttl);
        Ok(Self {
            uncached: count(&value["input_tokens"])?,
            read: count(&value["cache_read_input_tokens"])?,
            created,
        })
    }
}

#[derive(Default)]
pub(super) struct Anthropic {
    output: Output,
    initial: InputCounts,
    started: bool,
    ended: bool,
    block: Option<Block>,
    slot: u64,
}

impl Anthropic {
    fn usage(&self, value: &Value) -> Result<Usage, DecodeError> {
        let current = InputCounts::parse(value)?;
        let output = count(&value["output_tokens"])?;
        let reported = count(&value["total_tokens"])?;
        let (Some(base), Some(output)) = (current.uncached.or(self.initial.uncached), output)
        else {
            return Ok(Usage::default());
        };
        let read = current.read.or(self.initial.read);
        let created = current.created.or(self.initial.created);
        let input = base
            .checked_add(read.unwrap_or_default())
            .and_then(|n| n.checked_add(created.unwrap_or_default()))
            .ok_or(DecodeError::InvalidMessage)?;
        let total = input
            .checked_add(output)
            .ok_or(DecodeError::InvalidMessage)?;
        if reported.is_some_and(|n| n != total) {
            return Ok(Usage::default());
        }
        Ok(Usage {
            input_tokens: Some(input),
            output_tokens: Some(output),
            total_tokens: Some(total),
            cache_read_tokens: read,
            cache_write_tokens: created,
            reasoning_tokens: value["output_tokens_details"]["thinking_tokens"]
                .as_u64()
                .filter(|n| *n <= output),
        })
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
            let usage = &msg["usage"];
            if ty == "message_start" {
                self.initial = InputCounts::parse(usage)?;
                // The initial output count is a preview, even if explicitly zero.
                count(&usage["output_tokens"])?;
                count(&usage["total_tokens"])?;
            } else {
                self.output.usage = self.usage(usage)?;
            }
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
            // Each delta is cumulative, never an amount to add to the previous delta.
            self.output.usage = self.usage(&frame["usage"])?;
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
