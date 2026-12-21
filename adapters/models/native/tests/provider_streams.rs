//! Frozen stream bytes from tests.integration.test_models, tests.runtime.tool_call_protocols
//! and tests.integration.test_common_sdk_models.native_response, captured without network access.

use serde_json::{Value, json};
use zeekagent_models::{
    Completion, DecodeError, ModelResponse, Protocol, StreamDecoder, StreamLimits,
};

const CASES: [Protocol; 5] = [
    Protocol::OpenaiChat,
    Protocol::AnthropicMessages,
    Protocol::CohereChat,
    Protocol::GoogleGenai,
    Protocol::OllamaChat,
];

fn fixture(protocol: Protocol, case: &str) -> String {
    let samples: Value =
        serde_json::from_str(include_str!("fixtures/provider_streams.json")).unwrap();
    let key = serde_json::to_value(protocol).unwrap();
    samples[key.as_str().unwrap()][case]
        .as_str()
        .unwrap()
        .to_owned()
}

fn stream(protocol: Protocol, attempt: &str, bytes: &str) -> Result<ModelResponse, DecodeError> {
    let mut decoder = StreamDecoder::new(protocol, attempt, StreamLimits::default())?;
    for chunk in bytes.as_bytes().chunks(13) {
        decoder.push(chunk)?;
    }
    decoder.finish()
}

fn event(frame: Value) -> String {
    format!("data: {frame}\n\n")
}

#[test]
fn native_text_matches_existing_sdk_contracts() {
    for protocol in CASES {
        let response = stream(protocol, "a", &fixture(protocol, "text")).unwrap();
        assert_eq!(response.text, "Hello", "{protocol:?}");
        assert!(matches!(response.completion, Completion::Completed { .. }));
        assert_eq!(response.usage.input_tokens, Some(4));
        assert_eq!(response.usage.output_tokens, Some(1));
        assert!(response.tool_calls().is_empty());
    }
}

#[test]
fn native_tools_keep_their_original_payload_and_call_identity() {
    for protocol in CASES {
        let response = stream(protocol, "a", &fixture(protocol, "tool")).unwrap();
        let [call] = response.tool_calls() else {
            panic!("expected one {protocol:?} call")
        };
        if matches!(protocol, Protocol::AnthropicMessages | Protocol::OpenaiChat) {
            assert_eq!(call.name, "read_file");
            assert_eq!(call.call_id, "call_one");
            assert_eq!(call.arguments["path"], "file.txt");
        } else {
            assert_eq!(call.name, "double");
            assert_eq!(call.arguments["value"], 6);
        }
    }
}

#[test]
fn generated_ids_are_stable_within_an_attempt_and_distinct_across_attempts() {
    for protocol in [Protocol::GoogleGenai, Protocol::OllamaChat] {
        let sample = fixture(protocol, "tool");
        let call = |attempt| {
            stream(protocol, attempt, &sample).unwrap().tool_calls()[0]
                .call_id
                .clone()
        };
        assert_eq!(call("first"), call("first"));
        assert_ne!(call("first"), call("second"));
    }
}

#[test]
fn incomplete_streams_never_expose_runnable_tools() {
    for protocol in CASES {
        let lines = fixture(protocol, "tool");
        let last = lines.trim_end().trim_end_matches("data: [DONE]").trim_end();
        let boundary = last.rfind("\n\n").map_or(0, |i| i + 2);
        assert!(
            stream(protocol, "a", &last[..boundary]).is_err(),
            "{protocol:?}"
        );
    }
}

#[test]
fn unknown_stop_reasons_preserve_the_blocker_and_withhold_tools() {
    for (protocol, stop) in [
        (Protocol::GoogleGenai, "STOP"),
        (Protocol::OllamaChat, "stop"),
        (Protocol::CohereChat, "TOOL_CALL"),
        (Protocol::AnthropicMessages, "tool_use"),
        (Protocol::OpenaiChat, "tool_calls"),
    ] {
        let fixture = fixture(protocol, "tool");
        let at = fixture.rfind(&format!("\"{stop}\"")).unwrap() + 1;
        let sample = format!("{}UNKNOWN{}", &fixture[..at], &fixture[at + stop.len()..]);
        let response = stream(protocol, "a", &sample).unwrap();
        assert!(
            matches!(&response.completion,Completion::Incomplete{reason:Some(reason)} if reason=="UNKNOWN")
        );
        assert!(response.tool_calls().is_empty());
    }
}

#[test]
fn chat_interleaves_tool_fragments_by_index() {
    let entry = |idx: u64, call: &str, name: &str, arg: &str| {
        json!({
            "index":idx,"id":call,"function":{"name":name,"arguments":arg},"type":"function"
        })
    };
    let first = event(json!({"id":"c","choices":[{"delta":{"tool_calls":[
        entry(1,"b","edit",r#"{"value":"#),entry(0,"a","read",r#"{"value":"#)
    ]}}]}));
    let next = event(json!({"id":"c","choices":[{"delta":{"tool_calls":[
        {"index":0,"function":{"arguments":"42}"}},{"index":1,"function":{"arguments":"1}"}}
    ]},"finish_reason":"tool_calls"}]}));
    let response = stream(
        Protocol::OpenaiChat,
        "a",
        &(first + &next + "data: [DONE]\n\n"),
    )
    .unwrap();
    let [a, b] = response.tool_calls() else {
        panic!("missing candidates")
    };
    assert_eq!(a.arguments["value"], 42);
    assert_eq!(b.arguments["value"], 1);
}

#[test]
fn chat_duplicate_delta_must_not_silently_change_tool_identity() {
    let raw = fixture(Protocol::OpenaiChat, "tool");
    let mut frames: Vec<_> = raw.split("\n\n").map(String::from).collect();
    frames[1] = frames[1].replace(
        r#""index": 0, "function""#,
        r#""index": 0, "id":"changed", "function""#,
    );
    assert_eq!(
        stream(Protocol::OpenaiChat, "a", &frames.join("\n\n")).err(),
        Some(DecodeError::Identity)
    );
}

#[test]
fn anthropic_final_input_replaces_initial_amount_without_overwriting_cached_counts() {
    let sample = fixture(Protocol::AnthropicMessages, "text")
        .replace(
            r#""input_tokens": 4"#,
            r#""input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1"#,
        )
        .replace(
            r#""output_tokens": 1"#,
            r#""input_tokens":6,"output_tokens":1"#,
        );
    let response = stream(Protocol::AnthropicMessages, "a", &sample).unwrap();
    assert_eq!(response.usage.input_tokens, Some(6));
    assert_eq!(response.usage.cache_read_tokens, Some(2));
    assert_eq!(response.usage.cache_write_tokens, Some(1));
}

#[test]
fn anthropic_requires_final_message_stop_after_its_last_usage_delta() {
    let sample = fixture(Protocol::AnthropicMessages, "tool");
    let end = sample.rfind("event: message_stop").unwrap();
    assert_eq!(
        stream(Protocol::AnthropicMessages, "a", &sample[..end]).err(),
        Some(DecodeError::Interrupted)
    );
}

#[test]
fn cohere_unsealed_tool_call_prevents_success() {
    let raw = fixture(Protocol::CohereChat, "tool");
    let frames = raw
        .split("\n\n")
        .filter(|e| !e.contains("tool-call-end"))
        .collect::<Vec<_>>();
    assert_eq!(
        stream(Protocol::CohereChat, "a", &frames.join("\n\n")).err(),
        Some(DecodeError::Interrupted)
    );
}

#[test]
fn gemini_private_thoughts_are_not_promoted_to_a_public_summary() {
    let data = event(
        json!({"candidates":[{"index":0,"content":{"role":"model","parts":[
      {"thought":true,"text":"internal"},{"text":"public"}
    ]},"finishReason":"STOP"}]}),
    );
    let r = stream(Protocol::GoogleGenai, "a", &data).unwrap();
    assert_eq!(r.text, "public");
    assert!(r.reasoning_summary.is_empty());
}

#[test]
fn ollama_accepts_a_final_line_without_a_newline_only_if_done_is_true() {
    let data = fixture(Protocol::OllamaChat, "text");
    let unfinished = data.replace(r#""done": true"#, r#""done": false"#);
    assert_eq!(
        stream(Protocol::OllamaChat, "a", unfinished.trim()).err(),
        Some(DecodeError::Interrupted)
    );
    assert_eq!(
        stream(Protocol::OllamaChat, "a", data.trim()).unwrap().text,
        "Hello"
    );
}
