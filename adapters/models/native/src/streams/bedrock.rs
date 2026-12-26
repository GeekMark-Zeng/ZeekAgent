//! The official Smithy decoder checks both CRCs. The prelude length is bounded before
//! growing a buffer, and never controls a read beyond the configured frame limit.
use std::collections::{BTreeMap, BTreeSet};

use aws_smithy_eventstream::frame::read_message_from;
use aws_smithy_types::event_stream::Message;
use bytes::BytesMut;
use serde_json::Value;

use super::output::{End, Output, count, field};
use crate::{DecodeError, ModelEvent, ModelResponse, StreamLimits, Usage, json};

enum Block {
    Text,
    Reasoning,
    Tool,
}

pub(super) struct Bedrock {
    limits: StreamLimits,
    pending: BytesMut,
    total: usize,
    frames: usize,
    output: Output,
    started: bool,
    stopped: bool,
    blocks: BTreeMap<u64, Block>,
    closed: BTreeSet<u64>,
    usage: Option<Value>,
    inconsistent_usage: bool,
}

fn confirmed(data: &Value) -> Option<Usage> {
    let known = |key: &str| count(&data[key]).ok();
    let input = known("inputTokens")??;
    let output = known("outputTokens")??;
    let total = known("totalTokens")??;
    let read = known("cacheReadInputTokens")?;
    let write = known("cacheWriteInputTokens")?;
    let combined = input
        .checked_add(read.unwrap_or_default())?
        .checked_add(write.unwrap_or_default())?;
    if combined.checked_add(output)? != total {
        return None;
    }
    Some(Usage {
        input_tokens: Some(combined),
        output_tokens: Some(output),
        total_tokens: Some(total),
        cache_read_tokens: read,
        cache_write_tokens: write,
        reasoning_tokens: data["reasoningTokens"].as_u64(),
    })
}

fn header<'a>(message: &'a Message, key: &str) -> Result<&'a str, DecodeError> {
    let mut values = message
        .headers()
        .iter()
        .filter(|v| v.name().as_str() == key);
    let value = values.next().ok_or(DecodeError::InvalidMessage)?;
    if values.next().is_some() {
        return Err(DecodeError::Identity);
    }
    Ok(value
        .value()
        .as_string()
        .map_err(|_| DecodeError::Encoding)?
        .as_str())
}

impl Bedrock {
    pub fn new(limits: StreamLimits) -> Self {
        Self {
            limits,
            pending: BytesMut::new(),
            total: 0,
            frames: 0,
            output: Output::default(),
            started: false,
            stopped: false,
            blocks: BTreeMap::new(),
            closed: BTreeSet::new(),
            usage: None,
            inconsistent_usage: false,
        }
    }

    pub fn push(
        &mut self,
        mut bytes: &[u8],
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        self.total = self
            .total
            .checked_add(bytes.len())
            .filter(|n| *n <= self.limits.max_bytes)
            .ok_or(DecodeError::Limit)?;
        while !bytes.is_empty() {
            let part = (4_usize.saturating_sub(self.pending.len())).min(bytes.len());
            self.pending.extend_from_slice(&bytes[..part]);
            bytes = &bytes[part..];
            if self.pending.len() < 4 {
                break;
            }
            let size = u32::from_be_bytes(self.pending[..4].try_into().unwrap()) as usize;
            if size < 16 {
                return Err(DecodeError::InvalidMessage);
            }
            if size > self.limits.max_event_bytes || self.frames >= self.limits.max_events {
                return Err(DecodeError::Limit);
            }
            let take = (size - self.pending.len()).min(bytes.len());
            self.pending.extend_from_slice(&bytes[..take]);
            bytes = &bytes[take..];
            if self.pending.len() == size {
                let message = read_message_from(self.pending.split_to(size).freeze())
                    .map_err(|_| DecodeError::Encoding)?;
                self.frames += 1;
                self.accept(message, events)?;
            }
        }
        Ok(())
    }

    fn accept(
        &mut self,
        message: Message,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if header(&message, ":message-type")? != "event"
            || header(&message, ":content-type")? != "application/json"
        {
            return Err(DecodeError::InvalidMessage);
        }
        let kind = header(&message, ":event-type")?;
        let raw = std::str::from_utf8(message.payload()).map_err(|_| DecodeError::Encoding)?;
        let data = json::parse(raw)?;
        if !data.is_object() || !data["error"].is_null() || !data["incomplete_details"].is_null() {
            return Err(DecodeError::InvalidMessage);
        }
        match kind {
            "messageStart" if !self.started && data["role"] == "assistant" => self.started = true,
            _ if !self.started => return Err(DecodeError::Sequence),
            "metadata" if self.stopped => {
                if let Some(usage) = data.get("usage") {
                    if let Some(old) = &self.usage {
                        self.inconsistent_usage |= old != usage;
                    } else {
                        self.usage = Some(usage.clone());
                    }
                }
            }
            _ if self.stopped => return Err(DecodeError::Sequence),
            "messageStop" => {
                self.stopped = true;
                let reason = field(&data, "stopReason")?;
                self.output.status = Some(match reason {
                    "end_turn" | "stop_sequence" => End::Text,
                    "tool_use" => End::Tools,
                    _ => End::Incomplete(reason.into()),
                });
            }
            "contentBlockStart" | "contentBlockDelta" | "contentBlockStop" => {
                self.block(kind, &data, events)?
            }
            _ => return Err(DecodeError::InvalidMessage),
        }
        Ok(())
    }

    fn block(
        &mut self,
        kind: &str,
        data: &Value,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let index = count(&data["contentBlockIndex"])?.ok_or(DecodeError::InvalidMessage)?;
        if self.closed.contains(&index) {
            return Err(DecodeError::Sequence);
        }
        match kind {
            "contentBlockStart" => {
                if self.blocks.contains_key(&index) {
                    return Err(DecodeError::Sequence);
                }
                let tool = &data["start"]["toolUse"];
                self.output.start(
                    index,
                    field(tool, "toolUseId")?,
                    field(tool, "name")?,
                    events,
                )?;
                self.blocks.insert(index, Block::Tool);
            }
            "contentBlockDelta" => {
                let delta = &data["delta"];
                if !delta.as_object().is_some_and(|map| map.len() == 1) {
                    return Err(DecodeError::InvalidMessage);
                }
                if let Some(text) = delta["text"].as_str() {
                    if !matches!(self.blocks.entry(index).or_insert(Block::Text), Block::Text) {
                        return Err(DecodeError::Sequence);
                    }
                    self.output.text(text, events);
                } else if let Some(input) = delta["toolUse"]["input"].as_str() {
                    if !matches!(self.blocks.get(&index), Some(Block::Tool)) {
                        return Err(DecodeError::ToolCall);
                    }
                    self.output.append(index, input, events)?;
                } else if let Some(reason) = delta.get("reasoningContent") {
                    if !matches!(
                        self.blocks.entry(index).or_insert(Block::Reasoning),
                        Block::Reasoning
                    ) {
                        return Err(DecodeError::Sequence);
                    }
                    // Never expose binary/redacted values or signatures in the text channels.
                    if let Some(text) = reason["text"].as_str()
                        && reason.get("redactedContent").is_none()
                    {
                        self.output.summary(text, events);
                    }
                } else {
                    return Err(DecodeError::InvalidMessage);
                }
            }
            "contentBlockStop" => {
                let current = self.blocks.remove(&index).ok_or(DecodeError::Sequence)?;
                if matches!(current, Block::Tool) {
                    self.output.seal(index, false, events)?;
                }
                self.closed.insert(index);
            }
            _ => return Err(DecodeError::Sequence),
        }
        Ok(())
    }

    pub fn finish(mut self) -> Result<ModelResponse, DecodeError> {
        if !self.pending.is_empty() || !self.stopped {
            return Err(DecodeError::Interrupted);
        }
        if !self.inconsistent_usage {
            self.output.usage = self.usage.as_ref().and_then(confirmed).unwrap_or_default();
        }
        self.output.finish()
    }
}
