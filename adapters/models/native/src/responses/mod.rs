//! OpenAI Responses events as defined by the Responses streaming API.
//! Tool fragments are provisional until the response snapshot, status and stream agree.

mod output;

use std::collections::HashMap;

use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::sse::Sse;
use crate::{Completion, DecodeError, ModelEvent, ModelResponse, StreamLimits, Usage, json};
use output::Outputs;

/// A single provider attempt. Never reuse it across endpoints, sessions or reconnects.
#[derive(Default)]
pub struct ResponsesDecoder {
    sse: Sse,
    state: Responses,
}

impl ResponsesDecoder {
    pub(crate) fn document(response: &Value) -> Result<ModelResponse, DecodeError> {
        let status = string(response, "status")?;
        let mut state = Responses::default();
        state.terminal(&format!("response.{status}"), response, &mut Vec::new())?;
        state
            .terminal
            .map(|(_, response)| response)
            .ok_or(DecodeError::Interrupted)
    }
    pub fn new(limits: StreamLimits) -> Self {
        Self {
            sse: Sse::new(limits),
            state: Responses::default(),
        }
    }

    /// Decode arbitrary byte chunks into ordered previews. A decoder remains poisoned after any error.
    pub fn push(&mut self, bytes: &[u8]) -> Result<Vec<ModelEvent>, DecodeError> {
        let mut events = Vec::new();
        self.sse.push(bytes, |name, data| {
            self.state.accept(name, data, &mut events)
        })?;
        Ok(events)
    }

    /// Consume the stream once. Call only on a clean transport EOF, never on a cancelled or timed-out read.
    pub fn finish(self) -> Result<ModelResponse, DecodeError> {
        self.sse.finish()?;
        self.state
            .terminal
            .map(|(_, response)| response)
            .ok_or(DecodeError::Interrupted)
    }
}

#[derive(Default)]
struct Responses {
    id: Option<String>,
    sequences: HashMap<u64, [u8; 32]>,
    last_sequence: Option<u64>,
    outputs: Outputs,
    previously_incomplete: bool,
    terminal: Option<([u8; 32], ModelResponse)>,
    closed: bool,
}

fn string<'a>(value: &'a Value, key: &str) -> Result<&'a str, DecodeError> {
    value[key].as_str().ok_or(DecodeError::InvalidMessage)
}

fn identifier<'a>(value: &'a Value, key: &str) -> Result<&'a str, DecodeError> {
    let id = string(value, key)?;
    if id.is_empty() || id.len() > 1024 || id.trim() != id || id.chars().any(char::is_control) {
        return Err(DecodeError::Identity);
    }
    Ok(id)
}

fn index(value: &Value, key: &str) -> Result<u64, DecodeError> {
    value[key].as_u64().ok_or(DecodeError::InvalidMessage)
}

impl Responses {
    fn accept(
        &mut self,
        name: &str,
        data: &str,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        if data == "[DONE]" {
            self.closed = true;
            return Ok(());
        }
        if self.closed {
            return Err(DecodeError::Sequence);
        }
        let frame = json::parse(data)?;
        let kind = string(&frame, "type")?;
        if !matches!(name, "" | "message") && name != kind {
            return Err(DecodeError::Sequence);
        }
        // Proxies may omit sequence numbers. Repeated byte-identical *numbered* frames
        // can be skipped. Equal deltas on different sequences can be legitimate tokens.
        if frame.get("sequence_number").is_some() {
            let n = index(&frame, "sequence_number")?;
            let digest: [u8; 32] = Sha256::digest(data.as_bytes()).into();
            if let Some(previous) = self.sequences.get(&n) {
                return if *previous == digest {
                    Ok(())
                } else {
                    Err(DecodeError::Sequence)
                };
            }
            if self.last_sequence.is_some_and(|last| n <= last) {
                return Err(DecodeError::Sequence);
            }
            self.sequences.insert(n, digest);
            self.last_sequence = Some(n);
        }
        if frame.get("response_id").is_some() {
            self.identify(identifier(&frame, "response_id")?, events)?;
        }
        match kind {
            "response.completed"
            | "response.incomplete"
            | "response.failed"
            | "response.cancelled" => self.terminal(kind, &frame["response"], events),
            _ if self.terminal.is_some() => Err(DecodeError::Sequence),
            "error" => {
                self.terminal = Some((
                    Sha256::digest(data.as_bytes()).into(),
                    ModelResponse {
                        response_id: self.id.clone(),
                        completion: Completion::Failed {
                            code: frame["code"].as_str().map(String::from),
                        },
                        text: String::new(),
                        reasoning_summary: String::new(),
                        usage: Usage::default(),
                    },
                ));
                Ok(())
            }
            "response.created" | "response.in_progress" | "response.queued" => {
                let response = &frame["response"];
                self.identify(identifier(response, "id")?, events)?;
                self.previously_incomplete |= !response["error"].is_null()
                    || !response["incomplete_details"].is_null()
                    || !(response["status"].is_null()
                        || matches!(response["status"].as_str(), Some("in_progress" | "queued")));
                self.outputs.snapshot(&response["output"], events)
            }
            _ if kind.starts_with("response.") => self.outputs.accept(kind, &frame, events),
            _ => Err(DecodeError::InvalidMessage),
        }
    }

    fn identify(&mut self, id: &str, events: &mut Vec<ModelEvent>) -> Result<(), DecodeError> {
        match &self.id {
            Some(existing) if existing != id => Err(DecodeError::Identity),
            Some(_) => Ok(()),
            None => {
                self.id = Some(id.to_owned());
                events.push(ModelEvent::ResponseStarted { id: id.to_owned() });
                Ok(())
            }
        }
    }

    fn terminal(
        &mut self,
        kind: &str,
        response: &Value,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let id = identifier(response, "id")?;
        self.identify(id, events)?;
        let status = string(response, "status")?;
        if kind.strip_prefix("response.") != Some(status)
            || (status == "completed" && self.previously_incomplete)
        {
            return Err(DecodeError::Status);
        }
        let mut hash = Sha256::new();
        serde_json::to_writer(&mut hash, response).map_err(|_| DecodeError::InvalidMessage)?;
        let digest: [u8; 32] = hash.finalize().into();
        if let Some((previous, _)) = &self.terminal {
            return if digest == *previous {
                Ok(())
            } else {
                Err(DecodeError::Sequence)
            };
        }
        let mut result = ModelResponse {
            response_id: self.id.clone(),
            usage: usage(&response["usage"])?,
            text: String::new(),
            reasoning_summary: String::new(),
            completion: match status {
                "completed"
                    if response["error"].is_null() && response["incomplete_details"].is_null() =>
                {
                    Completion::Completed {
                        tool_calls: Vec::new(),
                    }
                }
                "incomplete" => Completion::Incomplete {
                    reason: response["incomplete_details"]["reason"]
                        .as_str()
                        .map(String::from),
                },
                "failed" | "cancelled" => Completion::Failed {
                    code: response["error"]["code"]
                        .as_str()
                        .map(String::from)
                        .or_else(|| Some(status.to_owned())),
                },
                _ => return Err(DecodeError::Status),
            },
        };
        self.outputs.reconcile(&response["output"], &mut result)?;
        self.terminal = Some((digest, result));
        Ok(())
    }
}

#[derive(Deserialize, Default)]
struct InputDetails {
    cached_tokens: Option<u64>,
    cache_write_tokens: Option<u64>,
}

#[derive(Deserialize, Default)]
struct OutputDetails {
    reasoning_tokens: Option<u64>,
}

#[derive(Deserialize)]
struct ResponseUsage {
    input_tokens: Option<u64>,
    output_tokens: Option<u64>,
    total_tokens: Option<u64>,
    input_tokens_details: Option<InputDetails>,
    output_tokens_details: Option<OutputDetails>,
}

fn usage(value: &Value) -> Result<Usage, DecodeError> {
    if value.is_null() {
        return Ok(Usage::default());
    }
    let usage = ResponseUsage::deserialize(value).map_err(|_| DecodeError::InvalidMessage)?;
    let input = usage.input_tokens_details.unwrap_or_default();
    let output = usage.output_tokens_details.unwrap_or_default();
    Ok(Usage {
        input_tokens: usage.input_tokens,
        output_tokens: usage.output_tokens,
        total_tokens: usage.total_tokens,
        cache_read_tokens: input.cached_tokens,
        cache_write_tokens: input.cache_write_tokens,
        reasoning_tokens: output.reasoning_tokens,
    })
}
