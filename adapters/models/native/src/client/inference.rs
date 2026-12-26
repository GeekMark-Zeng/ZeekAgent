mod checkpoint;
mod routing;

use std::collections::BTreeMap;

use sha2::{Digest, Sha256};
use tokio::sync::mpsc::Sender;

use super::transfer::Operation;
use super::*;
use crate::{
    Completion, Message, ModelEvent, ModelRequest, Parameter, Protocol, StreamDecoder, ToolCall,
    ToolChoice, payload,
};

/// Opaque state stays with its issuing endpoint, model revision, session and exact prior calls.
/// It is never serializable as an ordinary assistant message or a diagnostic.
pub struct Continuation {
    origin: [u8; 32],
    delegate: Option<[u8; 32]>,
    scope: [u8; 32],
    signatures: BTreeMap<String, ([u8; 32], String)>,
}

fn scope(binding: &Binding, invocation: &Invocation) -> Result<[u8; 32]> {
    let mut hash = Sha256::new();
    let session = invocation
        .session_id
        .as_deref()
        .ok_or(ConfigError::Identity)?;
    serde_json::to_writer(
        &mut hash,
        &(binding.fingerprint(), session, &invocation.workspace_id),
    )
    .map_err(|_| RequestError::before(Failure::Encoding))?;
    Ok(hash.finalize().into())
}

fn call_digest(call: &ToolCall) -> Result<[u8; 32]> {
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &(&call.call_id, &call.name, &call.arguments))
        .map_err(|_| RequestError::before(Failure::Encoding))?;
    Ok(hash.finalize().into())
}

fn signatures<'a>(
    binding: &Binding,
    invocation: &Invocation,
    request: &ModelRequest,
    history: &[&'a Continuation],
) -> Result<Vec<(&'a str, &'a str)>> {
    if history.is_empty() {
        return Ok(Vec::new());
    }
    let expected = scope(binding, invocation)?;
    let mut found = BTreeMap::new();
    for state in history {
        if state.scope != expected {
            return Err(ConfigError::Identity.into());
        }
        for (id, value) in &state.signatures {
            if found.insert(id.as_str(), value).is_some() {
                return Err(ConfigError::Identity.into());
            }
        }
    }
    let mut bound = Vec::new();
    for message in &request.messages {
        if let Message::Assistant { calls, .. } = message {
            for call in calls {
                if let Some((id, (digest, signature))) = found.remove_entry(call.call_id.as_str()) {
                    if *digest != call_digest(call)? {
                        return Err(ConfigError::Identity.into());
                    }
                    bound.push((id, signature.as_str()));
                }
            }
        }
    }
    Ok(bound)
}

fn capture(
    binding: &Binding,
    invocation: &Invocation,
    response: &ModelResponse,
    mut values: BTreeMap<String, String>,
) -> Result<Option<Continuation>> {
    if values.is_empty() || response.tool_calls().is_empty() || invocation.session_id.is_none() {
        return Ok(None);
    }
    let mut signatures = BTreeMap::new();
    for call in response.tool_calls() {
        if let Some(value) = values.remove(&call.call_id) {
            signatures.insert(call.call_id.clone(), (call_digest(call)?, value));
        }
    }
    Ok(Some(Continuation {
        origin: checkpoint::issuance(binding, invocation, response.tool_calls())?,
        delegate: None,
        scope: scope(binding, invocation)?,
        signatures,
    }))
}

fn check_offer(request: &ModelRequest, response: &mut ModelResponse) {
    let calls = response.tool_calls();
    if !matches!(response.completion, Completion::Completed { .. }) {
        return;
    }
    let invalid = calls
        .iter()
        .any(|call| !request.tools.iter().any(|t| t.name == call.name))
        || request.messages.iter().any(|message| {
            matches!(message, Message::Assistant{calls:prior,..}
                if prior.iter().any(|old| calls.iter().any(|call| old.call_id==call.call_id)))
        })
        || match &request.tool_choice {
            ToolChoice::Auto => false,
            ToolChoice::None => !calls.is_empty(),
            ToolChoice::Required => calls.is_empty(),
            ToolChoice::Named(name) => calls.is_empty() || calls.iter().any(|c| c.name != *name),
        }
        || (matches!(request.parallel_tool_calls, Parameter::Value(false)) && calls.len() > 1);
    if invalid {
        response.completion = Completion::Failed {
            code: Some("model_tool_contract_mismatch".into()),
        };
    }
}

impl<A: Authority> Client<A> {
    pub async fn generate(
        &self,
        invocation: &Invocation,
        request: &ModelRequest,
        prior: &[&Continuation],
        observer: Option<&Sender<ModelEvent>>,
        cancel: &Cancellation,
    ) -> Result<Exchange> {
        self.generate_part(invocation, 0, request, prior, observer, cancel)
            .await
    }

    pub(super) async fn generate_part(
        &self,
        invocation: &Invocation,
        ordinal: u32,
        request: &ModelRequest,
        prior: &[&Continuation],
        observer: Option<&Sender<ModelEvent>>,
        cancel: &Cancellation,
    ) -> Result<Exchange> {
        invocation.validate(&self.binding)?;
        let signatures = signatures(&self.binding, invocation, request, prior)?;
        if self.binding.definition().route().protocol == Protocol::KalibrRouter {
            let target = self
                .select_leaf(invocation, ordinal, request, cancel)
                .await?;
            if prior
                .iter()
                .any(|state| state.delegate != Some(target.fingerprint()))
            {
                return Err(ConfigError::Identity.into());
            }
            let leaf = Client::open(
                target.clone(),
                &self.authority,
                ClientOptions {
                    timeout: self.timeout(),
                    limits: self.limits,
                    approved_proxy: self.explicit_proxy.as_ref().map(Url::to_string),
                },
            )?;
            let mut forwarding = request.clone();
            if forwarding.max_output_tokens.is_none() {
                forwarding.max_output_tokens = self.binding.model().map(|m| m.max_output_tokens);
            }
            let mut exchange = leaf
                .direct(
                    invocation,
                    128 + ordinal,
                    &forwarding,
                    &signatures,
                    observer,
                    cancel,
                )
                .await?;
            if let Some(state) = &mut exchange.continuation {
                state.origin = checkpoint::issuance(
                    &self.binding,
                    invocation,
                    exchange.response.tool_calls(),
                )?;
                state.scope = scope(&self.binding, invocation)?;
                state.delegate = Some(target.fingerprint());
            }
            return Ok(exchange);
        }
        self.direct(invocation, ordinal, request, &signatures, observer, cancel)
            .await
    }

    async fn direct(
        &self,
        invocation: &Invocation,
        ordinal: u32,
        request: &ModelRequest,
        signatures: &[(&str, &str)],
        observer: Option<&Sender<ModelEvent>>,
        cancel: &Cancellation,
    ) -> Result<Exchange> {
        invocation.validate(&self.binding)?;
        let route = self.binding.definition().route();
        let protocol = route.protocol;
        if crate::special::handles(protocol) {
            let mut exchange =
                crate::special::generate(self, invocation, ordinal, request, observer, cancel)
                    .await?;
            check_offer(request, &mut exchange.response);
            return Ok(exchange);
        }
        let payload = payload::encode(&self.binding, request, signatures)?;
        let mut decoder = if payload.streaming() {
            Some(
                StreamDecoder::for_integration(
                    protocol,
                    route.id,
                    &format!(
                        "{}:{}:{}",
                        invocation.operation_id, invocation.generation, ordinal
                    ),
                    self.limits,
                )
                .map_err(|e| RequestError::before(Failure::Protocol(e)))?,
            )
        } else {
            None
        };
        let accept = if !payload.streaming() {
            "application/json"
        } else if protocol == Protocol::OllamaChat {
            "application/x-ndjson"
        } else if protocol == Protocol::BedrockConverse {
            "application/vnd.amazon.eventstream"
        } else {
            "text/event-stream"
        };
        let operation = Operation {
            purpose: Purpose::Inference,
            ordinal,
            method: reqwest::Method::POST,
            target: payload.url,
            body: serde_json::to_vec(&payload.body)
                .map_err(|_| RequestError::before(Failure::Encoding))?,
            accept,
        };
        let transfer = self.submit(invocation, operation, cancel).await?;
        let (mut response, receipt, opaque) =
            if transfer.mime().eq_ignore_ascii_case("application/json")
                && protocol != Protocol::OllamaChat
            {
                let (message, receipt) = transfer.document(cancel).await?;
                let response = StreamDecoder::document(protocol, &message)
                    .map_err(|err| receipt.error(Outcome::Received, Failure::Protocol(err)))?;
                (response, receipt, BTreeMap::new())
            } else {
                let Some(ref mut stream) = decoder else {
                    return Err(transfer.failure(Failure::InvalidResponse));
                };
                if !transfer.mime().eq_ignore_ascii_case(accept)
                    && !(protocol == Protocol::OllamaChat && transfer.mime() == "application/json")
                {
                    return Err(transfer.failure(Failure::InvalidResponse));
                }
                let receipt = transfer
                    .consume(cancel, observer, |chunk| {
                        stream.push(chunk).map_err(Failure::Protocol)
                    })
                    .await?;
                let opaque = stream.signatures();
                let response = decoder
                    .take()
                    .expect("selected decoder")
                    .finish()
                    .map_err(|why| receipt.error(Outcome::Received, Failure::Protocol(why)))?;
                (response, receipt, opaque)
            };
        check_offer(request, &mut response);
        let continuation = capture(&self.binding, invocation, &response, opaque)?;
        Ok(Exchange {
            actual_model_ref: self.binding.model_ref().ok_or(ConfigError::Profile)?,
            response,
            receipt,
            continuation,
        })
    }
}
