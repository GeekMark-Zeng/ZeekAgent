mod support;

use serde_json::{Value, json};
use support::{binding, config};
use zeekagent_models::{Content, Message, ModelRequest, Protocol, ToolCall, payload};

fn batch() -> ModelRequest {
    let pair = |key: &str| ToolCall {
        call_id: key.into(),
        name: "run_browser".into(),
        arguments: Default::default(),
    };
    ModelRequest::chat(vec![
        Message::user("Inspect a layout."),
        Message::Assistant {
            text: String::new(),
            calls: vec![pair("first"), pair("second")],
        },
        Message::Tool {
            call_id: "first".into(),
            content: vec![
                Content::from("visual result"),
                Content::Image {
                    media_type: "image/png".into(),
                    bytes: vec![1, 2, 3, 4],
                    detail: Default::default(),
                },
            ],
            failed: false,
        },
        Message::Tool {
            call_id: "second".into(),
            content: vec![Content::from("second result")],
            failed: false,
        },
        Message::Assistant {
            text: "Review finished.".into(),
            calls: vec![],
        },
    ])
}

fn render(protocol: Protocol, id: Option<&str>, base: &str) -> Value {
    payload::prepare(&binding(&config(protocol, id, base)), &batch())
        .unwrap()
        .body()
        .clone()
}

#[test]
fn text_only_tool_channels_keep_the_batch_contiguous_and_label_the_evidence() {
    for (protocol, id, base) in [
        (Protocol::OpenaiChat, None, "https://api.openai.com/v1"),
        (
            Protocol::OllamaChat,
            Some("chatollama"),
            "http://localhost:11434",
        ),
    ] {
        let body = render(protocol, id, base);
        let rows = &body["messages"];
        assert_eq!(rows[2]["role"], "tool");
        assert_eq!(rows[2]["content"], "visual result");
        assert_eq!(rows[3]["role"], "tool");
        assert_eq!(rows[3]["content"], "second result");
        assert!(rows[4].to_string().contains("first"));
        assert!(rows[4].to_string().contains("tool"));
        assert!(rows[4].to_string().contains("AQIDBA=="));
        assert_eq!(rows[5]["role"], "assistant");
        assert_eq!(body.to_string().matches("AQIDBA==").count(), 1);
    }
}

#[test]
fn gemini_keeps_all_responses_before_the_inline_tool_image() {
    let body = render(
        Protocol::GoogleGenai,
        Some("chatgooglegenerativeai"),
        "http://127.0.0.1:9999",
    );
    let parts = &body["contents"][2]["parts"];
    assert_eq!(parts[0]["functionResponse"]["id"], "first");
    assert_eq!(parts[1]["functionResponse"]["id"], "second");
    assert!(parts[2]["text"].as_str().unwrap().contains("first"));
    assert_eq!(parts[3]["inlineData"]["data"], "AQIDBA==");
}

#[test]
fn an_image_capable_native_result_stays_bound_to_the_issuing_tool() {
    let body = render(Protocol::OpenaiResponses, None, "https://api.openai.com/v1");
    assert_eq!(body["input"][3]["call_id"], "first");
    assert_eq!(
        body["input"][3]["output"][1],
        json!({"type":"input_image","image_url":"data:image/png;base64,AQIDBA=="})
    );
    assert_eq!(body["input"][4]["call_id"], "second");
    assert_eq!(body["input"][5]["role"], "assistant");
}
