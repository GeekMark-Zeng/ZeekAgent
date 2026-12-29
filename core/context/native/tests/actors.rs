use serde_json::json;
use zeekagent_context::{Error, project_actor};
use zeekagent_model_api::{Content, Message, ModelProfile, ModelRequest, ToolCall};

fn profile() -> ModelProfile {
    serde_json::from_value(
        json!({"name":"m","context_window_tokens":1500,"max_output_tokens":1000,
        "vision":false,"structured_output":false,"tool_calling":true}),
    )
    .unwrap()
}

fn transcript(name: &str, failed: bool) -> ModelRequest {
    let mut rows = vec![
        Message::System("Independent assignment".into()),
        Message::user("Inspect the exact revision."),
    ];
    for (number, operation) in [name, "read_file"].into_iter().enumerate() {
        let id = number.to_string();
        rows.push(Message::Assistant {
            text: String::new(),
            calls: vec![ToolCall {
                call_id: id.clone(),
                name: operation.into(),
                arguments: Default::default(),
            }],
        });
        rows.push(Message::Tool {
            call_id: id,
            failed,
            content: vec![Content::Text("x".repeat(if number == 0 {
                1800
            } else {
                100
            }))],
        });
    }
    ModelRequest::chat(rows)
}

#[test]
fn secondary_actor_drops_only_the_complete_older_read_and_retains_original_signature_positions() {
    let mut req = transcript("read_file", false);
    let projected = project_actor(&mut req, &profile(), true, 2000, |_| false).unwrap();
    assert_eq!(projected.retained, [false, true]);
    assert_eq!(projected.stats.auto_archived, 1);
    assert_eq!(req.messages.len(), 4);
    assert!(matches!(&req.messages[3],Message::Tool{call_id,..} if call_id=="1"));
    assert!(projected.estimated_input <= 500);
}

#[test]
fn failed_checks_writes_and_review_receipts_remain_protected() {
    for (name, failed) in [
        ("read_file", true),
        ("edit_file", false),
        ("run_browser", false),
        ("run_validation", false),
    ] {
        let mut req = transcript(name, failed);
        assert!(matches!(
            project_actor(&mut req, &profile(), true, 2000, |_| false),
            Err(Error::Capacity)
        ));
        assert_eq!(req.messages.len(), 6);
    }
}

#[test]
fn disabling_compaction_keeps_the_secondary_actor_within_the_same_declared_window() {
    let mut req = transcript("read_file", false);
    assert!(matches!(
        project_actor(&mut req, &profile(), false, 2000, |_| false),
        Err(Error::Capacity)
    ));
}

#[test]
fn a_mismatched_receipt_is_rejected_even_if_it_would_be_removed() {
    let mut req = transcript("read_file", false);
    req.messages.swap(3, 5);
    assert!(matches!(
        project_actor(&mut req, &profile(), true, 2000, |_| false),
        Err(Error::Incomplete)
    ));
}
