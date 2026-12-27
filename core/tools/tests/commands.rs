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
fn a_validation_without_inputs_is_actionable_and_never_selects_the_entire_workspace() {
    let tools = ["run_shell".to_owned(), "run_validation".to_owned()]
        .into_iter()
        .collect::<std::collections::BTreeSet<_>>();
    let surface = Surface::new(Mode::Single, tools.clone(), tools);
    let mut call = ToolCall {
        call_id: "check".into(),
        name: "run".into(),
        arguments: json!({"program":"node", "argv":["--version"], "target":"validation"})
            .as_object()
            .unwrap()
            .clone(),
    };
    let reason = surface.resolve(&call).err().unwrap().to_string();
    assert!(reason.contains("input_paths"), "{reason}");
    assert!(reason.contains("explicit"), "{reason}");
    call.arguments.insert("input_paths".into(), json!(["."]));
    let resolved = surface.resolve(&call).unwrap();
    assert_eq!(resolved.name, "run_validation");
    assert_eq!(resolved.arguments["input_paths"], json!(["."]));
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

fn isolated(mode: Mode) -> Surface {
    let tools: std::collections::BTreeSet<_> = ["run_shell", "run_validation", "run_browser"]
        .into_iter()
        .map(str::to_owned)
        .collect();
    Surface::new(mode, tools.clone(), tools).with_container(true)
}

fn proposal(name: &str, args: Value) -> ToolCall {
    ToolCall {
        call_id: "container".into(),
        name: name.into(),
        arguments: args.as_object().unwrap().clone(),
    }
}

#[test]
fn packaged_webkit_is_an_explicit_local_browser_choice_in_both_modes() {
    for mode in [Mode::Single, Mode::Standard] {
        let available = std::collections::BTreeSet::from(["run_browser".to_owned()]);
        let surface = Surface::new(mode, available.clone(), available);
        let browser = proposal(
            "run_browser",
            json!({
                "engine":"webkit","entry_path":"app.html","input_paths":["app.html"],"calls":[]
            }),
        );
        let task = surface.resolve(&browser).unwrap();
        assert_eq!(task.arguments["engine"], "webkit");
        assert!(surface.with_container(true).resolve(&browser).is_err());
    }
}

#[test]
fn the_isolated_shell_only_offers_linux_commands_and_explicit_destinations() {
    let surface = isolated(Mode::Standard);
    let offered = surface.offered();
    assert_eq!(offered.len(), 1);
    let args = json!({"command":"node build.js","shell":"sh","network_targets":[{"host":"sample.invalid","port":443}]});
    assert!(surface.resolve(&proposal("run_shell", args)).is_ok());
    for args in [
        json!({"command":"dir","shell":"cmd"}),
        json!({"program":"node","sandbox_permissions":"require_escalated","justification":"host"}),
        json!({"program":"node","write_paths":["out"]}),
        json!({"program":"node","network_targets":[{"host":"demo.invalid","port":0}]}),
    ] {
        assert!(surface.resolve(&proposal("run_shell", args)).is_err());
    }
}

#[test]
fn the_single_agent_container_alias_only_selects_direct_workspace_programs() {
    let surface = isolated(Mode::Single);
    let offered = surface.offered();
    let definition = offered.iter().find(|t| t.name == "run").unwrap();
    assert_eq!(
        definition.parameters["properties"]["target"]["enum"],
        json!(["workspace"])
    );
    let args = json!({"target":"workspace","program":"node","argv":[]});
    assert_eq!(
        surface.resolve(&proposal("run", args)).unwrap().name,
        "run_shell"
    );
    assert!(
        surface
            .resolve(&proposal("run", json!({"program":"node","argv":[]})))
            .is_err()
    );
}
