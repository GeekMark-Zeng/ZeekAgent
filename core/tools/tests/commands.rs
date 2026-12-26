use serde_json::{Value, json};
use zeekagent_model_api::ToolCall;
use zeekagent_tools::{Mode, Surface};

fn allowed(mode: Mode, name: &str, args: Value) -> bool {
    let tools = ["run_shell".to_owned(), "run_validation".to_owned()].into();
    let selected = ["run_shell".to_owned(), "run_validation".to_owned()].into();
    Surface::new(mode, tools, selected)
        .resolve(&ToolCall {
            call_id: "command".into(),
            name: name.into(),
            arguments: args.as_object().unwrap().clone(),
        })
        .is_ok()
}

#[test]
fn compressed_run_does_not_accept_a_hidden_script_form() {
    let script = json!({"target":"workspace","command":"echo data"});
    assert!(!allowed(Mode::Single, "run", script));
}

#[test]
fn a_shell_request_selects_one_execution_form() {
    for args in [
        json!({"program":"node","command":"echo ambiguous"}),
        json!({"argv":["a"]}),
        json!({"command":"echo a","argv":["b"]}),
        json!({"program":"node","shell":"cmd"}),
        json!({"command":" "}),
    ] {
        assert!(!allowed(Mode::Standard, "run_shell", args));
    }
    assert!(allowed(
        Mode::Standard,
        "run_shell",
        json!({"command":"echo a"})
    ));
}

#[test]
fn requesting_host_access_requires_an_explicit_reason() {
    for reason in [Value::Null, json!(""), json!("   ")] {
        assert!(!allowed(
            Mode::Standard,
            "run_shell",
            json!({"program":"node","sandbox_permissions":"require_escalated","justification":reason})
        ));
    }
}

#[test]
fn requesting_host_access_cannot_change_a_frozen_validation_boundary() {
    let command = json!({"program":"node","argv":["app.js"],"input_paths":["app.js"],
        "sandbox_permissions":"require_escalated","justification":"Run on the host."});
    assert!(!allowed(Mode::Standard, "run_validation", command.clone()));
    assert!(!allowed(Mode::Single, "run", command));
}
