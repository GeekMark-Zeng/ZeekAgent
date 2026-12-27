use super::channels::Blocks;
use super::*;

// Responses may make optional fields mandatory when strict is omitted. Preserve
// the tool's declared required subset, including nested edit/selector objects.
fn has_optional_inputs(schema: &serde_json::Map<String, Value>) -> bool {
    let optional = schema
        .get("properties")
        .and_then(Value::as_object)
        .is_some_and(|props| {
            schema
                .get("required")
                .and_then(Value::as_array)
                .is_some_and(|required| {
                    props
                        .keys()
                        .any(|key| !required.iter().any(|name| name == key))
                })
                || props
                    .values()
                    .any(|value| value.as_object().is_some_and(has_optional_inputs))
        });
    optional
        || schema
            .get("items")
            .and_then(Value::as_object)
            .is_some_and(has_optional_inputs)
        || ["anyOf", "oneOf", "allOf"].iter().any(|key| {
            schema
                .get(*key)
                .and_then(Value::as_array)
                .is_some_and(|variants| {
                    variants
                        .iter()
                        .any(|branch| branch.as_object().is_some_and(has_optional_inputs))
                })
        })
        || schema
            .get("$defs")
            .and_then(Value::as_object)
            .is_some_and(|definitions| {
                definitions
                    .values()
                    .any(|v| v.as_object().is_some_and(has_optional_inputs))
            })
}

fn tools(request: &ModelRequest, profile: &ModelProfile, protocol: Protocol) -> Result<Vec<Value>> {
    let mut list = Vec::new();
    for tool in &request.tools {
        let mut spec = json!({"name":tool.name,"description":tool.description});
        if matches!(tool.strict, Parameter::Value(true)) && !profile.structured_output {
            return Err(ConfigError::Capability);
        }
        if !matches!(tool.strict, Parameter::Omitted)
            && !matches!(
                protocol,
                Protocol::OpenaiResponses
                    | Protocol::OpenaiChat
                    | Protocol::AnthropicMessages
                    | Protocol::AnthropicVertex
            )
        {
            return Err(ConfigError::Capability);
        }
        match protocol {
            Protocol::AnthropicMessages | Protocol::AnthropicVertex => {
                spec["input_schema"] = json!(tool.parameters);
                set(&mut spec, "strict", &tool.strict);
                list.push(spec);
            }
            Protocol::BedrockConverse => {
                spec["inputSchema"] = json!({"json":tool.parameters});
                list.push(json!({"toolSpec":spec}));
            }
            _ => {
                spec["parameters"] = json!(tool.parameters);
                set(&mut spec, "strict", &tool.strict);
                match protocol {
                    Protocol::OpenaiResponses => {
                        spec["type"] = json!("function");
                        if matches!(tool.strict, Parameter::Omitted)
                            && (!profile.structured_output || has_optional_inputs(&tool.parameters))
                        {
                            spec["strict"] = json!(false);
                        }
                        list.push(spec);
                    }
                    Protocol::GoogleGenai | Protocol::GoogleVertex => list.push(spec),
                    _ => list.push(json!({"type":"function","function":spec})),
                }
            }
        }
    }
    Ok(list)
}

fn openai_options(body: &mut Value, request: &ModelRequest, protocol: Protocol) {
    let responses = protocol == Protocol::OpenaiResponses;
    match &request.tool_choice {
        ToolChoice::Auto => {}
        ToolChoice::None => body["tool_choice"] = json!("none"),
        ToolChoice::Required => body["tool_choice"] = json!("required"),
        ToolChoice::Named(name) => {
            body["tool_choice"] = if responses {
                json!({"type":"function","name":name})
            } else {
                json!({"type":"function","function":{"name":name}})
            }
        }
    }
    set(body, "parallel_tool_calls", &request.parallel_tool_calls);
    set(
        body,
        "prompt_cache_retention",
        &request.prompt_cache_retention,
    );
    match &request.output {
        OutputFormat::Text => {}
        OutputFormat::Json => body["response_format"] = json!({"type":"json_object"}),
        OutputFormat::Schema {
            name,
            schema,
            strict,
        } => {
            let mut value = json!({"name":name,"schema":schema});
            set(&mut value, "strict", strict);
            if responses {
                value["type"] = json!("json_schema");
                if matches!(strict, Parameter::Omitted) && has_optional_inputs(schema) {
                    value["strict"] = json!(false);
                }
                body["text"] = json!({"format":value});
            } else {
                body["response_format"] = json!({"type":"json_schema","json_schema":value});
            }
        }
    }
}

fn chat(
    binding: &Binding,
    profile: &ModelProfile,
    request: &ModelRequest,
    output: u64,
    tools: Vec<Value>,
) -> Result<Value> {
    let def = binding.definition();
    let selected = def.route();
    let id = selected.id.unwrap_or_default();
    let raw = def.as_json();
    let mut body = json!({"model":profile.name,"stream":true});
    if !tools.is_empty() {
        body["tools"] = json!(tools);
    }
    if selected.protocol == Protocol::OpenaiResponses {
        body["store"] = json!(false);
        body["input"] = json!(channels::openai(binding, request)?);
        body["max_output_tokens"] = json!(output);
        if let Some(effort) = &profile.reasoning_effort {
            if id == "chatperplexity" {
                body["reasoning_effort"] = json!(effort);
            } else {
                body["reasoning"] = json!({"effort":effort});
            }
        }
    } else {
        body["messages"] = json!(channels::openai(binding, request)?);
        let token_name = if selected.legacy_worker_required
            && !matches!(id, "chatpredictionguard" | "azureaichatcompletionsmodel")
        {
            "max_tokens"
        } else {
            "max_completion_tokens"
        };
        body[token_name] = json!(output);
        if !matches!(
            id,
            "chatmistralai"
                | "chatdoubleword"
                | "chatsarvam"
                | "chatabso"
                | "chatcohere"
                | "chatkinetica"
                | "chatwatsonx"
                | "chatai21"
        ) {
            body["stream_options"] = json!({"include_usage":true});
        }
        if let Some(effort) = &profile.reasoning_effort {
            match id {
                "chatopenrouter" => body["reasoning"] = json!({"effort":effort}),
                "chatcohere" => {
                    let mode = match effort.as_str() {
                        "enabled" => "enabled",
                        "none" => "disabled",
                        _ => return Err(ConfigError::Capability),
                    };
                    body["thinking"] = json!({"type":mode});
                }
                "chatcerebras"
                    if !matches!(effort.as_str(), "low" | "medium" | "high" | "none") =>
                {
                    return Err(ConfigError::Capability);
                }
                _ => body["reasoning_effort"] = json!(effort),
            }
        }
        match id {
            "chatabso" => {
                body.as_object_mut().unwrap().remove("model");
                body["fastModel"] = raw["abso"]["fast_model"].clone();
                body["slowModel"] = raw["abso"]["slow_model"].clone();
                body["stream"] = json!(false);
            }
            "chatkinetica" => {
                body.as_object_mut().unwrap().remove("stream");
            }
            "chatwatsonx" => {
                let cfg = &raw["watsonx"];
                body.as_object_mut().unwrap().remove("model");
                body.as_object_mut().unwrap().remove("stream");
                if cfg["mode"] == "foundation" {
                    body["model_id"] = json!(profile.name);
                    for k in ["project_id", "space_id"] {
                        if !cfg[k].is_null() {
                            body[k] = cfg[k].clone();
                        }
                    }
                }
            }
            _ => {}
        }
    }
    openai_options(&mut body, request, selected.protocol);
    if selected.protocol == Protocol::CohereChat {
        match request.tool_choice {
            ToolChoice::None => body["tool_choice"] = json!("NONE"),
            ToolChoice::Required => body["tool_choice"] = json!("REQUIRED"),
            ToolChoice::Named(_) => return Err(ConfigError::Capability),
            ToolChoice::Auto => (),
        }
    }
    if let OutputFormat::Schema { schema, strict, .. } = &request.output {
        match id {
            "chatgroq" => {
                body["stream"] = json!(false);
                body.as_object_mut().unwrap().remove("stream_options");
            }
            "chatcohere" | "chathuggingface" => {
                if !matches!(strict, Parameter::Omitted) {
                    return Err(ConfigError::Capability);
                }
                let key = if id == "chatcohere" {
                    "schema"
                } else {
                    "value"
                };
                body["response_format"] = json!({"type":"json_object",key:schema});
            }
            _ => (),
        }
    }
    Ok(body)
}

pub(super) fn model(
    binding: &Binding,
    profile: &ModelProfile,
    request: &ModelRequest,
    signatures: &[(&str, &str)],
) -> Result<Value> {
    let protocol = binding.definition().route().protocol;
    if protocol == Protocol::KalibrRouter {
        if binding.dependencies().is_empty() {
            return Err(ConfigError::Identity);
        }
        return Ok(json!({
            "goal":binding.definition().as_json()["kalibr"]["goal"],"task_risk_level":"low",
            "candidate_model_ids":binding.dependencies().keys().collect::<Vec<_>>(),
        }));
    }
    let output = request
        .max_output_tokens
        .unwrap_or(profile.max_output_tokens);
    if protocol == Protocol::OciChat {
        if !matches!(request.tool_choice, ToolChoice::Auto)
            || request
                .tools
                .iter()
                .any(|tool| !matches!(tool.strict, Parameter::Omitted))
        {
            return Err(ConfigError::Capability);
        }
        return oci::build(binding, request, output);
    }
    let list = tools(request, profile, protocol)?;
    let effort = &profile.reasoning_effort;
    let name = &profile.name;
    if matches!(
        protocol,
        Protocol::OpenaiChat
            | Protocol::OpenaiResponses
            | Protocol::CohereChat
            | Protocol::KineticaSql
            | Protocol::ContextualGenerate
            | Protocol::RunpodJobs
            | Protocol::WatsonxChat
            | Protocol::OciDeployment
    ) {
        return crate::special::body(protocol, chat(binding, profile, request, output, list)?);
    }
    if protocol != Protocol::BedrockConverse && !matches!(request.tool_choice, ToolChoice::Auto) {
        return Err(ConfigError::Capability);
    }
    let schema = match &request.output {
        OutputFormat::Schema {
            schema,
            strict: Parameter::Omitted,
            ..
        } => Some(schema),
        OutputFormat::Text => None,
        _ => return Err(ConfigError::Capability),
    };
    match protocol {
        Protocol::AnthropicMessages | Protocol::AnthropicVertex => {
            let (system, messages) = Blocks::Anthropic.conversation(request, signatures)?;
            let mut body = json!({"messages":messages,"max_tokens":output,"stream":true});
            if protocol == Protocol::AnthropicMessages {
                body["model"] = json!(name);
            } else {
                body["anthropic_version"] = json!("vertex-2023-10-16");
            }
            if !system.is_empty() {
                body["system"] = json!(system);
            }
            if !list.is_empty() {
                body["tools"] = json!(list);
            }
            if let Some(value) = effort {
                body["output_config"]["effort"] = json!(value);
            }
            if let Some(s) = schema {
                body["output_config"]["format"] = json!({"type":"json_schema","schema":s});
            }
            Ok(body)
        }
        Protocol::OllamaChat => {
            let context = profile
                .input_capacity(output)
                .and_then(|v| v.checked_add(output))
                .ok_or(ConfigError::Profile)?;
            let mut body = json!({"model":name,"messages":channels::ollama(request)?,"stream":true,
                "options":{"num_predict":output,"num_ctx":context}});
            if let Some(e) = effort {
                body["think"] = json!(e);
            }
            if !list.is_empty() {
                body["tools"] = json!(list);
            }
            if let Some(s) = schema {
                body["format"] = json!(s);
            }
            Ok(body)
        }
        Protocol::GoogleGenai | Protocol::GoogleVertex => {
            let (system, messages) = Blocks::Gemini.conversation(request, signatures)?;
            let mut config = json!({"maxOutputTokens":output});
            if let Some(value) = effort {
                let key = if protocol == Protocol::GoogleVertex {
                    "thinkingLevel"
                } else {
                    "thinking_level"
                };
                config["thinkingConfig"] = json!({key:value.to_ascii_uppercase()});
            }
            if let Some(s) = schema {
                config["responseMimeType"] = json!("application/json");
                let key = if protocol == Protocol::GoogleGenai {
                    "responseJsonSchema"
                } else {
                    "responseSchema"
                };
                config[key] = json!(s);
            }
            let mut body = json!({"contents":messages,"generationConfig":config});
            if !system.is_empty() {
                body["systemInstruction"] = json!({"parts":system});
            }
            if !list.is_empty() {
                body["tools"] = json!([{"functionDeclarations":list}]);
            }
            Ok(body)
        }
        Protocol::BedrockConverse => {
            let (system, messages) = Blocks::Bedrock.conversation(request, signatures)?;
            let mut body = json!({"messages":messages,"inferenceConfig":{"maxTokens":output}});
            if !system.is_empty() {
                body["system"] = json!(system);
            }
            if !list.is_empty() {
                body["toolConfig"] = json!({"tools":list});
                match &request.tool_choice {
                    ToolChoice::Auto => (),
                    ToolChoice::Named(name) => {
                        body["toolConfig"]["toolChoice"] = json!({"tool":{"name":name}})
                    }
                    ToolChoice::Required => body["toolConfig"]["toolChoice"] = json!({"any":{}}),
                    ToolChoice::None => return Err(ConfigError::Capability),
                }
            }
            if let Some(e) = effort {
                let base = binding.definition().as_json()["bedrock"]["base_model_id"]
                    .as_str()
                    .unwrap_or(name);
                body["additionalModelRequestFields"] = if base.contains("anthropic.claude-") {
                    json!({"output_config":{"effort":e}})
                } else {
                    json!({"reasoning_effort":e})
                };
            }
            if let OutputFormat::Schema { name, schema, .. } = &request.output {
                body["outputConfig"] = json!({"textFormat":{"type":"json_schema","structure":{
                    "jsonSchema":{"name":name,"schema":serde_json::to_string(schema).map_err(|_|ConfigError::Definition)?}
                }}});
            }
            Ok(body)
        }
        _ => Err(ConfigError::Unsupported),
    }
}
