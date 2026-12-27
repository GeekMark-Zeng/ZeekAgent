mod support;

use serde_json::{Value, json};
use support::{binding, config};
use zeekagent_models::{
    ConfigError, Content, Message, ModelRequest, OutputFormat, Parameter, Protocol, ToolCall,
    ToolChoice, ToolDefinition, payload,
};

const OPENAI: &str = "https://api.openai.com/v1";

fn call(id: &str) -> ToolCall {
    ToolCall {
        call_id: id.into(),
        name: "read_file".into(),
        arguments: json!({"path":"readme.md"}).as_object().unwrap().clone(),
    }
}

fn tool(strict: Parameter<bool>) -> ToolDefinition {
    ToolDefinition {
        name: "read_file".into(),
        description: "Read one path.".into(),
        parameters: json!({"type":"object","properties":{"path":{"type":"string"}}})
            .as_object()
            .unwrap()
            .clone(),
        strict,
    }
}

fn result(id: &str, text: &str) -> Message {
    Message::Tool {
        call_id: id.into(),
        content: vec![Content::from(text)],
        failed: false,
    }
}

fn job() -> ModelRequest {
    ModelRequest::chat(vec![
        Message::user("Review"),
        Message::Assistant {
            text: "".into(),
            calls: vec![call("a"), call("b")],
        },
        result("a", "first"),
        result("b", "second"),
        Message::RuntimeContext("Inventory changed".into()),
    ])
}

#[test]
fn repeated_call_identity_cannot_rebind_history() {
    let b = binding(&config(Protocol::OpenaiChat, None, OPENAI));
    let mut request = job();
    request.messages.push(Message::Assistant {
        text: String::new(),
        calls: vec![call("a")],
    });
    request.messages.push(result("a", "unrelated"));
    assert_eq!(
        payload::prepare(&b, &request).err(),
        Some(ConfigError::Definition)
    );
}

#[test]
fn responses_strict_omission_false_and_null_stay_distinct() {
    let b = binding(&config(Protocol::OpenaiResponses, None, OPENAI));
    for (strict, expected) in [
        (Parameter::Omitted, None),
        (Parameter::Null, Some(Value::Null)),
        (Parameter::Value(false), Some(json!(false))),
        (Parameter::Value(true), Some(json!(true))),
    ] {
        let mut request = ModelRequest::chat(vec![Message::user("Review")]);
        request.tools = vec![tool(strict)];
        let wire = payload::prepare(&b, &request).unwrap();
        assert_eq!(wire.body()["tools"][0].get("strict"), expected.as_ref());
        assert_eq!(wire.body()["max_output_tokens"], 128_000);
        assert_eq!(wire.body()["store"], false);
        assert!(wire.body().get("previous_response_id").is_none());
    }
}

#[test]
fn optional_tool_inputs_stay_optional_on_responses_with_structured_output_enabled() {
    let b = binding(&config(Protocol::OpenaiResponses, None, OPENAI));
    let mut req = job();
    let mut write = tool(Parameter::Omitted);
    write.name = "write_file".into();
    write.parameters = json!({
        "type":"object","additionalProperties":false,
        "properties":{"path":{"type":"string"},"content":{"type":"string"},"expected_digest":{"type":"string"}},
        "required":["path","content"]
    }).as_object().unwrap().clone();
    req.tools = vec![write];
    let wire = payload::prepare(&b, &req).unwrap();
    assert_eq!(wire.body()["tools"][0]["strict"], false);
    assert_eq!(
        wire.body()["tools"][0]["parameters"]["required"],
        json!(["path", "content"])
    );
    req.tools[0].strict = Parameter::Value(true);
    assert_eq!(
        payload::prepare(&b, &req).unwrap().body()["tools"][0]["strict"],
        true
    );
}

#[test]
fn responses_preserves_optional_fields_inside_a_structured_decision_branch() {
    let b = binding(&config(Protocol::OpenaiResponses, None, OPENAI));
    let schema = json!({
        "type":"object", "additionalProperties":false, "required":["decision"],
        "properties":{"decision":{"anyOf":[
            {"type":"object", "additionalProperties":false, "required":["kind"],
              "properties":{"kind":{"type":"string"}, "extra":{"type":"string"}}},
            {"type":"null"}
        ]}}
    });
    let mut request = ModelRequest::chat(vec![Message::user("Decide")]);
    for (mode, expected) in [(Parameter::Omitted, false), (Parameter::Value(true), true)] {
        request.output = OutputFormat::Schema {
            name: "Decision".into(),
            strict: mode.clone(),
            schema: schema.as_object().unwrap().clone(),
        };
        let wire = payload::prepare(&b, &request).unwrap();
        assert_eq!(wire.body()["text"]["format"]["strict"], expected);
        assert_eq!(wire.body()["text"]["format"]["schema"], schema);
    }
}

#[test]
fn explicit_profile_opt_out_prevents_implicit_tool_strictness() {
    let mut raw = config(Protocol::OpenaiResponses, None, OPENAI);
    raw["model_profiles"][0]["structured_output"] = json!(false);
    let b = binding(&raw);
    let mut req = job();
    req.tools = vec![tool(Parameter::Omitted)];
    let wire = payload::prepare(&b, &req).unwrap();
    assert_eq!(wire.body()["tools"][0]["strict"], false);
    req.tools[0].strict = Parameter::Value(true);
    assert_eq!(
        payload::prepare(&b, &req).err(),
        Some(ConfigError::Capability)
    );
}

#[test]
fn cache_boundary_is_added_only_to_the_last_output_before_transient_context() {
    let b = binding(&config(Protocol::OpenaiResponses, None, OPENAI));
    let mut request = job();
    let wire = payload::prepare(&b, &request).unwrap();
    let items = wire.body()["input"].as_array().unwrap();
    assert_eq!(items[3]["output"], "first");
    assert_eq!(
        items[4]["output"][0]["prompt_cache_breakpoint"]["mode"],
        "explicit"
    );
    request.messages.pop();
    request
        .messages
        .push(Message::RuntimeContext("A new inventory".into()));
    assert_eq!(
        items[..5],
        payload::prepare(&b, &request).unwrap().body()["input"]
            .as_array()
            .unwrap()[..5]
    );
    request.prompt_cache_retention = Parameter::Value("24h".to_owned());
    let explicit = payload::prepare(&b, &request).unwrap();
    assert_eq!(explicit.body()["input"][4]["output"], "second");
    assert_eq!(explicit.body()["prompt_cache_retention"], "24h");
}

#[test]
fn unofficial_hosts_and_regular_user_text_do_not_receive_cache_overrides() {
    let req = job();
    for target in [
        "https://api.openai.com.example.invalid/v1",
        "https://example.invalid/v1",
    ] {
        let b = binding(&config(Protocol::OpenaiResponses, None, target));
        let wire = payload::prepare(&b, &req).unwrap();
        assert_eq!(wire.body()["input"][4]["output"], "second");
    }
    let mut req = req;
    req.messages[4] = Message::user("Inventory changed");
    let b = binding(&config(Protocol::OpenaiResponses, None, OPENAI));
    assert_eq!(
        payload::prepare(&b, &req).unwrap().body()["input"][4]["output"],
        "second"
    );
}

#[test]
fn a_browser_receipt_remains_an_image_in_the_responses_tool_result() {
    let b = binding(&config(Protocol::OpenaiResponses, None, OPENAI));
    let req = ModelRequest::chat(vec![
        Message::user("inspect"),
        Message::Assistant {
            text: String::new(),
            calls: vec![call("c")],
        },
        Message::Tool {
            call_id: "c".into(),
            content: vec![
                Content::from("saved"),
                Content::Image {
                    detail: Default::default(),
                    media_type: "image/png".into(),
                    bytes: vec![0],
                },
            ],
            failed: false,
        },
    ]);
    let value = payload::prepare(&b, &req).unwrap();
    assert_eq!(
        value.body()["input"][2],
        json!({"type":"function_call_output","call_id":"c","output":[
            {"type":"input_text","text":"saved"},{"type":"input_image","image_url":"data:image/png;base64,AA=="}
        ]})
    );
}

#[test]
fn incomplete_or_duplicate_tool_returns_never_reach_the_provider() {
    let b = binding(&config(Protocol::OpenaiChat, None, OPENAI));
    for messages in [
        vec![Message::user("hello"), result("a", "unknown")],
        vec![
            Message::Assistant {
                text: String::new(),
                calls: vec![call("a")],
            },
            result("a", "1"),
            result("a", "2"),
        ],
        vec![
            Message::Assistant {
                text: String::new(),
                calls: vec![call("a"), call("b")],
            },
            result("b", "2"),
        ],
    ] {
        assert_eq!(
            payload::prepare(&b, &ModelRequest::chat(messages)).err(),
            Some(ConfigError::Definition)
        );
    }
}

#[test]
fn advertised_tool_identity_limits_forced_tool_selection() {
    let b = binding(&config(Protocol::OpenaiChat, Some("chatopenai"), OPENAI));
    let mut req = ModelRequest::chat(vec![Message::user("review")]);
    req.tools = vec![tool(Parameter::Omitted)];
    req.tool_choice = ToolChoice::Named("write_file".into());
    assert_eq!(
        payload::prepare(&b, &req).err(),
        Some(ConfigError::Definition)
    );
    req.tool_choice = ToolChoice::Named("read_file".into());
    let wire = payload::prepare(&b, &req).unwrap();
    assert_eq!(wire.body()["tool_choice"]["function"]["name"], "read_file");
    assert_eq!(wire.body()["max_completion_tokens"], 128_000);
}

#[test]
fn anthropic_routes_keep_the_outer_prefix_and_add_one_api_version() {
    for (base, path) in [
        ("https://example.invalid/v1", "/v1/messages"),
        ("https://example.invalid/tenant/v1/", "/tenant/v1/messages"),
        (
            "https://example.invalid/tenant-v1",
            "/tenant-v1/v1/messages",
        ),
        ("https://example.invalid/v1/proxy", "/v1/proxy/v1/messages"),
    ] {
        let binding = binding(&config(Protocol::AnthropicMessages, None, base));
        let wire = payload::prepare(&binding, &job()).unwrap();
        assert_eq!(wire.endpoint().path(), path);
        assert_eq!(wire.endpoint().host_str(), Some("example.invalid"));
    }
}

#[test]
fn anthropic_uses_an_explicit_output_contract_and_groups_parallel_results() {
    let b = binding(&config(
        Protocol::AnthropicMessages,
        None,
        "https://example.invalid",
    ));
    let mut request = job();
    request.output = OutputFormat::Schema {
        name: "Decision".into(),
        strict: Parameter::Omitted,
        schema: json!({"type":"object","properties":{},"additionalProperties":false})
            .as_object()
            .unwrap()
            .clone(),
    };
    let prepared = payload::prepare(&b, &request).unwrap();
    assert_eq!(prepared.endpoint().path(), "/v1/messages");
    assert_eq!(prepared.body()["max_tokens"], 128_000);
    assert_eq!(prepared.body()["output_config"]["effort"], "high");
    assert_eq!(
        prepared.body()["output_config"]["format"]["type"],
        "json_schema"
    );
    assert_eq!(
        prepared.body()["messages"][2]["content"][0]["tool_use_id"],
        "a"
    );
    assert_eq!(
        prepared.body()["messages"][2]["content"][1]["tool_use_id"],
        "b"
    );
}

#[test]
fn a_deployment_is_bound_to_the_exact_configured_azure_path() {
    let mut raw = config(
        Protocol::OpenaiChat,
        Some("azurechatopenai"),
        "https://example.invalid/path",
    );
    raw["azure_openai"] = json!({"api_version":"2024-02-15-preview"});
    let out = payload::prepare(&binding(&raw), &job()).unwrap();
    assert_eq!(
        out.endpoint().as_str(),
        "https://example.invalid/path/openai/deployments/gpt-6.1-terra/chat/completions?api-version=2024-02-15-preview"
    );
}

#[test]
fn native_model_controls_are_scoped_to_the_selected_protocol() {
    let req = ModelRequest::chat(vec![Message::user("read")]);
    let mut raw = config(
        Protocol::GoogleVertex,
        Some("chatvertexai"),
        "https://vertex.invalid",
    );
    raw["vertex"] = json!({"location":"us-central1","project":"p"});
    let vertex = payload::prepare(&binding(&raw), &req).unwrap();
    assert_eq!(vertex.endpoint().query(), Some("alt=sse"));
    assert_eq!(
        vertex.body()["generationConfig"]["thinkingConfig"]["thinkingLevel"],
        "HIGH"
    );
    assert_eq!(
        vertex.body()["generationConfig"]["maxOutputTokens"],
        128_000
    );
    assert_eq!(vertex.body()["contents"][0]["parts"][0]["text"], "read");
    let local = binding(&config(
        Protocol::OllamaChat,
        Some("chatollama"),
        "http://localhost:11434",
    ));
    let ollama = payload::prepare(&local, &req).unwrap();
    assert_eq!(ollama.body()["options"]["num_ctx"], 1_050_000);
    assert_eq!(ollama.body()["options"]["num_predict"], 128_000);
    assert_eq!(ollama.body()["think"], "high");
    assert_eq!(ollama.endpoint().path(), "/api/chat");
}
