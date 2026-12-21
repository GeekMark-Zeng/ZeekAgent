//! Owned non-streaming provider envelopes. No endpoint may trigger a tool
//! before the entire response has been validated by the ordinary decoder.
use serde_json::{Value, json};
use tokio::sync::mpsc::Sender;

use crate::client::{
    Authority, Cancellation, Client, Exchange, Failure, Invocation, Outcome, Purpose, RequestError,
    transfer::Operation,
};
use crate::{ConfigError, DecodeError, ModelEvent, ModelRequest, Protocol, StreamDecoder, payload};

type Result<T> = std::result::Result<T, RequestError>;
mod runpod;

pub(crate) fn handles(protocol: Protocol) -> bool {
    matches!(
        protocol,
        Protocol::KineticaSql | Protocol::ContextualGenerate | Protocol::RunpodJobs
    )
}

fn check_complete(value: &Value) -> std::result::Result<(), DecodeError> {
    if !value["error"].is_null()
        || !value["incomplete_details"].is_null()
        || !value["refusal"].is_null()
        || value.get("status").is_some_and(|v| {
            !matches!(
                v.as_str(),
                Some(
                    "completed"
                        | "COMPLETED"
                        | "ok"
                        | "OK"
                        | "success"
                        | "SUCCESS"
                        | "succeeded"
                        | "SUCCEEDED"
                )
            )
        })
    {
        return Err(DecodeError::Status);
    }
    Ok(())
}

/// Only for protocols where a complete document is itself the terminal signal.
/// Explicit truncation, errors and malformed data always win over this inference.
fn chat_message(message: Value, mut source: Value) -> std::result::Result<Value, DecodeError> {
    check_complete(&source)?;
    check_complete(&message)?;
    if !source["error"].is_null() || source.get("choices").is_some() || !message.is_object() {
        return Err(DecodeError::InvalidMessage);
    }
    let reason = source.get("finish_reason").cloned().unwrap_or_else(|| {
        if message["tool_calls"]
            .as_array()
            .is_some_and(|c| !c.is_empty())
        {
            json!("tool_calls")
        } else {
            json!("stop")
        }
    });
    if !reason.is_string() {
        return Err(DecodeError::Status);
    }
    source["choices"] = json!([{"message":message,"finish_reason":reason}]);
    Ok(source)
}

fn context(mut body: Value) -> std::result::Result<Value, ConfigError> {
    let fields = body.as_object_mut().ok_or(ConfigError::Definition)?;
    let messages = fields.remove("messages").ok_or(ConfigError::Definition)?;
    let mut system = Vec::new();
    let mut history = Vec::new();
    for entry in messages.as_array().ok_or(ConfigError::Definition)? {
        if entry["role"] == "system" {
            system.push(entry["content"].as_str().ok_or(ConfigError::Definition)?);
        } else {
            history.push(entry);
        }
    }
    if history.is_empty() {
        return Err(ConfigError::Definition);
    }
    let limit = fields
        .remove("max_tokens")
        .or_else(|| fields.remove("max_completion_tokens"))
        .ok_or(ConfigError::Definition)?;
    fields.remove("stream");
    fields.remove("stream_options");
    body["messages"] = json!(history);
    body["system_prompt"] = json!(system.join("\n\n"));
    body["knowledge"] = json!([""]);
    body["max_new_tokens"] = limit;
    body["avoid_commentary"] = json!(false);
    Ok(body)
}

pub(crate) fn body(protocol: Protocol, body: Value) -> std::result::Result<Value, ConfigError> {
    match protocol {
        Protocol::ContextualGenerate => context(body),
        Protocol::RunpodJobs => runpod::body(body),
        _ => Ok(body),
    }
}

fn document(protocol: Protocol, mut raw: Value) -> std::result::Result<Value, DecodeError> {
    match protocol {
        Protocol::RunpodJobs => runpod::document(raw),
        Protocol::KineticaSql => {
            for _ in 0..2 {
                check_complete(&raw)?;
                if raw["status"] != "OK" || !raw["data"].is_object() || !raw["error"].is_null() {
                    return Err(DecodeError::InvalidMessage);
                }
                raw = raw["data"].take();
            }
            check_complete(&raw)?;
            check_complete(&raw["choices"][0])?;
            check_complete(&raw["choices"][0]["message"])?;
            if raw["choices"][0]["message"]["role"] != "assistant" {
                return Err(DecodeError::InvalidMessage);
            }
            Ok(raw)
        }
        Protocol::ContextualGenerate => {
            let content = raw["response"]
                .as_str()
                .ok_or(DecodeError::InvalidMessage)?;
            let mut message = json!({"role":"assistant","content":content});
            for key in ["tool_calls", "refusal", "reasoning_summary"] {
                if !raw[key].is_null() {
                    message[key] = raw[key].take();
                }
            }
            chat_message(message, raw)
        }
        _ => Err(DecodeError::Unsupported),
    }
}

fn post(ordinal: u32, payload: payload::Payload) -> Result<Operation> {
    Ok(Operation {
        purpose: Purpose::Inference,
        ordinal,
        method: reqwest::Method::POST,
        target: payload.url,
        body: serde_json::to_vec(&payload.body)
            .map_err(|_| RequestError::before(Failure::Encoding))?,
        accept: "application/json",
    })
}

pub(crate) async fn generate<A: Authority>(
    client: &Client<A>,
    invocation: &Invocation,
    ordinal: u32,
    request: &ModelRequest,
    _observer: Option<&Sender<ModelEvent>>,
    cancel: &Cancellation,
) -> Result<Exchange> {
    let binding = client.binding();
    let protocol = binding.definition().route().protocol;
    let payload = payload::prepare(binding, request)?;
    let (value, receipt) = if protocol == Protocol::RunpodJobs {
        runpod::run(client, invocation, ordinal, payload, cancel).await?
    } else {
        let op = post(ordinal, payload)?;
        client
            .submit(invocation, op, cancel)
            .await?
            .document(cancel)
            .await?
    };
    let response = document(protocol, value)
        .and_then(|v| StreamDecoder::document(Protocol::OpenaiChat, &v))
        .map_err(|e| receipt.error(Outcome::Received, Failure::Protocol(e)))?;
    Ok(Exchange {
        actual_model_ref: binding.model_ref().ok_or(ConfigError::Profile)?,
        response,
        receipt,
        continuation: None,
    })
}
