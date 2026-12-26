//! Frozen stream bytes from tests.integration.test_models, tests.runtime.tool_call_protocols
//! and tests.integration.test_common_sdk_models.native_response, captured without network access.

use serde_json::{Value, json};
use zeekagent_models::{
    Completion, DecodeError, ModelResponse, Protocol, StreamDecoder, StreamLimits, Usage,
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
        assert_eq!(response.usage.total_tokens, Some(5), "{protocol:?}");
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
fn invalid_chat_subcounts_cannot_replace_or_discard_the_total() {
    for (read, written, reasoning) in [(125, -1, 21), (100, 21, 30)] {
        let data = event(
            json!({"id":"reply","choices":[{"index":0,"finish_reason":"stop",
            "delta":{"content":"Hello"}}],"usage":{
                "prompt_tokens":120,"completion_tokens":20,"total_tokens":140,
                "prompt_tokens_details":{"cached_tokens":read,"cache_write_tokens":written},
                "completion_tokens_details":{"reasoning_tokens":reasoning}}}),
        );
        let result = stream(Protocol::OpenaiChat, "a", &data).unwrap();
        assert_eq!(result.text, "Hello");
        assert_eq!(
            result.usage,
            Usage {
                input_tokens: Some(120),
                output_tokens: Some(20),
                total_tokens: Some(140),
                ..Usage::default()
            }
        );
    }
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
    for protocol in [Protocol::AnthropicMessages, Protocol::AnthropicVertex] {
        let response = stream(protocol, "a", &sample).unwrap();
        assert_eq!(response.usage.input_tokens, Some(9));
        assert_eq!(response.usage.cache_read_tokens, Some(2));
        assert_eq!(response.usage.cache_write_tokens, Some(1));
        assert_eq!(response.usage.total_tokens, Some(10));
    }
}

fn anthropic_usage(initial: Value, deltas: &[Value]) -> String {
    let mut data = event(json!({"type":"message_start","message":{
        "id":"msg","role":"assistant","content":[{"type":"text","text":"Hello"}],"usage":initial
    }}));
    for (index, usage) in deltas.iter().enumerate() {
        let end = (index + 1 == deltas.len()).then_some("end_turn");
        data.push_str(&event(
            json!({"type":"message_delta","delta":{"stop_reason":end},"usage":usage}),
        ));
    }
    data + &event(json!({"type":"message_stop"}))
}

#[test]
fn anthropic_uses_final_cumulative_counters_without_adding_previews_or_cache_ttls_twice() {
    let last = json!({"input_tokens":1,"output_tokens":3,"cache_read_input_tokens":8,
        "cache_creation_input_tokens":5,"cache_creation":{"ephemeral_5m_input_tokens":3,"ephemeral_1h_input_tokens":2},
        "output_tokens_details":{"thinking_tokens":2}});
    let data = anthropic_usage(
        json!({"input_tokens":4,"output_tokens":0,"cache_read_input_tokens":9}),
        &[json!({"output_tokens":1}), last.clone(), last],
    );
    let expected = Usage {
        input_tokens: Some(14),
        output_tokens: Some(3),
        total_tokens: Some(17),
        cache_read_tokens: Some(8),
        cache_write_tokens: Some(5),
        reasoning_tokens: Some(2),
    };
    for protocol in [Protocol::AnthropicMessages, Protocol::AnthropicVertex] {
        assert_eq!(stream(protocol, "a", &data).unwrap().usage, expected);
    }
}

#[test]
fn anthropic_document_counts_cache_creation_by_ttl_when_the_aggregate_is_missing() {
    let data = event(
        json!({"type":"message","id":"msg","role":"assistant","stop_reason":"end_turn",
        "content":[{"type":"text","text":"Hello"}],"usage":{"input_tokens":1,"output_tokens":2,
            "cache_creation":{"ephemeral_5m_input_tokens":3,"ephemeral_1h_input_tokens":4}}}),
    );
    let actual = stream(Protocol::AnthropicMessages, "a", &data)
        .unwrap()
        .usage;
    assert_eq!(actual.cache_write_tokens, Some(7));
    assert_eq!(actual.input_tokens, Some(8));
    assert_eq!(actual.total_tokens, Some(10));
}

#[test]
fn anthropic_initial_output_placeholder_cannot_supply_a_missing_final_measurement() {
    let data = anthropic_usage(json!({"input_tokens":4,"output_tokens":0}), &[json!({})]);
    let response = stream(Protocol::AnthropicVertex, "a", &data).unwrap();
    assert_eq!(response.text, "Hello");
    assert_eq!(response.usage, Usage::default());
}

#[test]
fn anthropic_explicit_zero_replaces_an_initial_cache_measurement() {
    let data = anthropic_usage(
        json!({"input_tokens":1,"output_tokens":0,"cache_read_input_tokens":5}),
        &[json!({"output_tokens":0,"cache_read_input_tokens":0})],
    );
    let actual = stream(Protocol::AnthropicVertex, "a", &data).unwrap().usage;
    assert_eq!(actual.cache_read_tokens, Some(0));
    assert_eq!(actual.cache_write_tokens, None);
    assert_eq!(actual.total_tokens, Some(1));
}

fn gemini_usage(records: &[Value]) -> String {
    let mut data = event(
        json!({"candidates":[{"content":{"role":"model","parts":[{"text":"Hello"}]},
        "finishReason":"STOP"}]}),
    );
    for usage in records {
        data.push_str(&event(json!({"usageMetadata":usage})));
    }
    data
}

#[test]
fn gemini_counts_thoughts_in_output_and_cache_within_input_exactly_once() {
    let usage = json!({"promptTokenCount":8,"cachedContentTokenCount":2,
        "candidatesTokenCount":1,"thoughtsTokenCount":2,"totalTokenCount":11});
    let data = gemini_usage(&[usage.clone(), usage]);
    let expected = Usage {
        input_tokens: Some(8),
        output_tokens: Some(3),
        total_tokens: Some(11),
        cache_read_tokens: Some(2),
        cache_write_tokens: None,
        reasoning_tokens: Some(2),
    };
    for protocol in [Protocol::GoogleGenai, Protocol::GoogleVertex] {
        assert_eq!(stream(protocol, "a", &data).unwrap().usage, expected);
    }
}

#[test]
fn gemini_latest_snapshot_does_not_reuse_stale_cache_or_reasoning_subtotals() {
    let data = gemini_usage(&[
        json!({"promptTokenCount":8,"cachedContentTokenCount":2,
            "candidatesTokenCount":1,"thoughtsTokenCount":2,"totalTokenCount":11}),
        json!({"promptTokenCount":6,"candidatesTokenCount":2,"totalTokenCount":8}),
    ]);
    let actual = stream(Protocol::GoogleVertex, "a", &data).unwrap().usage;
    assert_eq!(actual.cache_read_tokens, None);
    assert_eq!(actual.reasoning_tokens, None);
    assert_eq!(actual.total_tokens, Some(8));
}

#[test]
fn gemini_empty_candidate_usage_frame_is_not_a_second_answer_or_a_finish_signal() {
    let usage = event(json!({"candidates":[],"usageMetadata":{
        "promptTokenCount":3,"candidatesTokenCount":2,"totalTokenCount":5}}));
    assert_eq!(
        stream(Protocol::GoogleVertex, "a", &usage).err(),
        Some(DecodeError::Interrupted)
    );
    let data = gemini_usage(&[]) + &usage;
    let response = stream(Protocol::GoogleVertex, "a", &data).unwrap();
    assert_eq!(response.text, "Hello");
    assert_eq!(response.usage.output_tokens, Some(2));
}

#[test]
fn gemini_discards_out_of_range_cache_detail_without_losing_valid_totals() {
    let data = gemini_usage(&[json!({"promptTokenCount":2,"cachedContentTokenCount":3,
        "candidatesTokenCount":1,"thoughtsTokenCount":0,"totalTokenCount":3})]);
    let actual = stream(Protocol::GoogleVertex, "a", &data).unwrap().usage;
    assert_eq!(actual.cache_read_tokens, None);
    assert_eq!(actual.reasoning_tokens, Some(0));
    assert_eq!(actual.total_tokens, Some(3));
}

#[test]
fn gemini_inconsistent_or_incomplete_final_counts_cannot_certify_usage() {
    for final_usage in [
        json!({"promptTokenCount":2,"candidatesTokenCount":1,"thoughtsTokenCount":2,"totalTokenCount":3}),
        json!({"promptTokenCount":2}),
        json!({}),
    ] {
        let data = gemini_usage(&[
            json!({"promptTokenCount":2,"candidatesTokenCount":1,"totalTokenCount":3}),
            final_usage,
        ]);
        let response = stream(Protocol::GoogleVertex, "a", &data).unwrap();
        assert_eq!(response.text, "Hello");
        assert_eq!(response.usage, Usage::default());
    }
}

#[test]
fn overflowing_usage_cannot_wrap_or_authorize_a_malformed_response() {
    let google = gemini_usage(
        &[json!({"promptTokenCount":1,"candidatesTokenCount":u64::MAX,
        "thoughtsTokenCount":1,"totalTokenCount":1})],
    );
    let anthropic = anthropic_usage(
        json!({"input_tokens":u64::MAX,"cache_read_input_tokens":1}),
        &[json!({"output_tokens":1})],
    );
    for (protocol, data) in [
        (Protocol::GoogleVertex, google),
        (Protocol::AnthropicVertex, anthropic),
    ] {
        assert_eq!(
            stream(protocol, "a", &data).err(),
            Some(DecodeError::InvalidMessage)
        );
    }
}

#[test]
fn malformed_primary_counters_are_not_coerced_to_integers() {
    for invalid in [json!(-1), json!(0.5), json!("3"), json!(true)] {
        let google = gemini_usage(
            &[json!({"promptTokenCount":1,"candidatesTokenCount":invalid,
            "totalTokenCount":4})],
        );
        let anthropic = anthropic_usage(
            json!({"input_tokens":1}),
            &[json!({"output_tokens":invalid})],
        );
        for (protocol, data) in [
            (Protocol::GoogleVertex, google),
            (Protocol::AnthropicVertex, anthropic),
        ] {
            assert_eq!(
                stream(protocol, "a", &data).err(),
                Some(DecodeError::InvalidMessage)
            );
        }
    }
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

#[test]
fn ollama_totals_require_both_observed_counts_and_handle_explicit_zero() {
    let mut frame: Value = serde_json::from_str(&fixture(Protocol::OllamaChat, "tool")).unwrap();
    for (input, output, expected) in [
        (Some(4), Some(1), Some(5)),
        (Some(0), Some(0), Some(0)),
        (None, Some(1), None),
        (Some(4), None, None),
    ] {
        frame["prompt_eval_count"] = json!(input);
        frame["eval_count"] = json!(output);
        let reply = stream(Protocol::OllamaChat, "a", &frame.to_string()).unwrap();
        assert_eq!(reply.usage.input_tokens, input);
        assert_eq!(reply.usage.output_tokens, output);
        assert_eq!(reply.usage.total_tokens, expected);
        assert_eq!(reply.tool_calls().len(), 1);
    }
}

#[test]
fn ollama_overflowing_totals_cannot_complete_a_tool_request() {
    let mut frame: Value = serde_json::from_str(&fixture(Protocol::OllamaChat, "tool")).unwrap();
    frame["prompt_eval_count"] = json!(u64::MAX);
    frame["eval_count"] = json!(1);
    assert_eq!(
        stream(Protocol::OllamaChat, "a", &frame.to_string()).err(),
        Some(DecodeError::InvalidMessage)
    );
}

#[test]
fn malformed_ollama_finish_reason_is_not_an_implicit_tool_stop() {
    let mut frame: Value = serde_json::from_str(&fixture(Protocol::OllamaChat, "tool")).unwrap();
    for malformed in [
        Value::Null,
        json!(false),
        json!(4),
        json!({"status":"stop"}),
    ] {
        frame["done_reason"] = malformed;
        assert_eq!(
            stream(Protocol::OllamaChat, "a", &frame.to_string()).err(),
            Some(DecodeError::InvalidMessage)
        );
    }
}

#[test]
fn ollama_done_without_an_optional_reason_keeps_legacy_text_support() {
    let mut frame: Value = serde_json::from_str(&fixture(Protocol::OllamaChat, "text")).unwrap();
    frame.as_object_mut().unwrap().remove("done_reason");
    let reply = stream(Protocol::OllamaChat, "a", &frame.to_string()).unwrap();
    assert_eq!(reply.text, "Hello");
    assert!(matches!(reply.completion, Completion::Completed { .. }));
}
