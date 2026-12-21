//! Edge contracts retained from the installed-adapter compatibility suite.
mod support;

use serde_json::{Value, json};
use support::{binding, config};
use zeekagent_models::{
    ConfigError, Message, ModelRequest, OutputFormat, Parameter, Protocol, StreamDecoder,
    StreamLimits, ToolCall, ToolChoice, ToolDefinition, payload,
};

fn wire(raw: &Value, request: &ModelRequest) -> Result<Value, ConfigError> {
    Ok(payload::prepare(&binding(raw), request)?.body().clone())
}

fn schema() -> ModelRequest {
    let mut request = ModelRequest::chat(vec![Message::user("Return seven")]);
    request.output=OutputFormat::Schema{name:"Answer".into(),strict:Parameter::Omitted,
        schema:json!({"type":"object","required":["result"],"properties":{"result":{"type":"integer"}}})
            .as_object().unwrap().clone()};
    request
}

fn raw(protocol: Protocol, id: &str) -> Value {
    config(protocol, Some(id), "https://service.example.test/v1")
}

#[test]
fn gemini_and_vertex_schema_field_names_are_distinct() {
    let data = wire(
        &raw(Protocol::GoogleGenai, "chatgooglegenerativeai"),
        &schema(),
    )
    .unwrap();
    assert_eq!(
        data["generationConfig"]["responseJsonSchema"]["required"],
        json!(["result"])
    );
    assert!(data["generationConfig"]["responseSchema"].is_null());
    let mut vertex = raw(Protocol::GoogleVertex, "chatvertexai");
    vertex["vertex"] = json!({"location":"us-central1","project":"synthetic"});
    let wire = wire(&vertex, &schema()).unwrap();
    assert_eq!(
        wire["generationConfig"]["responseSchema"]["required"],
        json!(["result"])
    );
}

#[test]
fn groq_schema_requests_are_not_streamed() {
    let wire = wire(&raw(Protocol::OpenaiChat, "chatgroq"), &schema()).unwrap();
    assert_eq!(wire["stream"], false);
    assert!(wire.get("stream_options").is_none());
}

#[test]
fn huggingface_explicit_schema_keeps_the_typed_value() {
    let wire = wire(&raw(Protocol::OpenaiChat, "chathuggingface"), &schema()).unwrap();
    assert_eq!(wire["response_format"]["type"], "json_object");
    assert_eq!(
        wire["response_format"]["value"]["required"],
        json!(["result"])
    );
}

#[test]
fn azure_ai_uses_completion_limits_while_ai21_refuses_stream_options() {
    let request = ModelRequest::chat(vec![Message::user("Hi")]);
    let azure = wire(
        &raw(Protocol::OpenaiChat, "azureaichatcompletionsmodel"),
        &request,
    )
    .unwrap();
    assert_eq!(azure["max_completion_tokens"], 128000);
    assert!(azure.get("max_tokens").is_none());
    let ai21 = wire(&raw(Protocol::OpenaiChat, "chatai21"), &request).unwrap();
    assert!(ai21.get("stream_options").is_none());
}

#[test]
fn mistral_normalizes_each_wire_id_once_without_mutating_the_source() {
    let text = "non-native-call";
    let call = ToolCall {
        call_id: text.into(),
        name: "inspect".into(),
        arguments: Default::default(),
    };
    let request = ModelRequest::chat(vec![
        Message::Assistant {
            text: "".into(),
            calls: vec![call],
        },
        Message::Tool {
            call_id: text.into(),
            content: vec!["7".into()],
            failed: false,
        },
    ]);
    let raw = raw(Protocol::OpenaiChat, "chatmistralai");
    let body = wire(&raw, &request).unwrap();
    let id = body["messages"][0]["tool_calls"][0]["id"].as_str().unwrap();
    assert_eq!(id.len(), 9);
    assert!(id.bytes().all(|c| c.is_ascii_alphanumeric()));
    assert_eq!(body["messages"][1]["tool_call_id"], id);
    assert_eq!(wire(&raw, &request).unwrap(), body);
    assert!(matches!(&request.messages[1],Message::Tool{call_id,..} if call_id==text));
}

#[test]
fn cohere_controls_remain_native_and_unsupported_effort_is_not_silently_substituted() {
    let mut raw = raw(Protocol::CohereChat, "chatcohere");
    let mut req = ModelRequest::chat(vec![Message::user("Hi")]);
    assert_eq!(wire(&raw, &req).err(), Some(ConfigError::Capability));
    raw["model_profiles"][0]["reasoning_effort"] = json!("none");
    req.tools = vec![ToolDefinition {
        name: "inspect".into(),
        description: "Read data.".into(),
        strict: Parameter::Omitted,
        parameters: json!({"type":"object","properties":{}})
            .as_object()
            .unwrap()
            .clone(),
    }];
    req.tool_choice = ToolChoice::Required;
    let body = wire(&raw, &req).unwrap();
    assert_eq!(body["thinking"]["type"], "disabled");
    assert_eq!(body["tool_choice"], "REQUIRED");
    req.tool_choice = ToolChoice::Named("inspect".into());
    assert_eq!(wire(&raw, &req).err(), Some(ConfigError::Capability));
}

#[test]
fn cohere_never_substitutes_billed_units_or_partial_numbers_for_actual_totals() {
    for (tokens, expected) in [
        (json!({"input_tokens":4,"output_tokens":1}), Some(5)),
        (json!({"input_tokens":4.5,"output_tokens":1}), None),
        (json!({"input_tokens":4}), None),
        (Value::Null, None),
    ] {
        let mut decoder =
            StreamDecoder::new(Protocol::CohereChat, "cohere", StreamLimits::default()).unwrap();
        for item in [
            json!({"type":"message-start","id":"message"}),
            json!({"type":"content-delta","delta":{"message":{"content":{"text":"OK"}}}}),
            json!({"type":"message-end","delta":{"finish_reason":"COMPLETE","usage":{
                "tokens":tokens,"billed_units":{"input_tokens":99,"output_tokens":20}
            }}}),
        ] {
            decoder
                .push(format!("data: {item}\n\n").as_bytes())
                .unwrap();
        }
        let result = decoder.finish().unwrap();
        assert_eq!(result.text, "OK");
        assert_eq!(result.usage.total_tokens, expected);
        if expected.is_none() {
            assert_eq!(result.usage, Default::default());
        }
    }
}

#[test]
fn cerebras_preflights_effort_by_offered_values() {
    let mut raw = raw(Protocol::OpenaiChat, "chatcerebras");
    raw["model_profiles"][0]["reasoning_effort"] = json!("minimal");
    let req = ModelRequest::chat(vec![Message::user("Hi")]);
    assert_eq!(wire(&raw, &req).err(), Some(ConfigError::Capability));
}
