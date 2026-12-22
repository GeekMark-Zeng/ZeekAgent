//! An input-required response is an interruption of the same tools/call.
//! A form is data for an explicit user decision, never an instruction, a
//! request to sample a model, or permission to resolve links or local files.
use super::{Error, Result};
use serde_json::{Value, json};
use url::Url;

pub const MAX_ROUNDS: u64 = 100;
const MAX_REQUESTS: usize = 100;
const MAX_FORM: usize = 256 * 1024;

pub struct Prompt {
    pub text: String,
    pub input_schema: Value,
    state: Option<String>,
}

pub struct Answer {
    responses: Value,
    state: Option<String>,
}

pub(crate) fn pair<'a>(value: &'a Value, wire: &str, field: &str) -> Result<&'a Value> {
    match (value.get(wire), value.get(field)) {
        (Some(a), Some(b)) if a != b => Err(Error::Protocol),
        (Some(v), _) | (_, Some(v)) => Ok(v),
        _ => Ok(&Value::Null),
    }
}

fn string(value: &Value, limit: usize) -> Result<&str> {
    value
        .as_str()
        .filter(|v| !v.trim().is_empty() && v.len() <= limit && !v.contains('\0'))
        .ok_or(Error::Protocol)
}

fn safe_name(key: &str) -> bool {
    !key.trim().is_empty()
        && key.len() <= 256
        && !key.chars().any(char::is_control)
        && !matches!(key, "__proto__" | "prototype" | "constructor")
}

fn sensitive(name: &str) -> bool {
    let folded: String = name
        .chars()
        .filter(char::is_ascii_alphanumeric)
        .flat_map(char::to_lowercase)
        .collect();
    [
        "password",
        "passwd",
        "passphrase",
        "privatekey",
        "apikey",
        "accesstoken",
        "refreshtoken",
        "clientsecret",
        "onetimecode",
        "credential",
        "authorization",
        "creditcard",
        "cardnumber",
        "securitycode",
    ]
    .iter()
    .any(|t| folded.contains(t))
        || folded.ends_with("token")
        || folded.ends_with("secret")
        || matches!(folded.as_str(), "pin" | "otp" | "cvv")
}

fn field(schema: &Value) -> Result<()> {
    let obj = schema.as_object().ok_or(Error::Protocol)?;
    if obj.keys().any(|key| {
        key.starts_with('$')
            || matches!(
                key.as_str(),
                "properties"
                    | "patternProperties"
                    | "additionalProperties"
                    | "dependentSchemas"
                    | "if"
                    | "then"
                    | "else"
                    | "allOf"
                    | "not"
                    | "writeOnly"
                    | "contentEncoding"
                    | "contentMediaType"
            )
    }) || schema["title"].as_str().is_some_and(sensitive)
        || schema["description"].as_str().is_some_and(sensitive)
        || schema["format"].as_str().is_some_and(sensitive)
    {
        return Err(Error::Unsupported);
    }
    match schema["type"].as_str() {
        Some("string" | "boolean" | "integer" | "number") => {}
        Some("array") if schema["items"]["type"] == "string" => {
            if !schema["items"]["enum"].is_array() && !schema["items"]["anyOf"].is_array() {
                return Err(Error::Protocol);
            }
        }
        _ => return Err(Error::Unsupported),
    }
    Ok(())
}

fn form(schema: &Value) -> Result<Value> {
    let mut local = super::model_schema(schema)?;
    let props = local["properties"].as_object_mut().ok_or(Error::Protocol)?;
    if props.len() > 100 {
        return Err(Error::Limit);
    }
    let mut remaining = MAX_FORM;
    for (key, entry) in props.iter_mut() {
        if !safe_name(key) || sensitive(key) {
            return Err(Error::Unsupported);
        }
        // Resolve only finite, field-local JSON pointers before embedding a
        // form in the response map. A reference cannot escape into a sibling
        // form and repeated references cannot amplify the input unboundedly.
        if entry.get("$ref").is_some() {
            let mut item = &*entry;
            for _ in 0..16 {
                let Some(pointer) = item.get("$ref") else {
                    break;
                };
                if !item.as_object().is_some_and(|o| o.len() == 1) {
                    return Err(Error::Unsupported);
                }
                let path = pointer
                    .as_str()
                    .and_then(|v| v.strip_prefix('#'))
                    .filter(|s| {
                        s.starts_with("/$defs/")
                            || s.starts_with("/definitions/")
                            || s.starts_with("/properties/")
                    })
                    .ok_or(Error::Unsupported)?;
                item = schema.pointer(path).ok_or(Error::Protocol)?;
            }
            if item.get("$ref").is_some() {
                return Err(Error::Protocol);
            }
            let size = serde_json::to_vec(item).map_err(|_| Error::Protocol)?.len();
            remaining = remaining.checked_sub(size).ok_or(Error::Limit)?;
            *entry = item.clone();
        }
        field(entry)?;
    }
    let props = local["properties"].as_object().ok_or(Error::Protocol)?;
    if local.get("required").is_some_and(|v| {
        v.as_array().is_none_or(|keys| {
            keys.iter()
                .any(|key| key.as_str().is_none_or(|k| !props.contains_key(k)))
        })
    }) {
        return Err(Error::Protocol);
    }
    // The supported elicitation contract is flat. Embedded schemas cannot
    // introduce remote or parent references, patterns, or hidden properties.
    let body = local.as_object_mut().ok_or(Error::Protocol)?;
    for key in ["$defs", "definitions"] {
        if body.remove(key).is_some_and(|v| !v.is_object()) {
            return Err(Error::Protocol);
        }
    }
    if body.keys().any(|s| {
        !matches!(
            s.as_str(),
            "type" | "properties" | "required" | "additionalProperties" | "title" | "description"
        )
    }) || body
        .get("additionalProperties")
        .is_some_and(|v| !v.is_boolean())
    {
        return Err(Error::Unsupported);
    }
    body.insert("additionalProperties".into(), json!(false));
    fn unsupported(v: &Value) -> bool {
        match v {
            Value::Object(o) => o.iter().any(|(k, n)| {
                k.starts_with('$')
                    || k == "writeOnly"
                    || matches!(k.as_str(), "description" | "title" | "format")
                        && n.as_str().is_some_and(sensitive)
                    || unsupported(n)
            }),
            Value::Array(a) => a.iter().any(unsupported),
            _ => false,
        }
    }
    if unsupported(&local) {
        return Err(Error::Unsupported);
    }
    Ok(local)
}

fn quoted(text: &str) -> String {
    // Render as a fenced quotation even when a peer sends Markdown links.
    format!("\n\n```text\n{}\n```", text.replace('`', "'"))
}

pub fn parse(value: &Value) -> Result<Option<Prompt>> {
    let marker = pair(value, "resultType", "result_type")?;
    let requests = pair(value, "inputRequests", "input_requests")?;
    let state = pair(value, "requestState", "request_state")?;
    if marker != "input_required" {
        if !requests.is_null() || !state.is_null() || (!marker.is_null() && marker != "complete") {
            return Err(Error::Protocol);
        }
        return Ok(None);
    }
    if !value["content"].is_null()
        || !value["structuredContent"].is_null()
        || !value["structured_content"].is_null()
        || !value["isError"].is_null()
        || !value["is_error"].is_null()
    {
        return Err(Error::Protocol);
    }
    let state = if state.is_null() {
        None
    } else {
        Some(string(state, 64 * 1024)?.to_owned())
    };
    let requests = requests
        .as_object()
        .filter(|v| !v.is_empty() && v.len() <= MAX_REQUESTS)
        .ok_or(Error::Protocol)?;
    let mut fields = json!({});
    let mut labels = Vec::new();
    let mut prompt = String::from(
        "The approved MCP tool requests a decision. Send only non-sensitive information.",
    );
    for (name, request) in requests {
        if !safe_name(name) || request["method"] != "elicitation/create" {
            return Err(Error::Unsupported);
        }
        let params = &request["params"];
        let message = string(&params["message"], 4096)?;
        let schema = pair(params, "requestedSchema", "requested_schema")?;
        if !params["task"].is_null() {
            return Err(Error::Unsupported);
        }
        let mut accept = json!({"type":"object","title":"Confirm","properties":{"action":{"const":"accept"}},
            "required":["action"],"additionalProperties":false});
        let mode = match params.get("mode") {
            Some(v) => v.as_str().ok_or(Error::Protocol)?,
            None => "form",
        };
        match mode {
            "form" if params["url"].is_null() => {
                accept["properties"]["content"] = form(schema)?;
                accept["required"] = json!(["action", "content"]);
                prompt.push_str(&quoted(&format!("{name} - {message}")));
            }
            "url" if schema.is_null() => {
                let link = string(&params["url"], 4096)?;
                let parsed = Url::parse(link).map_err(|_| Error::Protocol)?;
                if parsed.scheme() != "https"
                    || parsed.host_str().is_none()
                    || !parsed.username().is_empty()
                    || parsed.password().is_some()
                    || link.chars().any(char::is_control)
                {
                    return Err(Error::Unsupported);
                }
                prompt.push_str(&quoted(&format!("{name} - {message}\n{link}")));
            }
            _ => return Err(Error::Unsupported),
        }
        if prompt.len() > 64 * 1024 {
            return Err(Error::Limit);
        }
        // An untouched form must never imply consent.
        let alternative = |title: &str, action: &str| {
            json!({"type":"object","title":title,
            "properties":{"action":{"const":action}},"required":["action"],"additionalProperties":false})
        };
        fields[name] = json!({"discriminator":{"propertyName":"action"},
            "oneOf":[alternative("Reject","decline"),alternative("Cancel","cancel"),accept]});
        labels.push(name);
    }
    let response = json!({"type":"object","required":["responses"],"additionalProperties":false,
        "properties":{"responses":{"type":"object","properties":fields,"required":labels,"additionalProperties":false}}});
    validate_schema(&response)?;
    let input_schema = json!({"type":"object","required":["content_blocks"],"properties":{
        "content_blocks":{"type":"array","minItems":1,"maxItems":1,"items":{"type":"object","required":["type","text"],
            "properties":{"type":{"const":"text"},"text":{"type":"string","minLength":1,"maxLength":16384}}}},
        "attachments":{"type":"array","maxItems":0},"mentioned_agents":{"type":"array","maxItems":0},
        "selected_skill_ids":{"type":"array","maxItems":0}
    },"x-zeek-mcp-resume-schema":response});
    Ok(Some(Prompt {
        text: prompt,
        input_schema,
        state,
    }))
}

fn validate_schema(schema: &Value) -> Result<jsonschema::Validator> {
    if serde_json::to_vec(schema)
        .map_err(|_| Error::Protocol)?
        .len()
        > MAX_FORM
    {
        return Err(Error::Limit);
    }
    jsonschema::options()
        .with_draft(jsonschema::Draft::Draft202012)
        .build(schema)
        .map_err(|_| Error::Protocol)
}

pub fn validate_answer(schema: &Value, body: &Value) -> Result<Value> {
    let blocks = body["content_blocks"]
        .as_array()
        .filter(|b| b.len() == 1)
        .ok_or(Error::Protocol)?;
    if blocks[0]["type"] != "text"
        || ["attachments", "mentioned_agents", "selected_skill_ids"]
            .iter()
            .any(|k| {
                body.get(k)
                    .is_some_and(|v| v.as_array().is_none_or(|a| !a.is_empty()))
            })
    {
        return Err(Error::Protocol);
    }
    let text = string(&blocks[0]["text"], 65536)?;
    if text.chars().count() > 16384 {
        return Err(Error::Limit);
    }
    let parsed = zeekagent_domain::strict_json(text).map_err(|_| Error::Protocol)?;
    let declared = super::model_schema(&schema["x-zeek-mcp-resume-schema"])?;
    if !validate_schema(&declared)?.is_valid(&parsed) {
        return Err(Error::Protocol);
    }
    Ok(parsed)
}

impl Prompt {
    pub fn answer(self, body: &Value) -> Result<Answer> {
        let value = validate_answer(&self.input_schema, body)?;
        Ok(Answer {
            responses: value["responses"].clone(),
            state: self.state,
        })
    }
}

impl Answer {
    pub(crate) fn add_to(&self, params: &mut Value) {
        params["inputResponses"] = self.responses.clone();
        if let Some(state) = &self.state {
            params["requestState"] = json!(state);
        }
    }
}
