use serde_json::{Value, json};
use zeekagent_context::observation;
use zeekagent_model_api::ToolCall;

fn call(name: &str) -> ToolCall {
    ToolCall {
        call_id: "a".into(),
        name: name.into(),
        arguments: Default::default(),
    }
}

fn receipt() -> Value {
    json!({"operation_id":"id","process_id":"p","termination":"completed","exit_code":1,
        "launch_refs":["internal-proof"],"stdout_artifact_id":"x","stdout":"start and end",
        "stderr_artifact_id":"y","stderr":"abcdefghij\u{1f7e2}klmnopqrst","stderr_preview_truncated":false})
}

#[test]
fn clip_only_granted_streams_at_scalar_boundaries_while_preserving_receipt_identity() {
    let raw = receipt().to_string();
    let text = observation(&call("run_validation"), &raw, 12, |id| id == "y");
    let row: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(row["stdout"], "start and end");
    assert_eq!(row["stderr_preview_truncated"], true);
    assert_eq!(row["stderr"].as_str().unwrap().chars().count(), 12);
    assert!(row["stderr"].as_str().unwrap().ends_with("qrst"));
    assert_eq!(row["stderr_artifact_id"], "y");
    assert_eq!(row["process_id"], "p");
    assert_eq!(row["exit_code"], 1);
    assert!(!text.contains("internal-proof"));
    assert!(raw.contains("internal-proof"));
}

#[test]
fn arbitrary_data_cannot_opt_into_receipt_handling() {
    let raw = receipt().to_string();
    for name in ["read", "mcp_tool_1", "run_browser", "read_artifact"] {
        assert_eq!(observation(&call(name), &raw, 1, |_| panic!()), raw);
    }
}

#[test]
fn suppress_a_schema_only_when_loaded_for_the_next_request() {
    let mut raw = json!({"items":[{"name":"run_shell","parameters":{"type":"object"}}]});
    let tool = call("search_tools");
    assert!(observation(&tool, &raw.to_string(), 1, |_| panic!()).contains("parameters"));
    raw["loaded_next_turn"] = json!("run_shell");
    assert!(!observation(&tool, &raw.to_string(), 1, |_| panic!()).contains("parameters"));
}

#[test]
fn an_unavailable_stream_keeps_the_original_preview_without_exposing_its_tail() {
    let mut raw = receipt();
    raw["stdout_preview_truncated"] = json!(true);
    raw["stdout_preview_tail"] = json!("not visible");
    let result = observation(&call("run"), &raw.to_string(), 8, |_| false);
    assert!(!result.contains("not visible"));
    let data: Value = serde_json::from_str(&result).unwrap();
    assert_eq!(data["stdout"], raw["stdout"]);
}
