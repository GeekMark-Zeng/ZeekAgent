//! Negotiation is the only request that can select a different wire format.
//! Never reissue a tools/call after a rejection or uncertain outcome.
use super::*;
use base64::{Engine, engine::general_purpose::STANDARD};
use reqwest::header::HeaderValue;

pub(crate) const MODERN: &str = "2026-07-28";
pub(crate) const DISCOVER: &str = "server/discover";
const ROUTING_VERSION: &str = "io.modelcontextprotocol/protocolVersion";
const CLIENT_INFO: &str = "io.modelcontextprotocol/clientInfo";
const CAPABILITIES: &str = "io.modelcontextprotocol/clientCapabilities";

pub(super) fn stamp(params: &mut Value) {
    params["_meta"] = json!({
        ROUTING_VERSION: MODERN,
        CLIENT_INFO: {"name":"ZeekAgent","version":env!("CARGO_PKG_VERSION")},
        CAPABILITIES: {"elicitation":{"form":{},"url":{}}}
    });
}

/// Preserve names that would not round-trip through an ASCII header, including
/// a literal name which looks like an encoded field.
pub(crate) fn name_header(name: &str) -> Result<HeaderValue> {
    let safe = name.trim() == name
        && name.bytes().all(|b| (0x20..=0x7e).contains(&b))
        && !(name.starts_with("=?base64?") && name.ends_with("?="));
    let encoded;
    let text = if safe {
        name
    } else {
        encoded = format!("=?base64?{}?=", STANDARD.encode(name.as_bytes()));
        &encoded
    };
    HeaderValue::from_str(text).map_err(|_| Error::Protocol)
}

fn versions(data: &Value) -> Result<bool> {
    let list = data
        .as_array()
        .filter(|v| !v.is_empty() && v.len() <= 64)
        .ok_or(Error::Protocol)?;
    if list
        .iter()
        .any(|v| !v.as_str().is_some_and(|s| !s.is_empty() && s.len() <= 64))
    {
        return Err(Error::Protocol);
    }
    if list.iter().any(|v| v == MODERN) {
        return Ok(true);
    }
    if list
        .iter()
        .any(|v| VERSIONS.contains(&v.as_str().unwrap_or_default()))
    {
        return Ok(false);
    }
    Err(Error::Unsupported)
}

impl Session {
    pub(super) async fn discover(&mut self) -> Result<bool> {
        if !self.channel.discover_first() {
            return Ok(false);
        }
        self.sequence = self.sequence.checked_add(1).ok_or(Error::Limit)?;
        let mut params = json!({});
        stamp(&mut params);
        self.channel
            .send(json!({"jsonrpc":"2.0","method":DISCOVER,"id":self.sequence,"params":params}))
            .await?;
        let answer = self.channel.receive().await?;
        message(&answer)?;
        if answer["id"] != self.sequence
            || answer.get("method").is_some()
            || answer.get("result").is_some() == answer.get("error").is_some()
        {
            return Err(Error::Protocol);
        }
        if let Some(error) = answer.get("error") {
            if !error["message"].is_string() {
                return Err(Error::Protocol);
            }
            return match error["code"].as_i64() {
                Some(-32601 | -32600 | -32602 | -32002) => Ok(false),
                Some(-32022) if !versions(&error["data"]["supported"])? => Ok(false),
                Some(_) => Err(Error::Rejected),
                None => Err(Error::Protocol),
            };
        }
        let result = &answer["result"];
        if !versions(&result["supportedVersions"])? {
            return Ok(false);
        }
        if !result["capabilities"]["tools"].is_object()
            || result.get("resultType").is_some_and(|v| v != "complete")
            || result.get("inputRequests").is_some()
            || result.get("requestState").is_some()
        {
            return Err(Error::Protocol);
        }
        self.protocol = MODERN;
        self.channel.negotiated(MODERN);
        if result["capabilities"]["tools"]["listChanged"] == true {
            self.subscribe().await?;
        }
        Ok(true)
    }
}
