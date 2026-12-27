//! The generic and Cohere OCI chat APIs use different conversation and tool-result formats.
use std::collections::BTreeMap;

use super::*;

fn parts(items: &[Content]) -> Vec<Value> {
    items
        .iter()
        .map(|item| match item {
            Content::Text(text) => json!({"type":"TEXT","text":text}),
            Content::Image {
                media_type, bytes, ..
            } => {
                json!({"type":"IMAGE","imageUrl":{"url":image_url(media_type,bytes)}})
            }
        })
        .collect()
}

fn generic(request: &ModelRequest) -> Value {
    let mut messages = Vec::new();
    for message in &request.messages {
        messages.push(match message{
            Message::System(text)=>json!({"role":"SYSTEM","content":[{"type":"TEXT","text":text}]}),
            Message::RuntimeContext(text)=>json!({"role":"USER","content":[{"type":"TEXT","text":text}]}),
            Message::User(items)=>json!({"role":"USER","content":parts(items)}),
            Message::Assistant{text,calls}=>{
                let mut item=json!({"role":"ASSISTANT"});
                if !text.is_empty(){item["content"]=json!([{"type":"TEXT","text":text}]);}
                if !calls.is_empty(){
                    item["toolCalls"]=Value::Array(calls.iter().map(|call|json!({
                        "type":"FUNCTION","id":call.call_id,"name":call.name,"arguments":json!(call.arguments).to_string(),
                    })).collect());
                }
                item
            }
            Message::Tool{call_id,content,..}=>json!({"role":"TOOL","toolCallId":call_id,"content":parts(content)}),
        });
    }
    let mut body = json!({"apiFormat":"GENERIC","messages":messages});
    if !request.tools.is_empty() {
        body["tools"]=Value::Array(request.tools.iter().map(|tool|json!({
            "type":"FUNCTION","name":tool.name,"description":tool.description,"parameters":tool.parameters,
        })).collect());
    }
    body
}

fn cohere(request: &ModelRequest) -> Result<Value> {
    let mut history = Vec::new();
    let mut system = Vec::new();
    let mut tool_results = Vec::new();
    let mut pending = BTreeMap::new();
    let mut last_message = None;
    for item in &request.messages {
        match item {
            Message::System(line) if history.is_empty() => system.push(line.as_str()),
            Message::System(_) => return Err(ConfigError::Definition),
            Message::RuntimeContext(_) | Message::User(_) => {
                let line = match item {
                    Message::User(content) => text(content)?,
                    Message::RuntimeContext(line) => line.clone(),
                    _ => unreachable!(),
                };
                history.push(json!({"role":"USER","message":line}));
                last_message = Some(line);
            }
            Message::Assistant { text, calls } => {
                let mut record = json!({"role":"CHATBOT","message":text});
                if !calls.is_empty() {
                    record["toolCalls"] = Value::Array(
                        calls
                            .iter()
                            .map(|call| {
                                let value = json!({"name":call.name,"parameters":call.arguments});
                                pending.insert(&call.call_id, value.clone());
                                value
                            })
                            .collect(),
                    );
                }
                history.push(record);
            }
            Message::Tool {
                call_id, content, ..
            } => {
                let call = pending.remove(call_id).ok_or(ConfigError::Definition)?;
                let item = json!({"call":call,"outputs":[{"result":channels::tool_text(content)}]});
                history.push(json!({"role":"TOOL","toolResults":[item]}));
                tool_results.push(item);
            }
        }
    }
    if history.last().is_some_and(|entry| entry["role"] == "USER") {
        history.pop();
    }
    let mut body =
        json!({"apiFormat":"COHERE","message":last_message.ok_or(ConfigError::Definition)?});
    if !system.is_empty() {
        body["preambleOverride"] = json!(system.join("\n\n"));
    }
    if !tool_results.is_empty() {
        body["toolResults"] = json!(tool_results);
    }
    if !history.is_empty() {
        body["chatHistory"] = json!(history);
    }
    if !request.tools.is_empty() {
        let mut tools = Vec::new();
        for tool in &request.tools {
            let mut definitions = BTreeMap::new();
            let properties = tool
                .parameters
                .get("properties")
                .and_then(Value::as_object)
                .ok_or(ConfigError::Definition)?;
            let required = tool.parameters.get("required").and_then(Value::as_array);
            for (key, property) in properties {
                let kind = match property["type"].as_str() {
                    Some("string") => "str",
                    Some("integer") => "int",
                    Some("number") => "float",
                    Some("boolean") => "bool",
                    Some("object") => "dict",
                    Some("array") => "list",
                    _ => return Err(ConfigError::Capability),
                };
                definitions.insert(
                    key,
                    json!({"type":kind,
                        "description":property["description"].as_str().unwrap_or_default(),
                        "isRequired":required.is_some_and(|keys|keys.iter().any(|name|name==key)),
                    }),
                );
            }
            tools.push(json!({"name":tool.name,"description":tool.description,"parameterDefinitions":definitions}));
        }
        body["tools"] = json!(tools);
    }
    Ok(body)
}

pub(super) fn build(binding: &Binding, request: &ModelRequest, output: u64) -> Result<Value> {
    let config = &binding.definition().as_json()["oci"];
    let model = binding.model().ok_or(ConfigError::Profile)?;
    let mut body = if config["dialect"] == "cohere" {
        cohere(request)?
    } else {
        generic(request)
    };
    body["maxTokens"] = json!(output);
    body["isStream"] = json!(true);
    if let Some(effort) = &model.reasoning_effort {
        body["reasoningEffort"] = json!(effort);
    }
    if let OutputFormat::Schema {
        name,
        schema,
        strict,
    } = &request.output
    {
        if config["dialect"] == "cohere" {
            return Err(ConfigError::Capability);
        }
        let mut info = json!({"name":name,"schema":schema});
        set(&mut info, "isStrict", strict);
        body["responseFormat"] = json!({"type":"JSON_SCHEMA","jsonSchema":info});
    }
    let service = if model.name.starts_with("ocid1.generativeaiendpoint.") {
        json!({"servingType":"DEDICATED","endpointId":model.name})
    } else {
        json!({"servingType":"ON_DEMAND","modelId":model.name})
    };
    Ok(json!({"compartmentId":config["compartment_id"],"servingMode":service,"chatRequest":body}))
}
