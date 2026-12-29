use serde_json::json;
use zeekagent_context::{Owner, Source, View};
use zeekagent_model_api::{Completion, Message, ModelProfile, ModelResponse, ToolCall};
use zeekagent_runtime::{Access, Cursor, Input, Step};
use zeekagent_verification::ReadinessGap;

fn response(calls: Vec<ToolCall>) -> ModelResponse {
    ModelResponse {
        response_id: None,
        text: "Transferred.".into(),
        reasoning_summary: String::new(),
        usage: Default::default(),
        completion: Completion::Completed { tool_calls: calls },
    }
}

fn pending() -> Cursor {
    let mut cursor = Cursor::start("run", 1, "developer", true).unwrap();
    cursor.accepted(&response(vec![]), "draft").unwrap();
    cursor.note_transition_gap(None).unwrap();
    cursor
}

#[test]
fn applying_new_user_input_drops_the_previous_entry_constraint() {
    let mut state = pending().checkpoint().unwrap();
    state["readiness_entry"] = json!({
        "path": "tools/main.py", "assignment": format!("sha256:{}", "1".repeat(64))
    });
    let mut cursor = Cursor::resume(state, "run", 1, "developer").unwrap();
    assert_eq!(cursor.readiness_entry().unwrap().path(), "tools/main.py");
    cursor.input_changed().unwrap();
    assert!(restore(&cursor).readiness_entry().is_none());
}

#[test]
fn a_checkpoint_cannot_nominate_an_entry_outside_the_workspace() {
    let mut state = pending().checkpoint().unwrap();
    state["readiness_entry"] = json!({
        "path": "../main.py", "assignment": format!("sha256:{}", "1".repeat(64))
    });
    assert!(Cursor::resume(state, "run", 1, "developer").is_err());
}

fn restore(cursor: &Cursor) -> Cursor {
    Cursor::resume(cursor.checkpoint().unwrap(), "run", 1, "developer").unwrap()
}

fn projection(cursor: &Cursor) -> Input {
    let model: ModelProfile =
        serde_json::from_value(json!({"name":"fixture","context_window_tokens":50000,
        "max_output_tokens":5000,"tool_calling":true,"vision":false,"structured_output":false}))
        .unwrap();
    let mut view = View::new(
        Owner {
            session_id: "s".into(),
            turn_id: "t".into(),
            run_id: "run".into(),
            generation: 1,
            invocation_id: "developer".into(),
            context_epoch: 0,
            access_revision: "r".into(),
        },
        Default::default(),
    )
    .unwrap();
    view.add(
        vec![Source {
            session_id: "s".into(),
            message_id: "original".into(),
            version: 1,
            context_epoch: 0,
            digest: "input".into(),
            message: Message::user("Verify recovery on invalid writes."),
        }],
        false,
    )
    .unwrap();
    let access = Access {
        workspace: true,
        can_write: true,
        validation: true,
        python: true,
        ..Default::default()
    };
    Input::build(&access, cursor, &view, &model, &Default::default(), true).unwrap()
}

#[test]
fn a_recovered_reminder_is_projected_once_without_becoming_a_new_instruction() {
    let mut cursor = restore(&pending());
    assert_eq!(cursor.step(), Step::Model);
    assert!(cursor.delivery.is_none());
    let input = projection(&cursor);
    assert_eq!(input.source_ids, ["original"]);
    assert!(matches!(input.request.messages.last(),
        Some(Message::RuntimeContext(line)) if line.contains("next valid operation")
    ));
    let key = cursor.model_key();
    cursor.accepted(&response(vec![]), "next").unwrap();
    let mut after = restore(&cursor);
    assert_eq!(after.step(), Step::Review);
    assert!(after.formal);
    assert_eq!(after.delivery.as_deref(), Some("next"));
    assert!(after.note_transition_gap(None).is_err());
    assert_ne!(key, after.model_key());
    assert!(
        !projection(&after)
            .request
            .messages
            .iter()
            .any(|m| matches!(m, Message::RuntimeContext(_)))
    );
}

#[test]
fn a_user_followup_supersedes_a_pending_notice_without_resetting_its_allowance() {
    let mut cursor = pending();
    cursor.input_changed().unwrap();
    let after = restore(&cursor);
    assert!(!after.readiness_available());
    assert!(
        !projection(&after)
            .request
            .messages
            .iter()
            .any(|m| matches!(m, Message::RuntimeContext(_)))
    );
}

#[test]
fn an_explicit_submission_gets_its_notice_only_via_the_matching_tool_result() {
    let mut cursor = Cursor::start("run", 1, "developer", false).unwrap();
    let mut tool = ToolCall {
        call_id: "t".into(),
        name: "submit_verification".into(),
        arguments: Default::default(),
    };
    cursor.accepted(&response(vec![tool.clone()]), "m").unwrap();
    tool.call_id = "other".into();
    assert!(cursor.note_transition_gap(Some(&tool)).is_err());
    tool.call_id = "t".into();
    let hint = cursor.note_transition_gap(Some(&tool)).unwrap();
    assert!(hint.contains("Reuse equivalent"));
    cursor
        .settled(&tool, "submit_verification", false, "receipt")
        .unwrap();
    let after = restore(&cursor);
    assert!(!after.readiness_available());
    assert_eq!(after.step(), Step::Model);
    assert!(after.formal);
    assert!(
        !projection(&after)
            .request
            .messages
            .iter()
            .any(|m| matches!(m, Message::RuntimeContext(_)))
    );
}

#[test]
fn applying_a_reminder_cannot_interrupt_a_repair_or_relabel_a_user_request() {
    let mut cursor = Cursor::start("run", 1, "developer", true).unwrap();
    cursor.accepted(&response(vec![]), "m").unwrap();
    cursor.repair = Some(json!({"issues":["failed"]}));
    assert!(cursor.note_transition_gap(None).is_err());
    let mut malformed = cursor.checkpoint().unwrap();
    malformed["readiness"] = "pending".into();
    assert!(Cursor::resume(malformed, "run", 1, "developer").is_err());
}

#[test]
fn a_short_suite_gets_one_recoverable_check_before_admitting_an_independent_review() {
    let mut cursor = Cursor::start("run", 1, "developer", true).unwrap();
    cursor.accepted(&response(vec![]), "draft").unwrap();
    let notice = cursor
        .note_readiness_gap(
            ReadinessGap::DistinctChecks {
                transition: true,
                cli_retries: true,
            },
            None,
        )
        .unwrap();
    let mut resumed = restore(&cursor);
    assert!(notice.contains("distinct named checks"));
    assert!(notice.contains("a rejection and a later check"));
    assert!(notice.contains("launch the real CLI"));
    assert!(
        projection(&resumed)
            .request
            .messages
            .iter()
            .any(|m| matches!(m, Message::RuntimeContext(text) if text == notice))
    );
    resumed.accepted(&response(vec![]), "more checks").unwrap();
    let mut current = restore(&resumed);
    assert_eq!(current.step(), Step::Review);
    assert!(
        current
            .note_readiness_gap(
                ReadinessGap::DistinctChecks {
                    transition: false,
                    cli_retries: false
                },
                None
            )
            .is_err()
    );
}

#[test]
fn unbound_measurements_and_cli_checks_share_one_resumable_developer_turn() {
    let mut cursor = Cursor::start("run", 1, "developer", true).unwrap();
    cursor.accepted(&response(vec![]), "draft").unwrap();
    let gap = ReadinessGap::ExecutionChecks {
        transition: false,
        cli_retries: true,
        distinct: false,
        measurement: true,
        boundaries: true,
        restart: false,
    };
    let note = cursor.note_readiness_gap(gap, None).unwrap();
    assert!(note.contains("timing receipt"));
    assert!(note.contains("verified CLI launches"));
    assert!(note.contains("business refusal"));
    assert!(!note.contains("next valid operation"));
    let mut saved = cursor.checkpoint().unwrap();
    let mut resumed = restore(&cursor);
    assert_eq!(
        projection(&resumed)
            .request
            .messages
            .iter()
            .filter(|m| matches!(m, Message::RuntimeContext(text) if text == note))
            .count(),
        1
    );
    resumed.accepted(&response(vec![]), "checked").unwrap();
    assert!(restore(&resumed).note_readiness_gap(gap, None).is_err());
    saved["readiness"]["pending_execution"]["measurement"] = json!(false);
    saved["readiness"]["pending_execution"]["boundaries"] = json!(false);
    assert!(Cursor::resume(saved, "run", 1, "developer").is_err());
}

#[test]
fn a_restart_gap_survives_a_checkpoint_without_asking_for_unrelated_keyed_retries() {
    let mut cursor = Cursor::start("run", 1, "developer", true).unwrap();
    cursor.accepted(&response(vec![]), "draft").unwrap();
    let gap = ReadinessGap::ExecutionChecks {
        transition: false,
        cli_retries: false,
        distinct: false,
        measurement: false,
        boundaries: false,
        restart: true,
    };
    let note = cursor.note_readiness_gap(gap, None).unwrap();
    assert!(note.contains("two launches") && !note.contains("same-key"));
    let mut resumed = restore(&cursor);
    assert!(matches!(projection(&resumed).request.messages.last(),
        Some(Message::RuntimeContext(text)) if text == note));
    resumed.accepted(&response(vec![]), "followup").unwrap();
    assert!(restore(&resumed).note_readiness_gap(gap, None).is_err());
}

#[test]
fn retry_gaps_survive_resume_and_share_the_existing_turn_with_any_recovery_gap() {
    for gap in [ReadinessGap::CliRetries, ReadinessGap::Both] {
        let mut cursor = Cursor::start("run", 1, "developer", true).unwrap();
        cursor.accepted(&response(vec![]), "draft").unwrap();
        let cycle = cursor.cycle();
        let guidance = cursor.note_readiness_gap(gap, None).unwrap();
        assert!(guidance.contains("two distinct"));
        assert!(guidance.contains("twice"));
        assert!(guidance.contains("business refusal"));
        assert!(guidance.contains("benchmarks"));
        assert_eq!(
            guidance.contains("next valid operation"),
            gap == ReadinessGap::Both
        );
        let mut resumed = restore(&cursor);
        assert_eq!(resumed.cycle(), cycle);
        let input = projection(&resumed);
        let reminders: Vec<_> = input
            .request
            .messages
            .iter()
            .filter_map(|m| match m {
                Message::RuntimeContext(text) => Some(text.as_str()),
                _ => None,
            })
            .collect();
        assert_eq!(reminders, [guidance]);
        resumed.accepted(&response(vec![]), "next").unwrap();
        let mut consumed = restore(&resumed);
        assert_eq!(consumed.step(), Step::Review);
        assert!(consumed.note_transition_gap(None).is_err());
        assert!(consumed.note_readiness_gap(gap, None).is_err());
    }
}

#[test]
fn an_explicit_retry_notice_is_sent_only_in_the_submission_result() {
    let mut cursor = Cursor::start("run", 1, "developer", true).unwrap();
    let tool = ToolCall {
        call_id: "t".into(),
        name: "submit_verification".into(),
        arguments: Default::default(),
    };
    cursor.accepted(&response(vec![tool.clone()]), "m").unwrap();
    let note = cursor
        .note_readiness_gap(ReadinessGap::CliRetries, Some(&tool))
        .unwrap();
    assert!(note.contains("CLI"));
    assert!(!note.contains("next valid operation"));
    cursor
        .settled(&tool, "submit_verification", false, "receipt")
        .unwrap();
    let after = restore(&cursor);
    assert!(!after.readiness_available());
    assert!(
        !projection(&after)
            .request
            .messages
            .iter()
            .any(|m| matches!(m, Message::RuntimeContext(_)))
    );
}
