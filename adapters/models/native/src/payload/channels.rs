use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

use super::*;

fn openai_blocks(parts: &[Content], responses: bool) -> Value {
    if let [Content::Text(t)] = parts {
        return json!(t);
    }
    Value::Array(
        parts
            .iter()
            .map(|part| match part {
                Content::Text(t) => {
                    json!({"type":if responses {"input_text"}else{"text"},"text":t})
                }
                Content::Image {
                    media_type,
                    bytes,
                    detail,
                } => {
                    let url = image_url(media_type, bytes);
                    let mut item = if responses {
                        json!({"type":"input_image","image_url":url})
                    } else {
                        json!({"type":"image_url","image_url":{"url":url}})
                    };
                    if let Some(quality) = detail.explicit() {
                        let target = if responses {
                            &mut item
                        } else {
                            &mut item["image_url"]
                        };
                        target["detail"] = json!(quality);
                    }
                    item
                }
            })
            .collect(),
    )
}

fn supported_breakpoint_model(name: &str) -> bool {
    let Some(version) = name.strip_prefix("gpt-") else {
        return false;
    };
    let (major, qualifier) = version
        .split_once('-')
        .map_or((version, None), |(n, q)| (n, Some(q)));
    if qualifier.is_some_and(|v| {
        v.is_empty()
            || !v
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b".-".contains(&b))
    }) {
        return false;
    }
    matches!(major, "5.6" | "5.7" | "5.8" | "5.9" | "6")
        || major
            .strip_prefix("6.")
            .is_some_and(|v| !v.is_empty() && v.bytes().all(|b| b.is_ascii_digit()))
}

fn mark_batches(items: &mut [Value]) {
    for i in 1..items.len() {
        if items[i]["type"] == "function_call_output"
            || items[i - 1]["type"] != "function_call_output"
        {
            continue;
        }
        let output = &mut items[i - 1]["output"];
        if let Some(value) = output.as_str()
            && !value.is_empty()
        {
            *output = json!([{"type":"input_text","text":value}]);
        }
        if let Some(last) = output.as_array_mut().and_then(|a| a.last_mut())
            && last["type"] == "input_text"
            && last.get("prompt_cache_breakpoint").is_none()
        {
            last["prompt_cache_breakpoint"] = json!({"mode":"explicit"});
        }
    }
}

pub(super) fn openai(binding: &Binding, request: &ModelRequest) -> Result<Vec<Value>> {
    let responses = binding.definition().route().protocol == Protocol::OpenaiResponses;
    let mistral = binding.definition().route().id == Some("chatmistralai");
    let wire_id = |id: &str| -> String {
        if !mistral || (id.len() == 9 && id.bytes().all(|b| b.is_ascii_alphanumeric())) {
            id.into()
        } else {
            format!("{:x}", Sha256::digest(id.as_bytes()))[..9].to_string()
        }
    };
    let mut wire_ids = BTreeSet::new();
    let mut items = Vec::new();
    let message = |role: &str, content: Value| {
        if responses {
            json!({"type":"message","role":role,"content":content})
        } else {
            json!({"role":role,"content":content})
        }
    };
    for entry in &request.messages {
        match entry {
            Message::System(s) => items.push(message("system", json!(s))),
            Message::RuntimeContext(s) => items.push(message("user", json!(s))),
            Message::User(parts) => items.push(message("user", openai_blocks(parts, responses))),
            Message::Assistant { text, calls } if responses => {
                if !text.is_empty() || calls.is_empty() {
                    items.push(message("assistant", json!(text)));
                }
                items.extend(calls.iter().map(|c| json!({
                    "type":"function_call","call_id":c.call_id,"name":c.name,"arguments":json!(c.arguments).to_string()
                })));
            }
            Message::Assistant { text, calls } => {
                let mut item = message("assistant", json!(text));
                if !calls.is_empty() {
                    if text.is_empty() {
                        item["content"] = Value::Null;
                    }
                    let mut batch = Vec::with_capacity(calls.len());
                    for c in calls {
                        let id = wire_id(&c.call_id);
                        if mistral && !wire_ids.insert(id.clone()) {
                            return Err(ConfigError::Definition);
                        }
                        batch.push(json!({"id":id,"type":"function",
                            "function":{"name":c.name,"arguments":json!(c.arguments).to_string()}
                        }));
                    }
                    item["tool_calls"] = Value::Array(batch);
                }
                items.push(item);
            }
            Message::Tool {
                call_id, content, ..
            } if responses => items.push(json!({
                "type":"function_call_output","call_id":call_id,"output":openai_blocks(content,true)
            })),
            Message::Tool {
                call_id, content, ..
            } => items.push(json!({
                "role":"tool","tool_call_id":wire_id(call_id),"content":openai_blocks(content,false)
            })),
        }
    }
    if responses
        && matches!(request.messages.last(), Some(Message::RuntimeContext(_)))
        && matches!(request.prompt_cache_retention, Parameter::Omitted)
        && binding.definition().as_json()["base_url"] == "https://api.openai.com/v1"
        && binding
            .model()
            .is_some_and(|m| supported_breakpoint_model(&m.name))
    {
        mark_batches(&mut items);
    }
    Ok(items)
}

pub(super) fn ollama(request: &ModelRequest) -> Result<Vec<Value>> {
    let mut items = Vec::new();
    let mut names = BTreeMap::new();
    for entry in &request.messages {
        match entry {
            Message::System(text) => items.push(json!({"role":"system","content":text})),
            Message::RuntimeContext(text) => items.push(json!({"role":"user","content":text})),
            Message::User(content) => {
                let mut images = Vec::new();
                let mut value = String::new();
                for part in content {
                    match part {
                        Content::Text(s) => value.push_str(s),
                        Content::Image { bytes, .. } => images.push(STANDARD.encode(bytes)),
                    }
                }
                let mut item = json!({"role":"user","content":value});
                if !images.is_empty() {
                    item["images"] = json!(images);
                }
                items.push(item);
            }
            Message::Assistant { text, calls } => {
                let mut item = json!({"role":"assistant","content":text});
                if !calls.is_empty() {
                    item["tool_calls"] = Value::Array(
                        calls
                            .iter()
                            .map(|c| {
                                names.insert(c.call_id.as_str(), c.name.as_str());
                                json!({"function":{"name":c.name,"arguments":c.arguments}})
                            })
                            .collect(),
                    );
                }
                items.push(item);
            }
            Message::Tool {
                call_id, content, ..
            } => {
                let name = names
                    .remove(call_id.as_str())
                    .ok_or(ConfigError::Definition)?;
                items.push(json!({"role":"tool","content":text(content)?,"tool_name":name}));
            }
        }
    }
    Ok(items)
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Blocks {
    Anthropic,
    Gemini,
    Bedrock,
}

impl Blocks {
    pub fn text(self, t: &str) -> Value {
        if self == Self::Anthropic {
            json!({"type":"text","text":t})
        } else {
            json!({"text":t})
        }
    }

    fn content(self, blocks: &[Content]) -> Vec<Value> {
        blocks.iter().map(|c|match c {
            Content::Text(t)=>self.text(t),
            Content::Image{media_type,bytes,..}=>match self{
                Self::Gemini=>json!({"inlineData":{"mimeType":media_type,"data":STANDARD.encode(bytes)}}),
                Self::Bedrock=>json!({"image":{"format":media_type.trim_start_matches("image/"),"source":{"bytes":STANDARD.encode(bytes)}}}),
                Self::Anthropic=>json!({"type":"image","source":{"type":"base64","media_type":media_type,"data":STANDARD.encode(bytes)}}),
            }
        }).collect()
    }

    fn group(self, items: &mut Vec<Value>, assistant: bool, parts: Vec<Value>) {
        let role = if assistant {
            if self == Self::Gemini {
                "model"
            } else {
                "assistant"
            }
        } else {
            "user"
        };
        let field = if self == Self::Gemini {
            "parts"
        } else {
            "content"
        };
        if let Some(last) = items.last_mut()
            && last["role"] == role
            && let Some(blocks) = last[field].as_array_mut()
        {
            blocks.extend(parts);
        } else {
            items.push(json!({"role":role,field:parts}));
        }
    }

    pub fn conversation(
        self,
        request: &ModelRequest,
        signatures: &[(&str, &str)],
    ) -> Result<(Vec<Value>, Vec<Value>)> {
        let mut system = Vec::new();
        let mut items = Vec::new();
        let mut names = BTreeMap::new();
        for message in &request.messages {
            match message {
                Message::System(t) if items.is_empty() => system.push(self.text(t)),
                Message::System(_) => return Err(ConfigError::Definition),
                Message::RuntimeContext(t) => self.group(&mut items, false, vec![self.text(t)]),
                Message::User(content) => self.group(&mut items, false, self.content(content)),
                Message::Assistant { text, calls } => {
                    let mut parts = Vec::new();
                    if !text.is_empty() {
                        parts.push(self.text(text));
                    }
                    for c in calls {
                        names.insert(&c.call_id, &c.name);
                        let value = match self {
                            Self::Bedrock => {
                                json!({"toolUse":{"toolUseId":c.call_id,"name":c.name,"input":c.arguments}})
                            }
                            Self::Anthropic => {
                                json!({"type":"tool_use","id":c.call_id,"name":c.name,"input":c.arguments})
                            }
                            Self::Gemini => {
                                let mut item = json!({"functionCall":{"id":c.call_id,"name":c.name,"args":c.arguments}});
                                if let Some((_, v)) =
                                    signatures.iter().find(|(id, _)| *id == c.call_id)
                                {
                                    item["thoughtSignature"] = json!(v);
                                }
                                item
                            }
                        };
                        parts.push(value);
                    }
                    self.group(&mut items, true, parts);
                }
                Message::Tool {
                    call_id,
                    content,
                    failed,
                } => {
                    let name = names.remove(call_id).ok_or(ConfigError::Definition)?;
                    let part = match self {
                        Self::Anthropic => json!({"type":"tool_result","tool_use_id":call_id,
                            "content":self.content(content),"is_error":failed}),
                        Self::Bedrock => {
                            json!({"toolResult":{"toolUseId":call_id,"content":self.content(content),
                            "status":if *failed{"error"}else{"success"}}})
                        }
                        Self::Gemini => {
                            let key = if *failed { "error" } else { "output" };
                            json!({"functionResponse":{"id":call_id,"name":name,"response":{key:text(content)?}}})
                        }
                    };
                    self.group(&mut items, false, vec![part]);
                }
            }
        }
        Ok((system, items))
    }
}
