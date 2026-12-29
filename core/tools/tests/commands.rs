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
fn a_malformed_file_revision_names_the_field_without_guessing_the_latest_digest() {
    let tools = ["edit_file".to_owned()]
        .into_iter()
        .collect::<std::collections::BTreeSet<_>>();
    let surface = Surface::new(Mode::Standard, tools.clone(), tools);
    let bad = format!("sha256:{}", "1".repeat(62));
    let mut call = ToolCall {
        call_id: "edit".into(),
        name: "edit_file".into(),
        arguments: json!({"path":"main.rs","expected_digest":bad,
            "edits":[{"old_text":"one","new_text":"two"}]})
        .as_object()
        .unwrap()
        .clone(),
    };
    let reason = surface.resolve(&call).err().unwrap().to_string();
    assert!(
        reason.contains("expected_digest") && !reason.contains(&bad),
        "{reason}"
    );
    call.arguments.insert(
        "expected_digest".into(),
        json!(format!("sha256:{}", "a".repeat(64))),
    );
    assert!(surface.resolve(&call).is_ok());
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
        arguments: json!({"program":"node", "argv":["verify.mjs"], "target":"validation"})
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
fn an_explicit_empty_snapshot_is_supported_without_inheriting_file_or_host_access() {
    for (mode, name) in [(Mode::Single, "run"), (Mode::Standard, "run_validation")] {
        let probe = json!({"program":"node","argv":["-p","process.version"],"input_paths":[]});
        let surface = local(mode, false);
        let schema = surface
            .offered()
            .into_iter()
            .find(|t| t.name == name)
            .unwrap();
        let validator = jsonschema::validator_for(&Value::Object(schema.parameters)).unwrap();
        assert!(validator.is_valid(&probe));
        let request = surface.resolve(&proposal(name, probe.clone())).unwrap();
        assert_eq!(request.name, "run_validation");
        assert_eq!(request.arguments["input_paths"], json!([]));
        for field in ["cwd", "remeasure_process_id", "sandbox_permissions"] {
            let mut invalid = probe.clone();
            invalid[field] = json!("subdir");
            assert!(!allowed(mode, name, invalid), "{field}");
        }
    }
}

#[test]
fn a_named_test_can_use_its_directory_but_never_an_empty_input_list() {
    for workspace in [false, true] {
        let mut names =
            std::collections::BTreeSet::from(["run_validation".into(), "write_file".into()]);
        if workspace {
            names.insert("run_shell".into());
        }
        let surface = Surface::new(Mode::Single, names.clone(), names).with_python(true);
        let run = surface
            .offered()
            .into_iter()
            .find(|t| t.name == "run")
            .unwrap();
        let validator = jsonschema::validator_for(&Value::Object(run.parameters)).unwrap();
        let key = "quick:0123456789abcdef";
        assert!(validator.is_valid(&json!({"test_set":key})));
        assert!(validator.is_valid(&json!({"test_set":key,"input_paths":["src"]})));
        assert!(!validator.is_valid(&json!({"test_set":key,"input_paths":[]})));
    }
}

#[test]
fn compact_command_contract_keeps_workspace_only_fields_out_of_validation() {
    let surface = local(Mode::Single, false);
    let run = surface
        .offered()
        .into_iter()
        .find(|t| t.name == "run")
        .unwrap();
    let validator = jsonschema::validator_for(&Value::Object(run.parameters)).unwrap();
    for args in [
        json!({"program":"node","argv":[],"input_paths":["a"],"background":true}),
        json!({"program":"node","argv":[],"input_paths":["a"],"write_paths":["a"]}),
        json!({"program":"node","argv":[],"input_paths":[],"cwd":"src"}),
        json!({"program":"node","argv":[],"target":"workspace","input_paths":[]}),
        json!({"program":"node","argv":[],"target":"workspace","sandbox_permissions":"require_escalated"}),
        json!({"program":"node","argv":[],"target":"workspace","remeasure_process_id":"process"}),
        json!({"program":"node","argv":[],"target":"workspace","background":true}),
        json!({"program":"node","argv":[],"target":"validation","input_paths":[]}),
    ] {
        assert_eq!(
            validator.is_valid(&args),
            surface.resolve(&proposal("run", args.clone())).is_ok(),
            "{args}"
        );
    }
}

#[test]
fn a_bare_version_query_can_only_infer_no_workspace_inputs() {
    let surface = local(Mode::Single, false);
    for arg in ["--version", "-v"] {
        let args = json!({"program":"node","argv":[arg]});
        let request = surface.resolve(&proposal("run", args)).unwrap();
        assert_eq!(request.name, "run_validation");
        assert_eq!(request.arguments["input_paths"], json!([]));
    }
    for args in [
        json!({"program":"node","argv":["-v","project.mjs"]}),
        json!({"program":"node","argv":["--version"],"cwd":"module"}),
        json!({"program":"node","argv":["--version"],"input_paths":null}),
        json!({"program":"node","argv":["-p","process.version"]}),
    ] {
        assert!(surface.resolve(&proposal("run", args)).is_err());
    }
    let workspace = json!({"program":"node","argv":["-v"],"target":"workspace"});
    let command = surface.resolve(&proposal("run", workspace)).unwrap();
    assert_eq!(command.name, "run_shell");
    assert!(command.arguments.get("input_paths").is_none());
}

#[test]
fn compact_run_schema_requires_files_for_node_even_when_workspace_commands_are_available() {
    for installed in [false, true] {
        let tools = std::collections::BTreeSet::from([
            "run_validation".into(),
            "run_shell".into(),
            "edit_file".into(),
        ]);
        let surface = Surface::new(Mode::Single, tools.clone(), tools).with_python(installed);
        let run = surface
            .offered()
            .into_iter()
            .find(|tool| tool.name == "run")
            .unwrap();
        let schema = Value::Object(run.parameters);
        let check = jsonschema::validator_for(&schema).unwrap();
        let mut node = json!({"program":"node","argv":["--version"]});
        assert!(!check.is_valid(&node));
        node["target"] = json!("workspace");
        assert!(check.is_valid(&node));
        node["target"] = json!("validation");
        assert!(!check.is_valid(&node));
        node["input_paths"] = json!(["src"]);
        assert!(check.is_valid(&node));
    }
}

#[test]
fn invalid_edit_feedback_names_the_allowed_fields_without_echoing_the_contents() {
    let tools = std::collections::BTreeSet::from(["edit_file".into()]);
    let surface = Surface::new(Mode::Single, tools.clone(), tools);
    let call = proposal(
        "edit",
        json!({"path":"file","expected_digest":format!("sha256:{}", "f".repeat(64)),
        "edits":[{"old_text":"confidential","new_text":"new","extra":true}]}),
    );
    let reason = surface.resolve(&call).err().unwrap().to_string();
    for name in ["old_text", "new_text", "replace_all"] {
        assert!(reason.contains(name), "{reason}");
    }
    assert!(!reason.contains("confidential"));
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

fn local(mode: Mode, pwsh: bool) -> Surface {
    let tools = std::collections::BTreeSet::from([
        "run_shell".into(),
        "run_validation".into(),
        "search_tools".into(),
    ]);
    let native = zeekagent_tools::LocalPrograms {
        programs: vec!["node".into()],
        pwsh,
    };
    Surface::new(mode, tools.clone(), tools).with_local_programs(Some(&native))
}

#[test]
fn powershell_seven_requires_a_current_explicit_contained_script_offer() {
    let command = json!({"shell":"pwsh","command":"Get-ChildItem"});
    let accepted = proposal("run_shell", command.clone());
    let enabled = local(Mode::Standard, true);
    assert!(enabled.resolve(&accepted).is_ok());
    let tools = enabled.offered();
    let commands = tools.iter().find(|t| t.name == "run_shell").unwrap();
    assert_eq!(
        commands.parameters["properties"]["program"]["enum"],
        json!(["node"])
    );
    assert_eq!(
        commands.parameters["properties"]["shell"]["enum"],
        json!(["default", "powershell", "cmd", "pwsh"])
    );
    let mut host = command;
    host["sandbox_permissions"] = json!("require_escalated");
    host["justification"] = json!("review");
    assert!(enabled.resolve(&proposal("run_shell", host)).is_err());
    for tool in ["run_shell", "run_validation"] {
        assert!(
            enabled
                .resolve(&proposal(
                    tool,
                    json!({"program":"pwsh","argv":[],"input_paths":["."]})
                ))
                .is_err()
        );
    }
    let restored = local(Mode::Standard, false);
    assert!(restored.resolve(&accepted).is_err());
    let (found, _) = restored
        .search(&json!({"query":"run_shell","include_schema":true}))
        .unwrap();
    assert!(!found.to_string().contains("pwsh"));
}

#[test]
fn compact_local_and_container_programs_keep_separate_invocation_contracts() {
    let compact = local(Mode::Single, true);
    let (summary, _) = compact.search(&json!({"query":"run_shell"})).unwrap();
    assert!(!summary.to_string().contains("PowerShell"));
    assert!(summary.to_string().contains("target workspace"));
    let tools = compact.offered();
    let props = &tools.iter().find(|t| t.name == "run").unwrap().parameters["properties"];
    assert!(props.get("shell").is_none() && props.get("command").is_none());
    assert_eq!(props["program"]["enum"], json!(["node"]));
    let script = proposal(
        "run",
        json!({"target":"workspace","shell":"pwsh","command":"Get-Date"}),
    );
    assert!(compact.resolve(&script).is_err());
    let linux = proposal(
        "run",
        json!({"target":"workspace","program":"cargo","argv":["test"]}),
    );
    assert!(compact.resolve(&linux).is_err());
    let container = compact.with_container(true);
    assert!(container.resolve(&linux).is_ok());
    let tools = container.offered();
    let props = &tools.iter().find(|t| t.name == "run").unwrap().parameters["properties"];
    assert!(props["program"].get("enum").is_none());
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

#[test]
fn read_selectors_and_branch_fields_match_the_offered_contract() {
    for artifact in [false, true] {
        let mut names =
            std::collections::BTreeSet::from(["read_file".to_owned(), "list_directory".into()]);
        if artifact {
            names.insert("read_artifact".into());
        }
        let api = Surface::new(Mode::Single, names.clone(), names);
        let schema = api
            .offered()
            .into_iter()
            .find(|t| t.name == "read")
            .unwrap();
        let validator = jsonschema::validator_for(&Value::Object(schema.parameters)).unwrap();
        for args in [
            json!({"path":"main.rs","max_lines":9}),
            json!({"directory":".","limit":22}),
            json!({"artifact_id":"stored","offset":40}),
            json!({}),
            json!({"directory":".","path":"main.rs"}),
            json!({"directory":".","max_lines":1}),
            json!({"path":"main.rs","limit":4}),
            json!({"artifact_id":"stored","start_line":1}),
        ] {
            assert_eq!(
                validator.is_valid(&args),
                api.resolve(&proposal("read", args.clone())).is_ok(),
                "{args}"
            );
        }
    }
}
