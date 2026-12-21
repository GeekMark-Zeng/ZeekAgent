//! A single job submission may be followed by scoped polls; neither failure
//! nor cancellation ever leads to resubmission.
use super::*;
use crate::client::Receipt;
use std::time::Duration;
use tokio::time::{sleep, timeout};
use url::Url;

pub(super) fn body(mut request: Value) -> std::result::Result<Value, ConfigError> {
    let mut prompt = Vec::new();
    for turn in request["messages"]
        .as_array()
        .ok_or(ConfigError::Definition)?
    {
        let role = match turn["role"].as_str() {
            Some("system") => "System",
            Some("assistant") => "Assistant",
            Some("user") => "User",
            Some("tool") => "Tool",
            _ => return Err(ConfigError::Definition),
        };
        let text = if let Some(content) = turn["content"].as_array() {
            content
                .iter()
                .filter_map(|p| p["text"].as_str())
                .collect::<Vec<_>>()
                .join(" ")
        } else {
            turn["content"].as_str().unwrap_or_default().to_string()
        };
        if !text.is_empty() {
            prompt.push(format!("{role}: {text}"));
        }
    }
    let fields = request.as_object_mut().ok_or(ConfigError::Definition)?;
    fields.remove("stream");
    fields.remove("stream_options");
    if let Some(cap) = fields.remove("max_completion_tokens") {
        fields.insert("max_tokens".into(), cap);
    }
    request["prompt"] = json!(prompt.join("\n"));
    Ok(json!({"input":request}))
}

fn invalid() -> RequestError {
    RequestError::new(Outcome::Unknown, Failure::InvalidResponse)
}

fn job_id(value: &Value) -> Result<&str> {
    value["id"]
        .as_str()
        .filter(|s| {
            !s.is_empty()
                && s.len() <= 256
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-_".contains(&b))
        })
        .ok_or_else(invalid)
}

fn secondary(root: &Url, job: &str, cancel: bool, ordinal: u32) -> Result<Operation> {
    let mut target = root.clone();
    target
        .path_segments_mut()
        .map_err(|_| ConfigError::Endpoint)?
        .pop()
        .extend([if cancel { "cancel" } else { "status" }, job]);
    Ok(Operation {
        purpose: Purpose::Inference,
        ordinal,
        method: if cancel {
            reqwest::Method::POST
        } else {
            reqwest::Method::GET
        },
        target,
        body: if cancel { b"{}".to_vec() } else { Vec::new() },
        accept: "application/json",
    })
}

fn merge_finish(raw: &mut Value, inner: &Value) -> std::result::Result<(), DecodeError> {
    check_complete(inner)?;
    if let Some(value) = inner.get("finish_reason") {
        if !value.is_string() || raw.get("finish_reason").is_some_and(|outer| outer != value) {
            return Err(DecodeError::Status);
        }
        raw["finish_reason"] = value.clone();
    }
    Ok(())
}

pub(super) fn document(mut raw: Value) -> std::result::Result<Value, DecodeError> {
    let mut out = raw["output"].take();
    if out.is_array() {
        if out.as_array().is_none_or(|items| items.len() != 1) {
            return Err(DecodeError::Identity);
        }
        out = out[0].take();
    }
    if !out["error"].is_null() || !raw["error"].is_null() || raw["status"] != "COMPLETED" {
        return Err(DecodeError::InvalidMessage);
    }
    if !out["usage"].is_null() {
        raw["usage"] = out["usage"].take();
    }
    merge_finish(&mut raw, &out)?;
    let mut text = out.as_str().map(String::from);
    if let Some(choices) = out["choices"].as_array() {
        let [choice] = choices.as_slice() else {
            return Err(DecodeError::Identity);
        };
        if choice
            .get("index")
            .is_some_and(|index| index.as_u64() != Some(0))
        {
            return Err(DecodeError::Identity);
        }
        merge_finish(&mut raw, choice)?;
        if let Some(message) = choice.get("message") {
            merge_finish(&mut raw, message)?;
            if message["role"] != "assistant" {
                return Err(DecodeError::Identity);
            }
            return chat_message(message.clone(), raw);
        }
        if let Some(tokens) = choice["tokens"].as_array() {
            text = Some(
                tokens
                    .iter()
                    .map(Value::as_str)
                    .collect::<Option<String>>()
                    .ok_or(DecodeError::InvalidMessage)?,
            );
        }
    }
    if text.is_none() {
        text = ["text", "generated_text", "output"]
            .iter()
            .find_map(|k| out[k].as_str().map(String::from));
    }
    let text = text.ok_or(DecodeError::InvalidMessage)?;
    chat_message(json!({"role":"assistant","content":text}), raw)
}

pub(super) async fn run<A: Authority>(
    client: &Client<A>,
    inv: &Invocation,
    ordinal: u32,
    mut payload: payload::Payload,
    cancel: &Cancellation,
) -> Result<(Value, Receipt)> {
    // The low eight bits identify an inference of a multi-part capability probe.
    // Subrequests have their own admission keys. The last group is reserved for cleanup.
    if ordinal > 255 {
        return Err(ConfigError::Identity.into());
    }
    let duration = client.timeout();
    payload.body["policy"] = json!({"executionTimeout":u64::try_from(duration.as_nanos().div_ceil(1_000_000))
        .map_err(|_|ConfigError::Definition)?.max(1000)});
    let root = payload.url.clone();
    let op = post(ordinal, payload)?;
    let (mut raw, mut receipt) = client
        .submit(inv, op, cancel)
        .await?
        .document(cancel)
        .await?;
    let job = job_id(&raw)?.to_string();
    let poll = async {
        let mut index = ordinal;
        while matches!(raw["status"].as_str(), Some("IN_QUEUE" | "IN_PROGRESS"))
            && raw["error"].is_null()
        {
            tokio::select! {
                biased;
                _=cancel.wait()=>return Err(RequestError::new(Outcome::Unknown,Failure::Cancelled)),
                _=sleep(Duration::from_millis(500))=>{}
            }
            index = index
                .checked_add(256)
                .filter(|n| *n < 0xffff_ff00)
                .ok_or_else(invalid)?;
            let op = secondary(&root, &job, false, index)?;
            let next = client
                .submit(inv, op, cancel)
                .await?
                .document(cancel)
                .await?;
            if job_id(&next.0)? != job {
                return Err(invalid());
            }
            (raw, receipt) = next;
        }
        Ok(())
    };
    let status = timeout(duration, poll)
        .await
        .unwrap_or_else(|_| Err(RequestError::new(Outcome::Unknown, Failure::Timeout)));
    if let Err(mut why) = status {
        // Never follow a job id returned by a poll. Even cleanup needs a new live authorization.
        let cleanup = async {
            let token = Cancellation::new();
            let op = secondary(&root, &job, true, 0xffff_ff00 | ordinal)?;
            let (value, _) = client
                .submit(inv, op, &token)
                .await?
                .document(&token)
                .await?;
            if job_id(&value)? != job || value["status"] != "CANCELLED" {
                return Err(invalid());
            }
            Ok(())
        };
        why.outcome = if matches!(
            timeout(duration.min(Duration::from_secs(3)), cleanup).await,
            Ok(Ok(()))
        ) {
            Outcome::Received
        } else {
            Outcome::Unknown
        };
        return Err(why);
    }
    if !matches!(
        raw["status"].as_str(),
        Some("COMPLETED" | "FAILED" | "CANCELLED" | "TIMED_OUT")
    ) {
        return Err(invalid());
    }
    Ok((raw, receipt))
}
