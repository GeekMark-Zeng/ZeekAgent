use serde_json::{Value, json};
use zeekagent_models::{Completion, DecodeError, ResponsesDecoder};

fn authorize_after(prefix: Value) -> Option<DecodeError> {
    let mut decoder = ResponsesDecoder::default();
    let tail = frame(
        "response.completed",
        "completed",
        json!([{"type":"output_text","text":"ok"}]),
    );
    decoder
        .push(format!("data: {prefix}\n\n{tail}").as_bytes())
        .err()
}

#[test]
fn prefilled_refusal_at_item_creation_cannot_disappear() {
    let prefix = json!({"type":"response.output_item.added","output_index":0,
        "item":{"id":"msg_1","type":"message","role":"assistant","status":"in_progress",
                "content":[{"type":"refusal","refusal":"No"}]}});
    assert_eq!(authorize_after(prefix), Some(DecodeError::Sequence));
}

#[test]
fn prefilled_refusal_at_response_creation_cannot_disappear() {
    let prefix = json!({"type":"response.created","response":{"id":"resp_a","status":"in_progress",
          "output":[{"id":"msg_1","type":"message","role":"assistant","status":"in_progress",
                    "content":[{"type":"refusal","refusal":"No"}]}]}});
    assert_eq!(authorize_after(prefix), Some(DecodeError::Sequence));
}

#[test]
fn prefilled_errors_and_unknown_item_states_cannot_be_promoted() {
    for prefix in [
        json!({"type":"response.created","response":{"id":"resp_a","error":{"code":"server_error"}}}),
        json!({"type":"response.output_item.added","output_index":0,
               "item":{"id":"msg_1","type":"message","role":"assistant","status":"unknown","content":[]}}),
    ] {
        assert_eq!(authorize_after(prefix), Some(DecodeError::Status));
    }
}

#[test]
fn integer_identifiers_outside_supported_range_never_become_rounded_floats() {
    for value in ["18446744073709551616", "-9223372036854775809"] {
        let raw = frame(
            "response.completed",
            "completed",
            json!([{"type":"output_text","text":"ok"}]),
        )
        .replace(
            r#""arguments":"{}""#,
            &format!(r#""arguments":"{{\"id\":{value}}}""#),
        );
        assert_eq!(
            ResponsesDecoder::default().push(raw.as_bytes()).err(),
            Some(DecodeError::ToolCall)
        );
    }
}

#[test]
fn item_marked_incomplete_cannot_be_promoted_to_a_completed_call() {
    let mut decoder = ResponsesDecoder::default();
    let prefix = json!({"type":"response.output_item.done","output_index":1,
         "item":{"type":"function_call","id":"fn_2","call_id":"c2","name":"write",
                 "status":"incomplete","arguments":"{}"}});
    decoder
        .push(format!("data: {prefix}\n\n").as_bytes())
        .unwrap();
    let raw = frame(
        "response.completed",
        "completed",
        json!([{"type":"output_text","text":"done"}]),
    );
    assert_eq!(
        decoder.push(raw.as_bytes()).err(),
        Some(DecodeError::Status)
    );
}

#[test]
fn refusal_in_finalized_part_does_not_disappear_from_terminal_message() {
    let mut decoder = ResponsesDecoder::default();
    let prefix = json!({"type":"response.content_part.done","item_id":"msg_1",
                        "output_index":0,"content_index":0,"part":{"type":"refusal","refusal":"denied"}});
    decoder
        .push(format!("data: {prefix}\n\n").as_bytes())
        .unwrap();
    let raw = frame(
        "response.completed",
        "completed",
        json!([{"type":"output_text","text":"denied"}]),
    );
    assert_eq!(
        decoder.push(raw.as_bytes()).err(),
        Some(DecodeError::Sequence)
    );
}

fn frame(kind: &str, status: &str, content: Value) -> String {
    let raw = json!({"type":kind,"response":{
        "id":"resp_a","status":status,"error":null,"output":[
            {"type":"message","id":"msg_1","role":"assistant","content":content},
            {"type":"function_call","id":"fn_2","name":"write","call_id":"c2","arguments":"{}"},
        ]
    }});
    format!("data: {raw}\n\n")
}

#[test]
fn failure_reason_survives_refusal_text() {
    let raw = frame(
        "response.failed",
        "failed",
        json!([{"type":"refusal","refusal":"denied"}]),
    );
    let mut decoder = ResponsesDecoder::default();
    decoder.push(raw.as_bytes()).unwrap();
    assert!(matches!(
        decoder.finish().unwrap().completion,
        Completion::Failed { .. }
    ));
}

#[test]
fn explicit_refusal_cannot_be_overridden_by_a_following_tool() {
    let raw = frame(
        "response.completed",
        "completed",
        json!([{"type":"refusal","refusal":"denied"}]),
    );
    let mut decoder = ResponsesDecoder::default();
    decoder.push(raw.as_bytes()).unwrap();
    let result = decoder.finish().unwrap();
    assert!(matches!(result.completion, Completion::Incomplete { .. }));
    assert!(result.tool_calls().is_empty());
}

#[test]
fn a_non_assistant_message_cannot_propose_actions() {
    let raw = frame(
        "response.completed",
        "completed",
        json!([{"type":"output_text","text":"proceed"}]),
    )
    .replace("\"assistant\"", "\"user\"");
    assert_eq!(
        ResponsesDecoder::default().push(raw.as_bytes()).err(),
        Some(DecodeError::Identity)
    );
}

#[test]
fn conflicting_streamed_refusal_cannot_authorize_a_tool() {
    let mut decoder = ResponsesDecoder::default();
    let prefix = json!({"type":"response.refusal.delta","delta":"denied","item_id":"msg_1",
                        "output_index":0,"content_index":0});
    decoder
        .push(format!("data: {prefix}\n\n").as_bytes())
        .unwrap();
    let raw = frame(
        "response.completed",
        "completed",
        json!([{"type":"output_text","text":"denied"}]),
    );
    assert_eq!(
        decoder.push(raw.as_bytes()).err(),
        Some(DecodeError::Sequence)
    );
}
