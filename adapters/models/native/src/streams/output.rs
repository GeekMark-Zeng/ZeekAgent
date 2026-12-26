//! Settlement is separate from previews and from the subsequent authorization decision.
//! Decoders attest only to one provider attempt, never to the success of the proposed actions.

use std::collections::{BTreeMap, BTreeSet};

use serde_json::Value;

use crate::{Completion, DecodeError, ModelEvent, ModelResponse, ToolCall, Usage, json};

pub(super) fn field<'a>(value: &'a Value, key: &str) -> Result<&'a str, DecodeError> {
    value[key].as_str().ok_or(DecodeError::InvalidMessage)
}

pub(super) fn count(value: &Value) -> Result<Option<u64>, DecodeError> {
    if value.is_null() {
        Ok(None)
    } else {
        value.as_u64().map(Some).ok_or(DecodeError::InvalidMessage)
    }
}

pub(super) fn index(value: &Value) -> Result<u64, DecodeError> {
    count(&value["index"])?.ok_or(DecodeError::InvalidMessage)
}

pub(crate) fn valid_id(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 1024
        && value.trim() == value
        && !value.chars().any(char::is_control)
}

// A bad optional breakdown must not make a valid answer or primary measurement
// unusable. Read and write counts describe disjoint parts of the same input.
pub(crate) fn checked_subcounts(mut usage: Usage) -> Usage {
    let within = |part: Option<u64>, total: Option<u64>| {
        part.filter(|n| total.is_some_and(|limit| *n <= limit))
    };
    usage.cache_read_tokens = within(usage.cache_read_tokens, usage.input_tokens);
    usage.cache_write_tokens = within(usage.cache_write_tokens, usage.input_tokens);
    if let (Some(read), Some(write), Some(total)) = (
        usage.cache_read_tokens,
        usage.cache_write_tokens,
        usage.input_tokens,
    ) && read > total - write
    {
        usage.cache_read_tokens = None;
        usage.cache_write_tokens = None;
    }
    usage.reasoning_tokens = within(usage.reasoning_tokens, usage.output_tokens);
    usage
}

pub(super) enum End {
    Text,
    Tools,
    Incomplete(String),
    Failure(String),
}

#[derive(Default)]
struct Call {
    id: String,
    name: String,
    arguments: String,
    sealed: bool,
}

#[derive(Default)]
pub(super) struct Output {
    id: Option<String>,
    text: String,
    summary: String,
    calls: BTreeMap<u64, Call>,
    ids: BTreeSet<String>,
    pub usage: Usage,
    pub status: Option<End>,
}

impl Output {
    pub fn identify(&mut self, id: &str, events: &mut Vec<ModelEvent>) -> Result<(), DecodeError> {
        if !valid_id(id) || self.id.as_deref().is_some_and(|old| old != id) {
            return Err(DecodeError::Identity);
        }
        if self.id.is_none() {
            self.id = Some(id.to_owned());
            events.push(ModelEvent::ResponseStarted { id: id.to_owned() });
        }
        Ok(())
    }

    pub fn text(&mut self, delta: &str, events: &mut Vec<ModelEvent>) {
        if !delta.is_empty() {
            self.text.push_str(delta);
            events.push(ModelEvent::TextDelta(delta.to_owned()));
        }
    }

    pub fn summary(&mut self, delta: &str, events: &mut Vec<ModelEvent>) {
        if !delta.is_empty() {
            self.summary.push_str(delta);
            events.push(ModelEvent::ReasoningSummaryDelta(delta.to_owned()));
        }
    }

    pub fn has_calls(&self) -> bool {
        !self.calls.is_empty()
    }

    pub fn has_call(&self, slot: u64) -> bool {
        self.calls.contains_key(&slot)
    }

    pub fn start(
        &mut self,
        slot: u64,
        id: &str,
        name: &str,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if !valid_id(id)
            || !valid_id(name)
            || self.has_call(slot)
            || !self.ids.insert(id.to_owned())
        {
            return Err(DecodeError::Identity);
        }
        self.calls.insert(
            slot,
            Call {
                id: id.into(),
                name: name.into(),
                ..Default::default()
            },
        );
        events.push(ModelEvent::ToolCallStarted {
            call_id: id.into(),
            name: name.into(),
        });
        Ok(())
    }

    pub fn matches_call(
        &self,
        slot: u64,
        id: Option<&str>,
        name: Option<&str>,
    ) -> Result<(), DecodeError> {
        let call = self.calls.get(&slot).ok_or(DecodeError::ToolCall)?;
        if id.is_some_and(|v| v != call.id) || name.is_some_and(|v| v != call.name) {
            return Err(DecodeError::Identity);
        }
        Ok(())
    }

    pub fn append(
        &mut self,
        slot: u64,
        value: &str,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let call = self.calls.get_mut(&slot).ok_or(DecodeError::ToolCall)?;
        if call.sealed {
            return Err(DecodeError::Sequence);
        }
        if !value.is_empty() {
            call.arguments.push_str(value);
            events.push(ModelEvent::ToolArgumentsDelta {
                call_id: call.id.clone(),
                delta: value.into(),
            });
        }
        Ok(())
    }

    pub fn seal(
        &mut self,
        slot: u64,
        empty_object: bool,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let call = self.calls.get_mut(&slot).ok_or(DecodeError::ToolCall)?;
        if call.sealed {
            return Err(DecodeError::Sequence);
        }
        if call.arguments.is_empty() && empty_object {
            call.arguments = "{}".into();
        }
        call.sealed = true;
        events.push(ModelEvent::ToolCallCompleted {
            call_id: call.id.clone(),
        });
        Ok(())
    }

    pub fn seal_batch(&mut self, events: &mut Vec<ModelEvent>) -> Result<(), DecodeError> {
        for i in 0..self.calls.len() as u64 {
            self.seal(i, false, events)?;
        }
        Ok(())
    }

    pub fn complete_call(
        &mut self,
        slot: u64,
        id: &str,
        name: &str,
        arguments: &Value,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if !arguments.is_object() {
            return Err(DecodeError::ToolCall);
        }
        self.start(slot, id, name, events)?;
        self.append(slot, &arguments.to_string(), events)?;
        self.seal(slot, false, events)
    }

    pub fn finish(self) -> Result<ModelResponse, DecodeError> {
        let completion = match self.status.ok_or(DecodeError::Interrupted)? {
            End::Incomplete(reason) => Completion::Incomplete {
                reason: Some(reason),
            },
            End::Failure(code) => Completion::Failed { code: Some(code) },
            End::Text if !self.calls.is_empty() => return Err(DecodeError::Status),
            End::Text if self.text.trim().is_empty() => Completion::Incomplete {
                reason: Some("empty_output".into()),
            },
            End::Text => Completion::Completed {
                tool_calls: Vec::new(),
            },
            End::Tools => {
                if self.calls.is_empty() {
                    return Err(DecodeError::ToolCall);
                }
                let mut tools = Vec::with_capacity(self.calls.len());
                for call in self.calls.into_values() {
                    if !call.sealed {
                        return Err(DecodeError::Interrupted);
                    }
                    tools.push(ToolCall {
                        call_id: call.id,
                        name: call.name,
                        arguments: json::arguments(&call.arguments)?,
                    });
                }
                Completion::Completed { tool_calls: tools }
            }
        };
        Ok(ModelResponse {
            response_id: self.id,
            text: self.text,
            reasoning_summary: self.summary,
            usage: checked_subcounts(self.usage),
            completion,
        })
    }
}
