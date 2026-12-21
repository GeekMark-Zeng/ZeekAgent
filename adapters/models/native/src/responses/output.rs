use std::collections::HashMap;

use serde_json::Value;

use super::{identifier, index, string};
use crate::{Completion, DecodeError, ModelEvent, ModelResponse, ToolCall, json};

#[derive(Default)]
struct Fragment {
    value: String,
    sealed: bool,
}

impl Fragment {
    fn prefix(&mut self, value: &str) -> Result<(), DecodeError> {
        if self.value.starts_with(value) {
            return Ok(());
        }
        if self.sealed || !value.starts_with(&self.value) {
            return Err(DecodeError::Sequence);
        }
        self.value = value.to_owned();
        Ok(())
    }

    fn append(&mut self, delta: &str) -> Result<(), DecodeError> {
        if self.sealed {
            return Err(DecodeError::Sequence);
        }
        self.value.push_str(delta);
        Ok(())
    }

    fn seal(&mut self, final_value: &str) -> Result<bool, DecodeError> {
        if self.value != final_value {
            if self.sealed || !self.value.is_empty() {
                return Err(DecodeError::Sequence);
            }
            self.value = final_value.to_owned();
        }
        Ok(!std::mem::replace(&mut self.sealed, true))
    }
}

struct Function {
    call_id: String,
    name: String,
    arguments: Fragment,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum TextKind {
    Message,
    Summary,
    Refusal,
}

impl TextKind {
    fn from_part(part: &Value, summary: bool) -> Result<Self, DecodeError> {
        match (summary, string(part, "type")?) {
            (true, "summary_text") => Ok(Self::Summary),
            (false, "output_text") => Ok(Self::Message),
            (false, "refusal") => Ok(Self::Refusal),
            _ => Err(DecodeError::InvalidMessage),
        }
    }

    fn value(self, part: &Value) -> Result<&str, DecodeError> {
        string(
            part,
            if self == Self::Refusal {
                "refusal"
            } else {
                "text"
            },
        )
    }
}

struct Item {
    id: String,
    kind: String,
    function: Option<Function>,
    text: HashMap<u64, (TextKind, Fragment)>,
    done: bool,
    incomplete: bool,
}

impl Item {
    fn function(&mut self) -> Result<&mut Function, DecodeError> {
        self.function.as_mut().ok_or(DecodeError::ToolCall)
    }

    fn part(&mut self, index: u64, kind: TextKind) -> Result<&mut Fragment, DecodeError> {
        let (original, fragment) = self
            .text
            .entry(index)
            .or_insert_with(|| (kind, Fragment::default()));
        if *original != kind {
            return Err(DecodeError::Sequence);
        }
        Ok(fragment)
    }

    fn prefill(&mut self, raw: &Value) -> Result<(), DecodeError> {
        let summary = self.kind == "reasoning";
        let parts = if summary {
            &raw["summary"]
        } else {
            &raw["content"]
        };
        if parts.is_null() {
            return Ok(());
        }
        for (i, part) in parts
            .as_array()
            .ok_or(DecodeError::InvalidMessage)?
            .iter()
            .enumerate()
        {
            let kind = TextKind::from_part(part, summary)?;
            self.part(i as u64, kind)?.prefix(kind.value(part)?)?;
        }
        Ok(())
    }

    fn seal_text(
        &mut self,
        item: &Value,
        mut result: Option<&mut ModelResponse>,
    ) -> Result<(), DecodeError> {
        let summary = self.kind == "reasoning";
        let parts = if summary {
            &item["summary"]
        } else {
            &item["content"]
        };
        if summary && parts.is_null() && self.text.is_empty() {
            return Ok(());
        }
        let parts = parts.as_array().ok_or(DecodeError::InvalidMessage)?;
        if self.text.keys().any(|&i| i >= parts.len() as u64) {
            return Err(DecodeError::Identity);
        }
        for (i, part) in parts.iter().enumerate() {
            let kind = TextKind::from_part(part, summary)?;
            let value = kind.value(part)?;
            self.part(i as u64, kind)?.seal(value)?;
            let Some(result) = result.as_deref_mut() else {
                continue;
            };
            if kind == TextKind::Refusal
                && matches!(result.completion, Completion::Completed { .. })
            {
                result.completion = Completion::Incomplete {
                    reason: Some("refusal".into()),
                };
            }
            if summary {
                result.reasoning_summary.push_str(value);
            } else {
                result.text.push_str(value);
            }
        }
        Ok(())
    }
}

/// Bind output index, item ID and function call ID independently. A provider must not move a
/// function between output slots or use one ID for multiple calls, even if the names match.
#[derive(Default)]
pub(super) struct Outputs {
    items: HashMap<u64, Item>,
    item_ids: HashMap<String, u64>,
    call_ids: HashMap<String, u64>,
}

impl Outputs {
    fn bind(&mut self, slot: u64, id: &str, kind: &str) -> Result<&mut Item, DecodeError> {
        if self.item_ids.get(id).is_some_and(|&i| i != slot) {
            return Err(DecodeError::Identity);
        }
        let item = self.items.entry(slot).or_insert_with(|| {
            self.item_ids.insert(id.to_owned(), slot);
            Item {
                id: id.to_owned(),
                kind: kind.to_owned(),
                function: None,
                text: HashMap::new(),
                done: false,
                incomplete: false,
            }
        });
        if item.id != id || item.kind != kind {
            return Err(DecodeError::Identity);
        }
        Ok(item)
    }

    fn register(&mut self, slot: u64, raw: &Value) -> Result<(&mut Item, bool), DecodeError> {
        let id = identifier(raw, "id")?;
        let kind = string(raw, "type")?;
        if kind == "message" && raw.get("role").is_some() && raw["role"] != "assistant" {
            return Err(DecodeError::Identity);
        }
        let identity = if kind == "function_call" {
            let call_id = identifier(raw, "call_id")?;
            let name = identifier(raw, "name")?;
            if self.call_ids.get(call_id).is_some_and(|&i| i != slot) {
                return Err(DecodeError::Identity);
            }
            self.call_ids.insert(call_id.to_owned(), slot);
            Some((call_id, name))
        } else {
            None
        };
        let item = self.bind(slot, id, kind)?;
        let mut started = false;
        if let Some((call_id, name)) = identity {
            let function = item.function.get_or_insert_with(|| {
                started = true;
                Function {
                    call_id: call_id.to_owned(),
                    name: name.to_owned(),
                    arguments: Fragment::default(),
                }
            });
            if function.call_id != call_id || function.name != name {
                return Err(DecodeError::Identity);
            }
        }
        Ok((item, started))
    }

    pub(super) fn snapshot(
        &mut self,
        output: &Value,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if !output.is_null() {
            for (i, item) in output
                .as_array()
                .ok_or(DecodeError::InvalidMessage)?
                .iter()
                .enumerate()
            {
                self.lifecycle(i as u64, item, false, events)?;
            }
        }
        Ok(())
    }

    fn lifecycle(
        &mut self,
        index: u64,
        raw: &Value,
        done: bool,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let (item, started) = self.register(index, raw)?;
        if !done && item.done {
            return Err(DecodeError::Sequence);
        }
        item.done = done;
        item.incomplete |= !raw["status"].is_null()
            && raw["status"] != "completed"
            && (done || raw["status"] != "in_progress");
        if !done && matches!(item.kind.as_str(), "message" | "reasoning") {
            item.prefill(raw)?;
        }
        if done && matches!(item.kind.as_str(), "message" | "reasoning") {
            item.seal_text(raw, None)?;
        }
        if let Some(function) = item.function.as_mut() {
            let call_id = function.call_id.clone();
            if started {
                events.push(ModelEvent::ToolCallStarted {
                    call_id: call_id.clone(),
                    name: function.name.clone(),
                });
            }
            let value = string(raw, "arguments")?;
            if done {
                if function.arguments.seal(value)? {
                    events.push(ModelEvent::ToolCallCompleted { call_id });
                }
            } else if !value.is_empty() {
                let start = function.arguments.value.len();
                function.arguments.prefix(value)?;
                if value.len() > start {
                    events.push(ModelEvent::ToolArgumentsDelta {
                        call_id,
                        delta: value[start..].into(),
                    });
                }
            }
        }
        Ok(())
    }

    fn argument(
        &mut self,
        frame: &Value,
        done: bool,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let item = self.bind(
            index(frame, "output_index")?,
            identifier(frame, "item_id")?,
            "function_call",
        )?;
        let function = item.function()?;
        if (frame.get("name").is_some() && identifier(frame, "name")? != function.name)
            || (frame.get("call_id").is_some() && identifier(frame, "call_id")? != function.call_id)
        {
            return Err(DecodeError::Identity);
        }
        let call_id = function.call_id.clone();
        if done {
            if function.arguments.seal(string(frame, "arguments")?)? {
                events.push(ModelEvent::ToolCallCompleted { call_id });
            }
        } else {
            let delta = string(frame, "delta")?;
            function.arguments.append(delta)?;
            events.push(ModelEvent::ToolArgumentsDelta {
                call_id,
                delta: delta.into(),
            });
        }
        Ok(())
    }

    fn text(
        &mut self,
        frame: &Value,
        event: &str,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let summary = event.starts_with("response.reasoning_summary");
        let kind = if summary { "reasoning" } else { "message" };
        let item = self.bind(
            index(frame, "output_index")?,
            identifier(frame, "item_id")?,
            kind,
        )?;
        if item.done {
            return Err(DecodeError::Sequence);
        }
        let part = index(
            frame,
            if summary {
                "summary_index"
            } else {
                "content_index"
            },
        )?;
        let content_part = event.contains("_part.");
        let text_kind = if content_part {
            TextKind::from_part(&frame["part"], summary)?
        } else if summary {
            TextKind::Summary
        } else if event.starts_with("response.refusal.") {
            TextKind::Refusal
        } else {
            TextKind::Message
        };
        let fragment = item.part(part, text_kind)?;
        if event.ends_with(".done") {
            fragment.seal(text_kind.value(if content_part { &frame["part"] } else { frame })?)?;
        } else if content_part {
            fragment.prefix(text_kind.value(&frame["part"])?)?;
        } else {
            let delta = string(frame, "delta")?;
            fragment.append(delta)?;
            events.push(if summary {
                ModelEvent::ReasoningSummaryDelta(delta.into())
            } else {
                ModelEvent::TextDelta(delta.into())
            });
        }
        Ok(())
    }

    pub(super) fn accept(
        &mut self,
        kind: &str,
        frame: &Value,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        match kind {
            "response.output_item.added" | "response.output_item.done" => self.lifecycle(
                index(frame, "output_index")?,
                &frame["item"],
                kind.ends_with(".done"),
                events,
            ),
            "response.function_call_arguments.delta" => self.argument(frame, false, events),
            "response.function_call_arguments.done" => self.argument(frame, true, events),
            "response.output_text.delta"
            | "response.output_text.done"
            | "response.refusal.delta"
            | "response.refusal.done"
            | "response.content_part.added"
            | "response.content_part.done"
            | "response.reasoning_summary_part.added"
            | "response.reasoning_summary_part.done"
            | "response.reasoning_summary_text.delta"
            | "response.reasoning_summary_text.done" => self.text(frame, kind, events),
            // Do not surface encrypted content, internal reasoning or unrecognized deltas.
            _ => Ok(()),
        }
    }

    pub(super) fn reconcile(
        &mut self,
        output: &Value,
        result: &mut ModelResponse,
    ) -> Result<(), DecodeError> {
        let completed = matches!(result.completion, Completion::Completed { .. });
        if output.is_null() && !completed {
            return Ok(());
        }
        let items = output.as_array().ok_or(DecodeError::InvalidMessage)?;
        if completed && self.items.keys().any(|&i| i >= items.len() as u64) {
            return Err(DecodeError::Identity);
        }
        for (i, raw) in items.iter().enumerate() {
            if completed && !raw["status"].is_null() && raw["status"] != "completed" {
                return Err(DecodeError::Status);
            }
            let (item, _) = self.register(i as u64, raw)?;
            if completed && item.incomplete {
                return Err(DecodeError::Status);
            }
            match item.kind.as_str() {
                "function_call" if completed => {
                    let function = item.function()?;
                    let arguments = string(raw, "arguments")?;
                    function.arguments.seal(arguments)?;
                    if let Completion::Completed { tool_calls } = &mut result.completion {
                        tool_calls.push(ToolCall {
                            name: function.name.clone(),
                            call_id: function.call_id.clone(),
                            arguments: json::arguments(arguments)?,
                        });
                    }
                }
                "message" | "reasoning" => item.seal_text(raw, Some(result))?,
                _ if !completed => {}
                _ => return Err(DecodeError::InvalidMessage),
            }
        }
        if matches!(result.completion, Completion::Completed { .. })
            && result.text.trim().is_empty()
            && result.tool_calls().is_empty()
        {
            result.completion = Completion::Incomplete {
                reason: Some("empty_output".into()),
            };
        }
        Ok(())
    }
}
