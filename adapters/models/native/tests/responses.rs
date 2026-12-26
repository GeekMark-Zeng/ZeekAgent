//! Responses protocol invariants through the same byte-stream API used by transports.

use serde_json::{Value, json};
use zeekagent_models::{
    Completion, DecodeError, ModelEvent, ModelResponse, ResponsesDecoder, StreamLimits, Usage,
};

fn event(frame: &Value) -> String {
    format!("data: {frame}\n\n")
}

fn decode(input: &str) -> Result<ModelResponse, DecodeError> {
    let mut decoder = ResponsesDecoder::default();
    decoder.push(input.as_bytes())?;
    decoder.finish()
}

fn terminal(output: Value) -> Value {
    json!({"type":"response.completed", "response":{
        "id":"resp_a", "status":"completed", "output":output, "error":null, "incomplete_details":null,
        "usage":{"input_tokens":20,"output_tokens":9,"total_tokens":29,
                 "input_tokens_details":{"cached_tokens":12},"output_tokens_details":{"reasoning_tokens":3}}
    }})
}

fn text(value: &str) -> Value {
    json!({"type":"message","id":"msg_a","role":"assistant","status":"completed",
           "content":[{"type":"output_text","text":value}]})
}

fn tool(index: u64, args: &str) -> Value {
    json!({"type":"function_call", "id":format!("fn_{index}"), "call_id":format!("call_{index}"),
           "name":"read", "arguments":args, "status":"completed"})
}

fn start(index: u64) -> Value {
    let mut item = tool(index, "");
    item["status"] = json!("in_progress");
    json!({"type":"response.output_item.added","output_index":index,"item":item})
}

fn fragment(index: u64, delta: &str) -> Value {
    json!({"type":"response.function_call_arguments.delta","output_index":index,
           "item_id":format!("fn_{index}"),"delta":delta})
}

fn done(index: u64, args: &str) -> Value {
    json!({"type":"response.function_call_arguments.done","output_index":index,
           "item_id":format!("fn_{index}"),"arguments":args})
}

fn item_done(index: u64, item: &Value) -> Value {
    json!({"type":"response.output_item.done","output_index":index,"item":item})
}

#[test]
fn delivers_text_before_completion_even_when_utf8_and_crlf_cross_every_boundary() {
    let phrase = "A \u{1f642} \u{6838}\u{5bf9}";
    let bytes = format!(
        "\u{feff}: heartbeat\r\n\r\nevent: response.output_text.delta\r\ndata: {{\"type\":\"response.output_text.delta\",\r\ndata: \"delta\":\"{phrase}\",\"item_id\":\"msg_a\",\"content_index\":0,\"output_index\":0}}\r\n\r\n"
    );
    let mut stream = ResponsesDecoder::default();
    let preview = bytes
        .as_bytes()
        .chunks(1)
        .flat_map(|b| stream.push(b).unwrap())
        .collect::<Vec<_>>();
    assert!(matches!(&preview[..], [ModelEvent::TextDelta(t)] if t==phrase));
    stream
        .push(event(&terminal(json!([text(phrase)]))).as_bytes())
        .unwrap();
    assert_eq!(stream.finish().unwrap().text, phrase);
}

#[test]
fn parallel_fragments_bind_to_call_identity_and_end_in_output_order() {
    let first = r#"{"path":"a"}"#;
    let second = r#"{"path":"b"}"#;
    let input = [
        json!({"type":"response.created","response":{"id":"resp_a","status":"in_progress"}}),
        start(0),
        start(1),
        fragment(1, r#"{"path":"#),
        fragment(0, r#"{"path":"#),
        fragment(1, r#""b"}"#),
        done(1, second),
        item_done(1, &tool(1, second)),
        fragment(0, r#""a"}"#),
        done(0, first),
        item_done(0, &tool(0, first)),
        terminal(json!([tool(0, first), tool(1, second)])),
    ];
    let mut decoder = ResponsesDecoder::default();
    let mut deltas = Vec::new();
    for (i, mut frame) in input.into_iter().enumerate() {
        frame["sequence_number"] = json!(i);
        for event in decoder.push(event(&frame).as_bytes()).unwrap() {
            if let ModelEvent::ToolArgumentsDelta { call_id, delta } = event {
                deltas.push((call_id, delta));
            }
        }
    }
    assert_eq!(deltas[0], ("call_1".to_string(), r#"{"path":"#.to_string()));
    let result = decoder.finish().unwrap();
    let actual = result
        .tool_calls()
        .iter()
        .map(|call| {
            (
                call.call_id.as_str(),
                call.arguments["path"].as_str().unwrap(),
            )
        })
        .collect::<Vec<_>>();
    assert_eq!(actual, [("call_0", "a"), ("call_1", "b")]);
}

#[test]
fn an_unnumbered_proxy_can_send_just_the_completed_item_and_response() {
    let item = tool(0, r#"{"file":"sample"}"#);
    let raw = event(&item_done(0, &item)) + &event(&terminal(json!([item])));
    let reply = decode(&raw).unwrap();
    assert_eq!(reply.tool_calls().len(), 1);
    assert_eq!(reply.tool_calls()[0].arguments["file"], "sample");
}

#[test]
fn final_usage_distinguishes_reported_zero_from_unreported_counts() {
    let mut data = terminal(json!([text("hello")]));
    data["response"]["usage"]["input_tokens_details"]["cached_tokens"] = json!(0);
    assert_eq!(
        decode(&event(&data)).unwrap().usage,
        Usage {
            input_tokens: Some(20),
            output_tokens: Some(9),
            total_tokens: Some(29),
            cache_read_tokens: Some(0),
            cache_write_tokens: None,
            reasoning_tokens: Some(3),
        }
    );
    data["response"]["usage"]["input_tokens_details"] = Value::Null;
    assert_eq!(decode(&event(&data)).unwrap().usage.cache_read_tokens, None);
}

#[test]
fn invalid_responses_usage_details_cannot_discard_a_valid_answer_or_totals() {
    let mut data = terminal(json!([text("hello")]));
    data["response"]["usage"]["input_tokens_details"] =
        json!({"cached_tokens":25,"cache_write_tokens":-1});
    data["response"]["usage"]["output_tokens_details"]["reasoning_tokens"] = json!(10);
    let reply = decode(&event(&data)).unwrap();
    assert_eq!(reply.text, "hello");
    assert_eq!(
        reply.usage,
        Usage {
            input_tokens: Some(20),
            output_tokens: Some(9),
            total_tokens: Some(29),
            ..Usage::default()
        }
    );
}

#[test]
fn malformed_responses_primary_usage_remains_an_error() {
    let mut data = terminal(json!([text("hello")]));
    for invalid in [
        json!({"input_tokens":-1}),
        json!([20, 9, 29]),
        json!({"total_tokens":"29"}),
    ] {
        data["response"]["usage"] = invalid;
        assert_eq!(
            decode(&event(&data)).err(),
            Some(DecodeError::InvalidMessage)
        );
    }
}

#[test]
fn streams_only_the_public_reasoning_summary() {
    let raw = event(&json!({"type":"response.reasoning_text.delta","delta":"not-public"}))
        + &event(
            &json!({"type":"response.reasoning_summary_text.delta","delta":"progress","summary_index":0,
                      "item_id":"rs_a","output_index":0}),
        )
        + &event(&terminal(json!([
            {"type":"reasoning","id":"rs_a","summary":[{"type":"summary_text","text":"progress"}],
             "encrypted_content":"not-public"},text("answer")
        ])));
    let mut stream = ResponsesDecoder::default();
    let events = stream.push(raw.as_bytes()).unwrap();
    assert!(
        matches!(&events[..], [ModelEvent::ReasoningSummaryDelta(summary), ModelEvent::ResponseStarted{..}]
        if summary=="progress")
    );
    let result = stream.finish().unwrap();
    assert_eq!(
        (result.text.as_str(), result.reasoning_summary.as_str()),
        ("answer", "progress")
    );
}

#[test]
fn repeated_numbered_fragments_are_idempotent_but_equal_new_deltas_are_distinct() {
    let mut part = fragment(0, "a");
    part["sequence_number"] = json!(7);
    let mut next = part.clone();
    next["sequence_number"] = json!(8);
    let raw = event(&start(0))
        + &event(&fragment(0, r#"{"file":""#))
        + &event(&part)
        + &event(&part)
        + &event(&next)
        + &event(&fragment(0, r#""}"#))
        + &event(&terminal(json!([tool(0, r#"{"file":"aa"}"#)])));
    assert_eq!(
        decode(&raw).unwrap().tool_calls()[0].arguments["file"],
        "aa"
    );
}

#[test]
fn repeated_terminals_settle_one_call_and_one_usage_record() {
    let frame = terminal(json!([tool(0, "{}")]));
    let mut copy = frame.clone();
    copy["sequence_number"] = json!(9);
    let result = decode(&(event(&frame) + &event(&copy) + "data: [DONE]\n\n")).unwrap();
    assert_eq!(result.tool_calls().len(), 1);
    assert_eq!(result.usage.total_tokens, Some(29));
}

#[test]
fn every_truncation_of_the_terminal_frame_blocks_dispatch_of_a_fully_staged_call() {
    let item = tool(0, "{}");
    let prior = event(&item_done(0, &item));
    let last = event(&terminal(json!([item])));
    for end in 0..last.len() {
        let mut decoder = ResponsesDecoder::default();
        decoder.push(prior.as_bytes()).unwrap();
        decoder.push(&last.as_bytes()[..end]).unwrap();
        assert_eq!(
            decoder.finish().err(),
            Some(DecodeError::Interrupted),
            "byte {end}"
        );
    }
}

#[test]
fn incomplete_output_retains_observed_usage_and_reason_without_any_calls() {
    let mut truncated = terminal(json!([tool(0, "{}"), tool(1, "{")]));
    truncated["type"] = json!("response.incomplete");
    truncated["response"]["status"] = json!("incomplete");
    truncated["response"]["incomplete_details"] = json!({"reason":"max_output_tokens"});
    let raw = event(&item_done(0, &tool(0, "{}"))) + &event(&truncated);
    let result = decode(&raw).unwrap();
    assert_eq!(result.usage.total_tokens, Some(29));
    assert!(result.tool_calls().is_empty());
    assert!(
        matches!(result.completion, Completion::Incomplete {reason: Some(reason)} if reason=="max_output_tokens")
    );
}

#[test]
fn provider_error_supersedes_a_staged_call() {
    let raw = event(&item_done(0, &tool(0, "{}")))
        + &event(&json!({"type":"error","code":"server_error","message":"private server details"}));
    let result = decode(&raw).unwrap();
    assert!(result.tool_calls().is_empty());
    assert!(
        matches!(result.completion,Completion::Failed{code:Some(code)} if code=="server_error")
    );
}

#[test]
fn a_done_sentinel_does_not_replace_a_verified_terminal() {
    let raw = event(&item_done(0, &tool(0, "{}"))) + "data: [DONE]\n\n";
    assert_eq!(decode(&raw).err(), Some(DecodeError::Interrupted));
}

#[test]
fn a_conflicting_sequence_permanently_invalidates_this_attempt() {
    let mut frame = start(0);
    frame["sequence_number"] = json!(1);
    let mut stream = ResponsesDecoder::default();
    stream.push(event(&frame).as_bytes()).unwrap();
    frame["item"]["name"] = json!("write");
    assert_eq!(
        stream.push(event(&frame).as_bytes()).err(),
        Some(DecodeError::Sequence)
    );
    assert_eq!(
        stream
            .push(event(&terminal(json!([tool(0, "{}")]))).as_bytes())
            .err(),
        Some(DecodeError::Sequence)
    );
    assert_eq!(stream.finish().err(), Some(DecodeError::Sequence));
}

#[test]
fn a_conflicting_terminal_cancels_all_candidate_calls() {
    let first = terminal(json!([tool(0, "{}")]));
    let other = terminal(json!([tool(0, r#"{"file":"other"}"#)]));
    assert_eq!(
        decode(&(event(&first) + &event(&other))).err(),
        Some(DecodeError::Sequence)
    );
}

#[test]
fn cross_response_terminal_is_rejected() {
    let raw = event(&json!({"type":"response.created","response":{"id":"resp_b"}}))
        + &event(&terminal(json!([tool(0, "{}")])));
    assert_eq!(decode(&raw).err(), Some(DecodeError::Identity));
}

#[test]
fn a_call_id_cannot_appear_in_two_output_slots() {
    let mut duplicated = tool(1, "{}");
    duplicated["call_id"] = json!("call_0");
    assert_eq!(
        decode(&event(&terminal(json!([tool(0, "{}"), duplicated])))).err(),
        Some(DecodeError::Identity)
    );
}

#[test]
fn a_provider_cannot_change_the_function_name_at_completion() {
    let mut changed = tool(0, "{}");
    changed["name"] = json!("run");
    let raw = event(&start(0)) + &event(&terminal(json!([changed])));
    assert_eq!(decode(&raw).err(), Some(DecodeError::Identity));
}

#[test]
fn unnumbered_duplicate_deltas_cannot_change_the_final_argument_value() {
    let raw = event(&start(0))
        + &event(&fragment(0, r#"{"value":"#))
        + &event(&fragment(0, "1"))
        + &event(&fragment(0, "1"))
        + &event(&fragment(0, "}"))
        + &event(&done(0, r#"{"value":1}"#));
    assert_eq!(decode(&raw).err(), Some(DecodeError::Sequence));
}

#[test]
fn one_malformed_call_rejects_the_whole_batch_without_echoing_arguments() {
    for raw in [
        "[]",
        r#"{"nested":{"x":1,"x":"private"}}"#,
        r#"{"x":"private""#,
    ] {
        let error = decode(&event(&terminal(json!([tool(0, "{}"), tool(1, raw)]))))
            .err()
            .unwrap();
        assert_eq!(error, DecodeError::ToolCall);
        assert!(!error.to_string().contains("private"));
    }
}

#[test]
fn completion_cannot_override_unknown_status_or_incomplete_details() {
    let mut first = terminal(json!([tool(0, "{}")]));
    first["response"]["status"] = json!("unexpected");
    assert_eq!(decode(&event(&first)).err(), Some(DecodeError::Status));
    let mut second = terminal(json!([tool(0, "{}")]));
    second["response"]["incomplete_details"] = json!({"reason":"unknown"});
    assert_eq!(decode(&event(&second)).err(), Some(DecodeError::Status));
}

#[test]
fn bounded_framing_rejects_overlong_unterminated_events() {
    let limits = StreamLimits {
        max_event_bytes: 6,
        ..Default::default()
    };
    let mut decoder = ResponsesDecoder::new(limits);
    decoder.push(b"data: ").unwrap();
    assert_eq!(decoder.push(b"x").err(), Some(DecodeError::Limit));
}
