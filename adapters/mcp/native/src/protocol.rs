//! A single owner serializes requests on one connection. Discovery and tool
//! execution are separate: a refreshed catalog never grants itself approval.
use super::{Error, LIMIT, Result, digest, elicitation};
use serde_json::{Value, json};
pub(super) mod discovery;
mod notifications;
use discovery::MODERN;
use std::{
    collections::{BTreeMap, BTreeSet},
    future::Future,
    pin::Pin,
};

pub type Pending<'a, T> = Pin<Box<dyn Future<Output = Result<T>> + Send + 'a>>;

pub trait Channel: Send {
    fn available(&self) -> bool {
        true
    }
    /// Classic SSE and embedded handshake-only transports keep their existing protocol.
    fn discover_first(&self) -> bool {
        false
    }
    fn rotate_bearer(&mut self, _token: &str) -> Result<()> {
        Err(Error::Unsupported)
    }
    fn send(&mut self, request: Value) -> Pending<'_, ()>;
    fn receive(&mut self) -> Pending<'_, Value>;
    fn background(&self) -> bool {
        false
    }
    fn supports_cancellation(&self) -> bool {
        false
    }
    fn try_receive(&mut self) -> Result<Option<Value>> {
        Ok(None)
    }
    fn watch(&mut self) -> Pending<'_, ()> {
        Box::pin(async { Ok(()) })
    }
    fn listen(&mut self, request: Value) -> Pending<'_, Value> {
        Box::pin(async move {
            self.send(request).await?;
            self.receive().await
        })
    }
    fn negotiated(&mut self, _protocol: &'static str) {}
    fn close(&mut self) -> Pending<'_, ()> {
        Box::pin(async { Ok(()) })
    }
    fn abort(&mut self) -> Pending<'_, ()> {
        Box::pin(async { Ok(()) })
    }
}

const VERSIONS: &[&str] = &["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const NOTIFICATIONS: usize = 256;
const MAX_PAGES: usize = 128;
const SCHEMA_BYTES: usize = 256 * 1024;

struct Validator {
    input: jsonschema::Validator,
    output: Option<jsonschema::Validator>,
}

pub struct Session {
    channel: Box<dyn Channel>,
    protocol: &'static str,
    sequence: u64,
    changed: bool,
    notices: notifications::Notices,
    tools: Vec<Value>,
    digest: String,
    schema: BTreeMap<String, Validator>,
    max_tools: usize,
}

fn local(schema: &Value, depth: u32) -> bool {
    if depth > 48 {
        return false;
    }
    match schema {
        Value::Object(fields) => fields.iter().all(|(key, value)| match key.as_str() {
            "$id" | "$dynamicRef" | "$recursiveRef" => false,
            "$schema" => depth == 0 && value == "https://json-schema.org/draft/2020-12/schema",
            "$ref" => value.as_str().is_some_and(|v| v.starts_with("#/")),
            _ => local(value, depth + 1),
        }),
        Value::Array(values) => values.iter().all(|v| local(v, depth + 1)),
        _ => true,
    }
}

pub fn model_schema(schema: &Value) -> Result<Value> {
    checked_schema(schema, true)
}

/// Validate an approved catalog entry without opening a transport.
pub fn accepts_arguments(schema: &Value, arguments: &Value) -> Result<bool> {
    Ok(validator(schema, true)?.is_valid(arguments))
}

fn checked_schema(schema: &Value, object_only: bool) -> Result<Value> {
    if !schema.is_object() || object_only && schema["type"] != "object" || !local(schema, 0) {
        return Err(Error::Protocol);
    }
    if serde_json::to_vec(schema)
        .map_err(|_| Error::Protocol)?
        .len()
        > SCHEMA_BYTES
    {
        return Err(Error::Limit);
    }
    let mut model = schema.clone();
    model
        .as_object_mut()
        .ok_or(Error::Protocol)?
        .remove("$schema");
    Ok(model)
}

fn validator(schema: &Value, object_only: bool) -> Result<jsonschema::Validator> {
    let checked = checked_schema(schema, object_only)?;
    jsonschema::options()
        .with_draft(jsonschema::Draft::Draft202012)
        .build(&checked)
        .map_err(|_| Error::Protocol)
}

fn message(value: &Value) -> Result<()> {
    if value["jsonrpc"] != "2.0" || !value.is_object() {
        return Err(Error::Protocol);
    }
    if serde_json::to_vec(value)
        .map_err(|_| Error::Protocol)?
        .len()
        > LIMIT
    {
        return Err(Error::Limit);
    }
    Ok(())
}

fn normalize(tool: &Value) -> Result<(String, Value)> {
    let name = tool["name"]
        .as_str()
        .filter(|v| !v.trim().is_empty() && v.len() <= 128 && !v.chars().any(char::is_control))
        .ok_or(Error::Protocol)?;
    if !tool["inputSchema"].is_object()
        || !tool["outputSchema"].is_null() && !tool["outputSchema"].is_object()
        || tool.get("description").is_some_and(|v| !v.is_string())
        || tool.get("annotations").is_some_and(|v| !v.is_object())
        || tool.get("_meta").is_some_and(|v| !v.is_object())
    {
        return Err(Error::Protocol);
    }
    let mut data = json!({"name":name,"input_schema":tool["inputSchema"],"output_schema":tool["outputSchema"],
        "description":tool["description"].as_str().unwrap_or(""),
        "annotations":tool.get("annotations").cloned().unwrap_or_else(||json!({}))});
    // Unknown tool metadata affects the approval identity even when it is not
    // offered to the model. Never interpret it as trusted policy.
    data["definition_digest"] = json!(digest(tool)?);
    Ok((name.into(), data))
}

impl Session {
    pub fn available(&self) -> bool {
        self.channel.available()
    }

    pub async fn start(channel: Box<dyn Channel>, max_tools: usize) -> Result<Self> {
        if max_tools == 0 {
            return Err(Error::Limit);
        }
        let mut session = Self {
            channel,
            protocol: VERSIONS[0],
            sequence: 0,
            changed: true,
            notices: notifications::Notices::default(),
            tools: vec![],
            digest: String::new(),
            schema: BTreeMap::new(),
            max_tools,
        };
        if session.discover().await? {
            session.refresh().await?;
            return Ok(session);
        }
        let answer = session
            .request(
                "initialize",
                json!({"protocolVersion":VERSIONS[0],"capabilities":{},
            "clientInfo":{"name":"ZeekAgent","version":env!("CARGO_PKG_VERSION")}}),
            )
            .await?;
        session.protocol = VERSIONS
            .iter()
            .copied()
            .find(|v| answer["protocolVersion"] == *v)
            .ok_or(Error::Unsupported)?;
        if !answer["capabilities"]["tools"].is_object()
            || !answer["serverInfo"]["name"].is_string()
            || !answer["serverInfo"]["version"].is_string()
        {
            return Err(Error::Protocol);
        }
        session.channel.negotiated(session.protocol);
        session
            .channel
            .send(json!({"jsonrpc":"2.0","method":"notifications/initialized"}))
            .await?;
        if answer["capabilities"]["tools"]["listChanged"] == true {
            session.channel.watch().await?;
        }
        session.refresh().await?;
        Ok(session)
    }

    pub fn tools(&self) -> &[Value] {
        &self.tools
    }
    pub fn rotate_bearer(&mut self, token: &str) -> Result<()> {
        self.channel.rotate_bearer(token)
    }
    pub fn digest(&self) -> &str {
        &self.digest
    }
    pub fn protocol(&self) -> &'static str {
        self.protocol
    }
    pub fn changed(&self) -> bool {
        self.changed
    }
    pub async fn close(&mut self) -> Result<()> {
        self.channel.close().await
    }
    pub async fn abort(&mut self) -> Result<()> {
        self.channel.abort().await
    }

    async fn signal(&mut self, value: &Value) -> Result<()> {
        self.notices.validate(value)?;
        let Some(method) = value["method"].as_str() else {
            return Err(Error::Protocol);
        };
        if value.get("result").is_some()
            || value.get("error").is_some()
            || value
                .get("params")
                .is_some_and(|v| !v.is_object() && !v.is_array())
        {
            return Err(Error::Protocol);
        }
        if let Some(id) = value.get("id") {
            if !id.is_string() && !id.is_i64() {
                return Err(Error::Protocol);
            }
            let reply = if method == "ping" {
                json!({"jsonrpc":"2.0","id":id,"result":{}})
            } else {
                json!({"jsonrpc":"2.0","id":id,"error":{"code":-32601,"message":"Unsupported request"}})
            };
            self.channel.send(reply).await?;
        } else if method == "notifications/tools/list_changed" {
            self.changed = true;
        } else if !method.starts_with("notifications/") {
            return Err(Error::Protocol);
        }
        Ok(())
    }

    async fn request(&mut self, method: &str, mut params: Value) -> Result<Value> {
        self.sequence = self.sequence.checked_add(1).ok_or(Error::Limit)?;
        if self.protocol == MODERN {
            discovery::stamp(&mut params);
        }
        let outgoing = json!({"jsonrpc":"2.0","method":method,"id":self.sequence,"params":params});
        message(&outgoing)?;
        self.channel.send(outgoing).await?;
        if method == "tools/call" && self.channel.supports_cancellation() {
            self.notices.sent(self.sequence);
        }
        for _ in 0..NOTIFICATIONS {
            let mut value = self.channel.receive().await?;
            message(&value)?;
            if self.notices.late_reply(&value) {
                continue;
            }
            if value.get("method").is_some() {
                if self.protocol == MODERN && value.get("id").is_some() {
                    return Err(Error::Unsupported);
                }
                self.signal(&value).await?;
                continue;
            }
            if value["id"] != self.sequence
                || value.get("result").is_some() == value.get("error").is_some()
            {
                return Err(Error::Protocol);
            }
            if let Some(error) = value.get("error") {
                if !error["code"].is_i64() || !error["message"].is_string() {
                    return Err(Error::Protocol);
                }
                return Err(Error::Rejected);
            }
            if !value["result"].is_object() {
                return Err(Error::Protocol);
            }
            return Ok(value["result"].take());
        }
        Err(Error::Limit)
    }

    pub async fn refresh(&mut self) -> Result<bool> {
        self.process_notices().await?;
        self.changed = false;
        let mut definitions = BTreeMap::new();
        let mut cursors = BTreeSet::new();
        let mut params = json!({});
        let mut size = 0usize;
        for _ in 0..MAX_PAGES {
            let answer = self.request("tools/list", params).await?;
            if self.changed {
                return Err(Error::Catalog);
            }
            for tool in answer["tools"].as_array().ok_or(Error::Protocol)? {
                if definitions.len() >= self.max_tools {
                    return Err(Error::Limit);
                }
                size = size
                    .checked_add(serde_json::to_vec(tool).map_err(|_| Error::Protocol)?.len())
                    .ok_or(Error::Limit)?;
                if size > LIMIT {
                    return Err(Error::Limit);
                }
                let (name, data) = normalize(tool)?;
                if definitions.insert(name, data).is_some() {
                    return Err(Error::Catalog);
                }
            }
            if !answer["nextCursor"].is_null() {
                let cursor = answer["nextCursor"]
                    .as_str()
                    .filter(|v| !v.is_empty() && v.len() <= 4096)
                    .ok_or(Error::Protocol)?;
                if !cursors.insert(cursor.to_string()) {
                    return Err(Error::Catalog);
                }
                params = json!({"cursor":cursor});
                continue;
            }
            let tools: Vec<_> = definitions.into_values().collect();
            let revision = digest(&json!(tools))?;
            if revision == self.digest {
                return Ok(false);
            }
            let mut schema = BTreeMap::new();
            for tool in &tools {
                let input = validator(&tool["input_schema"], true)?;
                let output = tool["output_schema"]
                    .is_object()
                    .then(|| validator(&tool["output_schema"], self.protocol != MODERN))
                    .transpose()?;
                schema.insert(
                    tool["name"].as_str().ok_or(Error::Protocol)?.to_owned(),
                    Validator { input, output },
                );
            }
            self.digest = revision;
            self.tools = tools;
            self.schema = schema;
            return Ok(true);
        }
        Err(Error::Limit)
    }

    pub fn accepts(&self, expected: &str, name: &str, arguments: &Value) -> Result<()> {
        if self.changed || expected != self.digest {
            return Err(Error::Catalog);
        }
        if !arguments.is_object()
            || !self
                .schema
                .get(name)
                .ok_or(Error::Catalog)?
                .input
                .is_valid(arguments)
        {
            return Err(Error::Rejected);
        }
        Ok(())
    }

    pub async fn invoke(&mut self, expected: &str, name: &str, arguments: Value) -> Result<Value> {
        self.invoke_inner(expected, name, arguments, None, false)
            .await
    }

    pub async fn invoke_round(
        &mut self,
        expected: &str,
        name: &str,
        arguments: Value,
        answer: Option<&elicitation::Answer>,
    ) -> Result<Value> {
        self.invoke_inner(expected, name, arguments, answer, true)
            .await
    }

    async fn invoke_inner(
        &mut self,
        expected: &str,
        name: &str,
        arguments: Value,
        answer: Option<&elicitation::Answer>,
        interactive: bool,
    ) -> Result<Value> {
        self.accepts(expected, name, &arguments)?;
        let mut params = json!({"name":name,"arguments":arguments});
        if let Some(prior) = answer {
            prior.add_to(&mut params);
        }
        let outcome = self.request("tools/call", params).await;
        self.notices.finished();
        let result = outcome?;
        if elicitation::parse(&result)?.is_some() {
            return if interactive {
                Ok(result)
            } else {
                Err(Error::Unsupported)
            };
        }
        let check = self
            .schema
            .get(name)
            .ok_or(Error::Protocol)?
            .output
            .as_ref();
        terminal_inner(&result, check)
    }
}

/// Reconciliation accepts the SDK's field names as well as the wire aliases.
/// A terminal receipt and a request for input are mutually exclusive.
pub fn terminal(result: &Value, schema: &Value) -> Result<Value> {
    if elicitation::parse(result)?.is_some() {
        return Err(Error::Protocol);
    }
    // The output schema here was pinned after the corresponding version's
    // discovery rules. Replay validates the actual JSON value against it.
    let check = (!schema.is_null())
        .then(|| validator(schema, false))
        .transpose()?;
    terminal_inner(result, check.as_ref())
}

fn terminal_inner(result: &Value, check: Option<&jsonschema::Validator>) -> Result<Value> {
    let failed = elicitation::pair(result, "isError", "is_error")?;
    if (result.get("isError").is_some() || result.get("is_error").is_some()) && !failed.is_boolean()
    {
        return Err(Error::Protocol);
    }
    if failed == true {
        return Err(Error::Rejected);
    }
    let content = result["content"].as_array().ok_or(Error::Protocol)?;
    if content.iter().any(|item| match item["type"].as_str() {
        Some("text") => !item["text"].is_string(),
        Some("image" | "audio") => !item["data"].is_string() || !item["mimeType"].is_string(),
        Some("resource_link") => !item["uri"].is_string(),
        Some("resource") => !item["resource"]["uri"].is_string(),
        _ => true,
    }) {
        return Err(Error::Protocol);
    }
    let structured = elicitation::pair(result, "structuredContent", "structured_content")?;
    if let Some(check) = check
        && ((result.get("structuredContent").is_none()
            && result.get("structured_content").is_none())
            || !check.is_valid(structured))
    {
        return Err(Error::Protocol);
    }
    Ok(json!({"content":content,"structuredContent":structured}))
}
