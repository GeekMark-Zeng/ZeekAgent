//! Decoding is transport independent. It never submits requests or runs tools.

mod anthropic;
mod bedrock;
mod chat;
mod oci;
mod other;
mod output;
pub(crate) use output::{checked_subcounts, valid_id};

use std::collections::BTreeMap;

use anthropic::Anthropic;
use chat::Chat;
use other::{Cohere, Gemini, Ollama};
use sha2::{Digest, Sha256};

use crate::sse::Sse;
use crate::{
    DecodeError, ModelEvent, ModelResponse, Protocol, ResponsesDecoder, StreamLimits, json,
};

enum Decoder {
    Bedrock(Box<bedrock::Bedrock>),
    Responses(Box<ResponsesDecoder>),
    EventStream {
        sse: Sse,
        protocol: Events,
        closed: bool,
    },
    Lines {
        lines: Lines,
        protocol: Ollama,
    },
}

enum Events {
    Chat(Chat),
    Anthropic(Anthropic),
    Gemini(Gemini),
    Cohere(Cohere),
    Oci(oci::Oci),
}

impl Events {
    fn accept(
        &mut self,
        name: &str,
        data: &str,
        attempt: &str,
        events: &mut Vec<ModelEvent>,
    ) -> Result<(), DecodeError> {
        let frame = json::parse(data)?;
        if !matches!(name, "" | "message") && frame["type"] != name {
            return Err(DecodeError::Sequence);
        }
        match self {
            Self::Chat(chat) => chat.accept(&frame, events),
            Self::Anthropic(api) => api.accept(&frame, events),
            Self::Gemini(api) => api.accept(&frame, attempt, events),
            Self::Cohere(api) => api.accept(&frame, events),
            Self::Oci(api) => api.accept(&frame, attempt, events),
        }
    }
}

struct Lines {
    limits: StreamLimits,
    bytes: usize,
    count: usize,
    buffer: Vec<u8>,
}

impl Lines {
    fn push(
        &mut self,
        bytes: &[u8],
        mut receive: impl FnMut(&str) -> Result<(), DecodeError>,
    ) -> Result<(), DecodeError> {
        self.bytes = self
            .bytes
            .checked_add(bytes.len())
            .ok_or(DecodeError::Limit)?;
        if self.bytes > self.limits.max_bytes {
            return Err(DecodeError::Limit);
        }
        for byte in bytes {
            if *byte == b'\n' {
                let line = std::str::from_utf8(&self.buffer)
                    .map_err(|_| DecodeError::Encoding)?
                    .trim();
                if !line.is_empty() {
                    self.count += 1;
                    if self.count > self.limits.max_events {
                        return Err(DecodeError::Limit);
                    }
                    receive(line)?;
                }
                self.buffer.clear();
            } else {
                if self.buffer.len() >= self.limits.max_event_bytes {
                    return Err(DecodeError::Limit);
                }
                self.buffer.push(*byte);
            }
        }
        Ok(())
    }
}

pub struct StreamDecoder {
    decoder: Decoder,
    attempt: String,
    failure: Option<DecodeError>,
}

impl StreamDecoder {
    pub(crate) fn document(
        protocol: Protocol,
        raw: &serde_json::Value,
    ) -> Result<ModelResponse, DecodeError> {
        let mut events = Vec::new();
        match protocol {
            Protocol::OpenaiResponses => ResponsesDecoder::document(raw),
            Protocol::AnthropicMessages | Protocol::AnthropicVertex => {
                let mut api = Anthropic::default();
                api.accept(raw, &mut events)?;
                api.finish()
            }
            Protocol::OpenaiChat | Protocol::WatsonxChat | Protocol::OciDeployment => {
                let mut api = Chat::default();
                api.accept(raw, &mut events)?;
                api.finish()
            }
            _ => Err(DecodeError::Unsupported),
        }
    }
    /// Attempt identity is used only to disambiguate tools on protocols with no native call ID.
    pub fn new(
        protocol: Protocol,
        attempt_id: &str,
        limits: StreamLimits,
    ) -> Result<Self, DecodeError> {
        Self::for_integration(protocol, None, attempt_id, limits)
    }

    pub(crate) fn for_integration(
        protocol: Protocol,
        integration: Option<&str>,
        attempt_id: &str,
        limits: StreamLimits,
    ) -> Result<Self, DecodeError> {
        if attempt_id.trim().is_empty() {
            return Err(DecodeError::Identity);
        }
        let attempt = format!("{:x}", Sha256::digest(attempt_id.as_bytes()));
        let event_stream = |protocol| Decoder::EventStream {
            sse: Sse::new(limits),
            protocol,
            closed: false,
        };
        Ok(Self {
            attempt: attempt[..32].to_string(),
            failure: None,
            decoder: match protocol {
                Protocol::BedrockConverse => {
                    Decoder::Bedrock(Box::new(bedrock::Bedrock::new(limits)))
                }
                Protocol::OpenaiResponses => {
                    Decoder::Responses(Box::new(ResponsesDecoder::new(limits)))
                }
                Protocol::OpenaiChat if integration == Some("chatmistralai") => {
                    event_stream(Events::Chat(Chat::mistral()))
                }
                Protocol::OpenaiChat | Protocol::WatsonxChat | Protocol::OciDeployment => {
                    event_stream(Events::Chat(Chat::default()))
                }
                Protocol::AnthropicMessages | Protocol::AnthropicVertex => {
                    event_stream(Events::Anthropic(Anthropic::default()))
                }
                Protocol::GoogleGenai | Protocol::GoogleVertex => {
                    event_stream(Events::Gemini(Gemini::default()))
                }
                Protocol::CohereChat => event_stream(Events::Cohere(Cohere::default())),
                Protocol::OciChat => event_stream(Events::Oci(oci::Oci::default())),
                Protocol::OllamaChat => Decoder::Lines {
                    lines: Lines {
                        limits,
                        bytes: 0,
                        count: 0,
                        buffer: Vec::new(),
                    },
                    protocol: Ollama::default(),
                },
                _ => return Err(DecodeError::Unsupported),
            },
        })
    }

    pub fn push(&mut self, bytes: &[u8]) -> Result<Vec<ModelEvent>, DecodeError> {
        if let Some(err) = self.failure {
            return Err(err);
        }
        let mut events = Vec::new();
        let result = match &mut self.decoder {
            Decoder::Bedrock(api) => api.push(bytes, &mut events),
            Decoder::Responses(api) => return api.push(bytes),
            Decoder::EventStream {
                sse,
                protocol,
                closed,
            } => sse.push(bytes, |name, data| {
                if data == "[DONE]" {
                    *closed = true;
                    return Ok(());
                }
                if *closed {
                    return Err(DecodeError::Sequence);
                }
                protocol.accept(name, data, &self.attempt, &mut events)
            }),
            Decoder::Lines { lines, protocol } => lines.push(bytes, |data| {
                protocol.accept(&json::parse(data)?, &self.attempt, &mut events)
            }),
        };
        self.failure = result.err();
        result.map(|_| events)
    }

    pub(crate) fn signatures(&self) -> BTreeMap<String, String> {
        match &self.decoder {
            Decoder::EventStream {
                protocol: Events::Gemini(api),
                ..
            } => api.signatures.clone(),
            _ => BTreeMap::new(),
        }
    }

    pub fn finish(self) -> Result<ModelResponse, DecodeError> {
        if let Some(err) = self.failure {
            return Err(err);
        }
        match self.decoder {
            Decoder::Bedrock(api) => api.finish(),
            Decoder::Responses(api) => api.finish(),
            Decoder::EventStream { sse, protocol, .. } => {
                sse.finish()?;
                match protocol {
                    Events::Chat(api) => api.finish(),
                    Events::Anthropic(api) => api.finish(),
                    Events::Gemini(api) => api.finish(),
                    Events::Cohere(api) => api.finish(),
                    Events::Oci(api) => api.finish(),
                }
            }
            Decoder::Lines {
                lines,
                mut protocol,
            } => {
                if !lines.buffer.is_empty() {
                    if lines.count >= lines.limits.max_events {
                        return Err(DecodeError::Limit);
                    }
                    let data =
                        std::str::from_utf8(&lines.buffer).map_err(|_| DecodeError::Encoding)?;
                    protocol.accept(&json::parse(data)?, &self.attempt, &mut Vec::new())?;
                }
                protocol.finish()
            }
        }
    }
}
