use serde_json::{Value, json};
use zeekagent_context::{Owner, Source, View};
use zeekagent_model_api::{Completion, Message, ModelProfile, ModelResponse, ToolCall};
use zeekagent_runtime::{Access, Cursor, Error, Input, Intent, ReviewPolicy, Step, Transition};
use zeekagent_tools::Invalid;

fn cursor() -> Cursor {
    Cursor::start("run", 1, "actor", false).unwrap()
}

#[test]
fn a_rejected_request_consumes_only_its_own_identity_and_never_skips_a_pending_tool() {
    let mut execution = Cursor::start("run", 1, "actor", true).unwrap();
    let mut saved = execution.checkpoint().unwrap();
    let rejected = execution.model_key();
    assert_eq!(
        execution.skip_rejected_request("other"),
        Err(Error::Invalid)
    );
    execution.skip_rejected_request(&rejected).unwrap();
    saved["cycle"] = json!(1);
    assert_eq!(execution.checkpoint().unwrap(), saved);
    assert_eq!(
        execution.skip_rejected_request(&rejected),
        Err(Error::Invalid)
    );
    execution
        .accepted(
            &response(vec![call("read", json!({"path":"a.txt"}))]),
            "reply",
        )
        .unwrap();
    let proposal = execution.checkpoint().unwrap();
    assert_eq!(
        execution.skip_rejected_request(&execution.model_key()),
        Err(Error::Invalid)
    );
    assert_eq!(execution.checkpoint().unwrap(), proposal);
}

fn call(name: &str, args: Value) -> ToolCall {
    ToolCall {
        call_id: "call1".into(),
        name: name.into(),
        arguments: args.as_object().unwrap().clone(),
    }
}
fn response(calls: Vec<ToolCall>) -> ModelResponse {
    ModelResponse {
        response_id: None,
        text: "seen".into(),
        reasoning_summary: String::new(),
        usage: Default::default(),
        completion: Completion::Completed { tool_calls: calls },
    }
}
fn reader() -> Access {
    Access {
        workspace: true,
        single: true,
        ..Default::default()
    }
}
fn editable() -> Access {
    Access {
        can_write: true,
        validation: true,
        ..reader()
    }
}
fn tools(access: &Access, cursor: &Cursor) -> Vec<String> {
    access
        .tools(cursor)
        .offered()
        .into_iter()
        .map(|v| v.name)
        .collect()
}

fn supplement() -> (Access, Cursor) {
    let access = Access {
        single: false,
        command: true,
        delegate: true,
        disabled: ["dynamic_tools".to_owned()].into(),
        ..editable()
    };
    let mut state = Cursor::start("run", 1, "actor", true).unwrap();
    state.reviewed = Some("first".into());
    state.repair = Some(
        json!({"test_only":{"path":"test.mjs","digest":format!("sha256:{}", "a".repeat(64))}}),
    );
    (access, state)
}

#[test]
fn supplement_does_not_offer_a_general_execution_channel() {
    let (access, state) = supplement();
    let offered = tools(&access, &state);
    assert!(offered.iter().any(|s| s == "edit_file"));
    assert!(offered.iter().any(|s| s == "run_validation"));
    for denied in [
        "write_file",
        "delete_file",
        "run_shell",
        "start_agent_task",
        "run_workflow",
    ] {
        assert!(!offered.iter().any(|s| s == denied), "{denied}");
    }
}

#[test]
fn an_existing_test_only_checkpoint_cannot_be_rebound_to_a_program_or_an_invalid_digest() {
    for (key, value) in [
        ("path", "program.mjs"),
        ("path", "../test.mjs"),
        ("digest", "draft"),
    ] {
        let (_, mut state) = supplement();
        state.repair.as_mut().unwrap()["test_only"][key] = json!(value);
        assert!(
            Cursor::resume(state.checkpoint().unwrap(), "run", 1, "actor").is_err(),
            "{value}"
        );
    }
}

#[test]
fn losing_validation_authority_also_closes_the_supplement_edit() {
    for revoked in [
        "command", "binding", "mode", "runner", "registry", "programs",
    ] {
        let (mut access, state) = supplement();
        match revoked {
            "command" => access.validation = false,
            "binding" => {
                access.disabled.insert("automatic_evidence_binding".into());
            }
            "mode" => access.single = true,
            "runner" => access.container = true,
            "programs" => {
                access.local_programs = Some(zeekagent_tools::LocalPrograms {
                    programs: vec![],
                    pwsh: false,
                })
            }
            _ => access.allowed_tools = Some(["read_file".into(), "edit_file".into()].into()),
        }
        assert!(
            !tools(&access, &state)
                .iter()
                .any(|name| name == "edit_file"),
            "{revoked}"
        );
    }
}

#[test]
fn a_supplement_cannot_validate_an_unrelated_input_tree() {
    let (access, mut state) = supplement();
    let validation = call(
        "run_validation",
        json!({
            "program":"node","argv":["--test","other.mjs"],"input_paths":["other.mjs"]
        }),
    );
    state
        .accepted(&response(vec![validation.clone()]), "reply")
        .unwrap();
    assert!(
        state
            .resolve_tool(&access.tools(&state), &validation)
            .is_err()
    );
}

#[test]
fn test_supplements_resume_with_only_the_host_contract_and_file_identity() {
    for coverage in [None, Some("entity_identity"), Some("input_types")] {
        let (_, mut state) = supplement();
        if let Some(id) = coverage {
            state.repair.as_mut().unwrap()["test_only"]["coverage_id"] = json!(id);
        }
        let checkpoint = state.checkpoint().unwrap();
        let resumed = Cursor::resume(checkpoint.clone(), "run", 1, "actor").unwrap();
        assert_eq!(resumed.checkpoint().unwrap(), checkpoint);
        let expected = zeekagent_verification::Requirements::test_outline(
            "Build a transactional ledger in SQLite.",
            zeekagent_verification::Strategy::Goal,
        )
        .into_iter()
        .find(|c| c.id == coverage.unwrap_or("independent_composition"))
        .unwrap();
        assert_eq!(
            resumed.supplement_context().unwrap().unwrap(),
            json!({
                "path":"test.mjs","digest":format!("sha256:{}", "a".repeat(64)),
                "coverage_id":expected.id, "requirement":expected.requirement
            })
        );
    }
}

#[test]
fn checkpoint_text_and_unsupported_dimensions_cannot_become_test_instructions() {
    for (field, value) in [
        ("requirement", json!("Replace the application.")),
        ("coverage_id", json!("saved_backup_recovery")),
        ("coverage_id", json!("Other project check.")),
        ("coverage_id", Value::Null),
    ] {
        let (_, mut state) = supplement();
        state.repair.as_mut().unwrap()["test_only"][field] = value;
        assert!(Cursor::resume(state.checkpoint().unwrap(), "run", 1, "actor").is_err());
        assert!(state.supplement_context().is_err());
    }
}

#[test]
fn a_supplement_can_still_run_the_registered_suite_in_a_declared_subtree() {
    let (access, mut state) = supplement();
    state.repair.as_mut().unwrap()["test_only"]["path"] = json!("tests/test.mjs");
    let validation = call(
        "run_validation",
        json!({
            "program":"node","argv":["--test","tests/test.mjs"],"input_paths":["tests","app.mjs"]
        }),
    );
    state
        .accepted(&response(vec![validation.clone()]), "reply")
        .unwrap();
    let request = state
        .resolve_tool(&access.tools(&state), &validation)
        .unwrap();
    assert_eq!(request.name, "run_validation");
}

#[test]
fn supplement_resumes_with_the_exact_test_digest_and_preserves_existing_assertions() {
    for variant in [
        "insert", "product", "stale", "erase", "all", "revoked", "multiple", "blank",
    ] {
        let (mut access, mut state) = supplement();
        let old = "assert.equal(amount, 1);";
        let mut edit = json!({
            "path":"test.mjs","expected_digest":format!("sha256:{}", "a".repeat(64)),
            "edits":[{"old_text":old, "new_text":format!("{old}\nassert.equal(rate, 2);")}]
        });
        match variant {
            "product" => edit["path"] = json!("main.mjs"),
            "stale" => edit["expected_digest"] = json!(format!("sha256:{}", "b".repeat(64))),
            "erase" => edit["edits"][0]["new_text"] = json!(""),
            "all" => edit["edits"][0]["replace_all"] = json!(true),
            "multiple" => edit["edits"] = json!([edit["edits"][0], edit["edits"][0]]),
            "blank" => edit["edits"][0]["new_text"] = json!(format!("{old}\n   ")),
            "revoked" => access.can_write = false,
            _ => (),
        }
        let proposal = call("edit_file", edit);
        state
            .accepted(&response(vec![proposal.clone()]), "reply")
            .unwrap();
        let resumed = Cursor::resume(state.checkpoint().unwrap(), "run", 1, "actor").unwrap();
        let accepted = resumed
            .resolve_tool(&access.tools(&resumed), &proposal)
            .is_ok();
        assert_eq!(accepted, variant == "insert", "{variant}");
    }
}

#[test]
fn single_developer_uses_only_the_four_development_aliases_and_discovery() {
    assert_eq!(
        tools(&editable(), &cursor()),
        ["edit", "read", "run", "search_tools", "write"]
    );
}

#[test]
fn autonomous_delivery_is_bound_by_the_host_and_not_granted_by_a_checkpoint() {
    let mut c = cursor();
    c.use_self_checks().unwrap();
    for (name, tool, failed) in [
        ("write", "write_file", false),
        ("run", "run_validation", true),
        ("edit", "edit_file", false),
        ("run", "run_validation", false),
    ] {
        let proposal = call(name, json!({}));
        c.accepted(&response(vec![proposal.clone()]), "working")
            .unwrap();
        assert_eq!(
            c.settled(&proposal, tool, failed, "result").unwrap(),
            Transition::Continue
        );
    }
    let saved = c.checkpoint().unwrap();
    let mut restored = Cursor::resume(saved.clone(), "run", 1, "actor").unwrap();
    restored.use_self_checks().unwrap();
    restored.accepted(&response(vec![]), "answer").unwrap();
    restored.observe_changes(2);
    assert_eq!(restored.step(), Step::Complete);
    assert_eq!(restored.delivery.as_deref(), Some("answer"));
    let mut controlled = Cursor::resume(saved, "run", 1, "actor").unwrap();
    controlled.accepted(&response(vec![]), "answer").unwrap();
    assert_eq!(controlled.step(), Step::Review);
}

#[test]
fn an_existing_review_cannot_switch_to_autonomous_delivery() {
    let mut c = cursor();
    c.require_review();
    c.accepted(&response(vec![]), "answer").unwrap();
    assert!(c.use_self_checks().is_err());
    assert_eq!(c.step(), Step::Review);
}

#[test]
fn command_deadlines_follow_the_frozen_run_in_both_harnesses() {
    for single in [true, false] {
        for seconds in [37_u64, 900, 7200] {
            let mut state = cursor();
            let access = Access {
                single,
                command: true,
                browser: true,
                tool_timeout_seconds: Some(seconds),
                ..editable()
            };
            for (name, ceiling) in [
                ("run_validation", 3600),
                ("run_shell", 3600),
                ("run_browser", 600),
            ] {
                let expected = json!(seconds.min(ceiling));
                let (found, loaded) = access
                    .tools(&state)
                    .search(&json!({"query":name,"include_schema":true,"load":true}))
                    .unwrap();
                let item = &found["items"][0];
                assert_eq!(
                    item["parameters"]["properties"]["timeout_seconds"]["maximum"],
                    expected
                );
                state.loaded.insert(loaded.unwrap());
                let offered = access
                    .tools(&state)
                    .offered()
                    .into_iter()
                    .find(|tool| tool.name == item["call_as"])
                    .unwrap();
                assert_eq!(
                    offered.parameters["properties"]["timeout_seconds"]["maximum"],
                    expected
                );
            }
        }
    }
}

#[test]
fn frozen_validation_describes_where_tests_can_write() {
    for single in [true, false] {
        let access = Access {
            single,
            ..editable()
        };
        let name = if single { "run" } else { "run_validation" };
        let tool = access
            .tools(&cursor())
            .offered()
            .into_iter()
            .find(|tool| tool.name == name)
            .unwrap();
        assert!(tool.description.contains("read-only"));
        assert!(tool.description.contains("ZEEK_VALIDATION_SCRATCH"));
    }
}

#[test]
fn no_ordinary_delegation_is_discoverable_in_single_mode() {
    let mut access = editable();
    access.delegate = true;
    assert!(access.extension_tools.add(extension("delegate")).is_err());
    let surface = access.tools(&cursor());
    let info = surface.search(&json!({"query":"delegate"})).unwrap();
    assert!(info.0["items"].as_array().unwrap().is_empty());
}

#[test]
fn loaded_write_aliases_are_not_permissions() {
    let mut state = cursor();
    state.loaded.extend([
        "write_file".into(),
        "run_shell".into(),
        "delete_file".into(),
    ]);
    assert_eq!(tools(&reader(), &state), ["read", "search_tools"]);
    let create = call("write", json!({"path":"file","content":"x"}));
    assert!(matches!(
        reader().tools(&state).resolve(&create),
        Err(Invalid::Unavailable)
    ));
}
#[test]
fn deny_extension_shadowing_of_a_revoked_builtin() {
    let mut access = reader();
    assert!(access.extension_tools.add(extension("write_file")).is_err());
    assert!(!tools(&access, &cursor()).contains(&"write".to_string()));
}

fn extension(name: &str) -> zeekagent_model_api::ToolDefinition {
    zeekagent_model_api::ToolDefinition {
        name: name.into(),
        description: "Search private project documentation".into(),
        parameters:
            json!({"type":"object","required":["topic"],"properties":{"topic":{"type":"string"}}})
                .as_object()
                .unwrap()
                .clone(),
        strict: zeekagent_model_api::Parameter::Omitted,
    }
}

#[test]
fn explicit_extension_discovery_is_revocable_after_checkpoint() {
    let mut access = reader();
    access
        .extension_tools
        .add(extension("project_docs"))
        .unwrap();
    let mut c = cursor();
    let (info, name) = access
        .tools(&c)
        .search(&json!({"query":"project_docs","include_schema":true,"load":true}))
        .unwrap();
    assert_eq!(info["items"][0]["parameters"]["required"], json!(["topic"]));
    c.loaded.insert(name.unwrap());
    let tool = call("project_docs", json!({"topic":"version"}));
    assert!(access.tools(&c).resolve(&tool).is_ok());
    assert!(
        access
            .tools(&c)
            .resolve(&call("project_docs", json!({})))
            .is_err()
    );
    assert!(reader().tools(&c).resolve(&tool).is_err());
}

#[test]
fn extension_schema_may_not_resolve_remote_resources() {
    let mut tool = extension("remote");
    tool.parameters["properties"]["topic"] = json!({"$ref":"https://example.invalid/schema"});
    assert_eq!(reader().extension_tools.add(tool), Err(Invalid::Arguments));
}

#[test]
fn unadvertised_native_names_cannot_bypass_alias_dispatch() {
    let direct = call("read_file", json!({"path":"file"}));
    assert!(matches!(
        editable().tools(&cursor()).resolve(&direct),
        Err(Invalid::Unavailable)
    ));
}

#[test]
fn merged_read_schema_cannot_mix_selectors_or_parameters() {
    let surface = reader().tools(&cursor());
    assert!(matches!(
        surface.resolve(&call("read", json!({"path":"x","directory":"."}))),
        Err(Invalid::Selector)
    ));
    assert!(matches!(
        surface.resolve(&call("read", json!({"directory":".","max_lines":3}))),
        Err(Invalid::Arguments)
    ));
    let target = surface
        .resolve(&call("read", json!({"directory":"."})))
        .unwrap();
    assert_eq!(target.name, "list_directory");
    assert_eq!(target.arguments, json!({"path":"."}));
}

#[test]
fn load_appears_only_after_the_next_boundary() {
    let mut state = cursor();
    let current = reader().tools(&state);
    let (_, name) = current
        .search(&json!({"query":"manage_context","include_schema":true,"load":true}))
        .unwrap();
    state.loaded.insert(name.unwrap());
    let examine = call("manage_context", json!({"action":"inspect"}));
    assert!(current.resolve(&examine).is_err());
    assert_eq!(
        reader().tools(&state).resolve(&examine).unwrap().name,
        "manage_context"
    );
}

#[test]
fn disabling_discovery_cannot_preload_unbound_file_tools() {
    let mut access = Access {
        external_reads: true,
        disabled: ["dynamic_tools".to_owned()].into(),
        ..Default::default()
    };
    for single in [false, true] {
        access.single = single;
        access.disabled.insert("simplified_execution".to_owned());
        let names = tools(&access, &cursor());
        assert!(names.contains(&"ask_user".to_owned()));
        assert!(names.iter().all(|name| !matches!(
            name.as_str(),
            "read_file" | "list_directory" | "search_files" | "search_content" | "search_tools"
        )));
    }
}

#[test]
fn restored_external_read_selection_obeys_current_authorization() {
    let mut state = cursor();
    let mut access = Access {
        external_reads: true,
        ..Default::default()
    };
    let (_, name) = access
        .tools(&state)
        .search(&json!({"query":"list_directory","load":true}))
        .unwrap();
    state.loaded.insert(name.unwrap());
    let restored = Cursor::resume(state.checkpoint().unwrap(), "run", 1, "actor").unwrap();
    let request = call("list_directory", json!({"path":"C:/approved"}));
    assert!(access.tools(&restored).resolve(&request).is_ok());
    access.external_reads = false;
    assert!(matches!(
        access.tools(&restored).resolve(&request),
        Err(Invalid::Unavailable)
    ));
    assert!(
        access
            .tools(&restored)
            .search(&json!({"query":"list_directory","load":true}))
            .is_err()
    );
}

#[test]
fn standard_harness_keeps_concrete_names() {
    let standard = Access {
        single: false,
        ..editable()
    };
    let selected = tools(&standard, &cursor());
    assert!(selected.contains(&"read_file".to_string()));
    assert!(!selected.contains(&"read".to_string()));
}

#[test]
fn validation_is_not_a_live_worktree_command() {
    let surface = editable().tools(&cursor());
    let validate = call(
        "run",
        json!({"program":"python","argv":["-V"],"input_paths":["x"],"write_paths":[]}),
    );
    let result = surface.resolve(&validate).unwrap();
    assert_eq!(result.name, "run_validation");
    assert!(result.arguments.get("write_paths").is_none());
    assert!(
        surface
            .resolve(&call(
                "run",
                json!({"target":"workspace","program":"python","argv":[]})
            ))
            .is_err()
    );
}
#[test]
fn persisted_proposals_cannot_be_rebound_to_a_different_input() {
    let mut c = cursor();
    c.accepted(&response(vec![call("read", json!({"path":"a"}))]), "m")
        .unwrap();
    let snapshot = c.checkpoint().unwrap();
    let c = Cursor::resume(snapshot.clone(), "run", 1, "actor").unwrap();
    assert_eq!(
        c.verify(&call("read", json!({"path":"b"}))),
        Err(Error::Proposal)
    );
    assert!(Cursor::resume(snapshot, "run", 2, "actor").is_err());
}

#[test]
fn delivery_after_writes_always_waits_for_verification() {
    let mut c = cursor();
    let write = call("write", json!({"path":"a","content":"added"}));
    c.accepted(&response(vec![write.clone()]), "m").unwrap();
    c.settled(&write, "write_file", false, "hash").unwrap();
    c.accepted(&response(vec![]), "final").unwrap();
    assert_eq!(c.step(), Step::Review);
}

#[test]
fn unsuccessful_program_may_have_changed_the_checkout() {
    let mut c = cursor();
    let tool = call("run_shell", json!({"program":"node","argv":["build.js"]}));
    c.accepted(&response(vec![tool.clone()]), "m").unwrap();
    c.settled(&tool, "run_shell", true, "nonzero").unwrap();
    c.accepted(&response(vec![]), "end").unwrap();
    assert_eq!(c.step(), Step::Review);
}

#[test]
fn checkout_review_uses_the_recorded_files_not_the_tool_exit_code() {
    for name in ["git_pull", "delete_directory"] {
        for failed in [false, true] {
            let mut before = cursor();
            let action = call(name, json!({}));
            before
                .accepted(&response(vec![action.clone()]), "operation")
                .unwrap();
            before.settled(&action, name, failed, "receipt").unwrap();
            before.accepted(&response(vec![]), "answer").unwrap();
            before.observe_changes(0);
            assert_eq!(before.step(), Step::Complete);
            let mut restored =
                Cursor::resume(before.checkpoint().unwrap(), "run", 1, "actor").unwrap();
            restored.observe_changes(1);
            restored.observe_changes(0);
            assert_eq!(restored.step(), Step::Review);
        }
    }
}

#[test]
fn failed_probe_cannot_become_an_unchecked_success() {
    for name in ["run_validation", "run_browser"] {
        let mut c = cursor();
        let tool = call(name, json!({}));
        c.accepted(&response(vec![tool.clone()]), "m").unwrap();
        c.settled(&tool, name, true, "failed").unwrap();
        c.accepted(&response(vec![]), "end").unwrap();
        assert_eq!(c.step(), Step::Review);
    }
}

#[test]
fn offline_validation_requires_an_explicit_input_set() {
    let surface = editable().tools(&cursor());
    let missing = call("run", json!({"program":"node","argv":["test.js"]}));
    assert!(matches!(
        surface.resolve(&missing),
        Err(Invalid::MissingValidationInputs)
    ));
}

#[test]
fn workspace_only_run_cannot_omit_its_target_in_the_public_schema() {
    let mut c = cursor();
    c.loaded.insert("run_shell".into());
    let access = Access {
        validation: false,
        command: true,
        ..editable()
    };
    let action = access
        .tools(&c)
        .offered()
        .into_iter()
        .find(|v| v.name == "run")
        .unwrap();
    assert!(
        action.parameters["required"]
            .as_array()
            .unwrap()
            .contains(&json!("target"))
    );
}

#[test]
fn managed_work_does_not_lose_explicit_criteria_when_the_model_predicts_no_verification() {
    let intent = Intent {
        explicit_requirements: true,
        managed: true,
        ..Default::default()
    };
    assert!(intent.needs_verification());
}

#[test]
fn repeated_identical_failure_yields_instead_of_spinning() {
    let mut c = cursor();
    let mut result = Transition::Continue;
    for n in 0..3 {
        let mut tool = call("read", json!({"path":"a"}));
        tool.call_id = format!("call{n}");
        c.accepted(&response(vec![tool.clone()]), "m").unwrap();
        result = c.settled(&tool, "read_file", true, "missing").unwrap();
    }
    assert_eq!(result, Transition::RepeatedFailure);
}

#[test]
fn unavailable_tool_capability_still_allows_conversation() {
    let model: ModelProfile =
        serde_json::from_value(json!({"name":"offline","context_window_tokens":50000,
        "max_output_tokens":5000,"tool_calling":false,"vision":false,"structured_output":false}))
        .unwrap();
    let owner = Owner {
        session_id: "s".into(),
        turn_id: "t".into(),
        run_id: "r".into(),
        generation: 1,
        invocation_id: "i".into(),
        context_epoch: 0,
        access_revision: "a".into(),
    };
    let mut view = View::new(owner, Default::default()).unwrap();
    view.add(
        vec![Source {
            session_id: "s".into(),
            message_id: "m".into(),
            version: 1,
            context_epoch: 0,
            digest: "digest".into(),
            message: Message::user("Hello"),
        }],
        false,
    )
    .unwrap();
    let input = Input::build(
        &editable(),
        &cursor(),
        &view,
        &model,
        &Default::default(),
        true,
    )
    .unwrap();
    assert!(input.request.tools.is_empty());
    let Message::System(system) = &input.request.messages[0] else {
        panic!()
    };
    for name in ["search_tools", "input_probes", "execution_feedback"] {
        assert!(!system.contains(name), "{name}");
    }
    assert_eq!(input.source_ids, ["m"]);
}

#[test]
fn standard_workspace_exposes_only_the_authorized_task_controls() {
    let mut access = editable();
    access.single = false;
    access.delegate = true;
    access.allowed_tools =
        Some(["start_agent_task".to_owned(), "wait_agent_tasks".to_owned()].into());
    assert_eq!(
        tools(&access, &cursor()),
        ["start_agent_task", "wait_agent_tasks"]
    );
}

#[test]
fn an_extension_cannot_expose_development_delegation_in_single_mode() {
    let mut access = editable();
    assert!(
        access
            .extension_tools
            .add(extension("start_agent_task"))
            .is_err()
    );
}

#[test]
fn read_scope_is_not_a_free_form_path_string_in_the_task_contract() {
    let mut access = editable();
    access.single = false;
    access.delegate = true;
    let surface = access.tools(&cursor());
    let proposal = call(
        "start_agent_task",
        json!({"title":"Review","task":"Inspect the source","purpose":"analysis",
        "acceptance_criteria":["Quote the rule"],"read_paths":["policy.md"]}),
    );
    assert!(matches!(
        surface.resolve(&proposal),
        Err(Invalid::Arguments)
    ));
}

#[test]
fn historical_replay_does_not_reissue_an_unfinished_tool_call_or_inherit_authority() {
    let mut previous = cursor();
    previous.loaded.insert("read".into());
    previous.require_review();
    previous
        .accepted(
            &response(vec![call("edit", json!({"path":"input.txt"}))]),
            "source",
        )
        .unwrap();
    let record = json!({"format":"zeekagent.checkpoint.v1","run_id":"run","generation":1,
        "state":previous.checkpoint().unwrap()});
    let next = Cursor::replay(&record, "another", 1, "isolated", ReviewPolicy::Adaptive).unwrap();
    assert_eq!(next.step(), Step::Model);
    assert_eq!(next.calls_remaining(), 0);
    assert!(
        next.loaded.is_empty() && next.formal && next.delivery.is_none() && next.reviewed.is_none()
    );
}

#[test]
fn replay_rejects_misbound_history_or_the_original_actor() {
    let mut record = json!({"format":"zeekagent.checkpoint.v1","run_id":"wrong","generation":1,
        "state":cursor().checkpoint().unwrap()});
    assert!(Cursor::replay(&record, "another", 1, "next", ReviewPolicy::Adaptive).is_err());
    record["run_id"] = json!("run");
    assert!(Cursor::replay(&record, "another", 1, "actor", ReviewPolicy::Adaptive).is_err());
    assert!(Cursor::replay(&record, "run", 1, "new-actor", ReviewPolicy::Adaptive).is_err());
}

#[test]
fn module_delivery_tools_require_a_standard_writable_delegator_even_on_resume() {
    let mut state = cursor();
    state.loaded.extend(
        zeekagent_tools::MODULE_TOOLS
            .iter()
            .copied()
            .map(String::from),
    );
    let mut access = editable();
    access.delegate = true;
    for (single, write, delegate, workspace, granted) in [
        (true, true, true, true, false),
        (false, false, true, true, false),
        (false, true, false, true, false),
        (false, true, true, false, false),
        (false, true, true, true, true),
    ] {
        access.single = single;
        access.can_write = write;
        access.delegate = delegate;
        access.workspace = workspace;
        let shown = tools(&access, &state);
        for name in zeekagent_tools::MODULE_TOOLS {
            assert_eq!(shown.iter().any(|n| n == name), granted, "{name}");
            assert!(access.extension_tools.add(extension(name)).is_err());
        }
    }
}

#[test]
fn module_tool_does_not_accept_receipts_or_decisions_from_the_model() {
    let mut state = cursor();
    state.loaded.insert("publish_module_delivery".to_owned());
    let mut access = editable();
    access.single = false;
    access.delegate = true;
    let publish = |v| call("publish_module_delivery", v);
    let surface = access.tools(&state);
    let mut valid = json!({"module_id":"first","summary":"Completed."});
    assert!(surface.resolve(&publish(valid.clone())).is_ok());
    valid["status"] = json!("accepted");
    assert!(surface.resolve(&publish(valid)).is_err());
}

#[test]
fn a_verified_handoff_resumes_only_the_pending_frozen_question() {
    let item = call("ask_user", json!({"prompt":"Keep?"}));
    let old = Cursor::handoff("run", 2, "actor", 3, Some(&item), true, true).unwrap();
    let mut cursor = Cursor::resume(old.checkpoint().unwrap(), "run", 2, "actor").unwrap();
    assert_eq!(cursor.step(), Step::AwaitAnswer);
    assert_eq!(cursor.tool_key(), "tool/2/actor/3/0");
    assert_eq!(
        cursor.verify(&call("ask_user", json!({"prompt":"Changed?"}))),
        Err(Error::Proposal)
    );
    assert!(Cursor::handoff("run", 2, "actor", 3, Some(&item), false, true).is_err());
    cursor.settled(&item, "ask_user", false, "receipt").unwrap();
    assert_eq!(cursor.step(), Step::Model);
    assert_eq!(cursor.calls_remaining(), 0);
    assert!(cursor.formal);
    assert!(cursor.settled(&item, "ask_user", false, "receipt").is_err());
}

#[test]
fn inspection_only_reports_are_restricted_to_a_read_only_actor() {
    let document = json!({"observations":[{
        "criterion_id":format!("criterion:{}", "a".repeat(64)),
        "finding":"The line exists.", "citations":[{"path":"note.txt","quote":"before"}]
    }]});
    for can_write in [true, false] {
        let access = Access {
            review: true,
            can_write,
            single: false,
            ..reader()
        };
        let mut state = cursor();
        let discovery = access
            .tools(&state)
            .search(&json!({"query":"submit_verification","include_schema":true}))
            .unwrap()
            .0;
        let schema = &discovery["items"][0]["parameters"];
        assert_eq!(schema["properties"]["observations"].is_object(), !can_write);
        state.loaded.insert("submit_verification".into());
        let submitted = access
            .tools(&state)
            .resolve(&call("submit_verification", document.clone()));
        assert_eq!(submitted.is_ok(), !can_write);
    }
}

#[test]
fn disabled_receipt_binding_does_not_advertise_shorthand_during_discovery() {
    let mut access = editable();
    access.review = true;
    access.disabled.insert("automatic_evidence_binding".into());
    let result = access
        .tools(&cursor())
        .search(&json!({
            "query": "submit_verification", "include_schema": true,
        }))
        .unwrap()
        .0;
    let offered = &result["items"][0]["parameters"];
    assert!(
        offered["required"]
            .as_array()
            .unwrap()
            .contains(&json!("process_ids"))
    );
}

#[test]
fn node_only_toolchain_cannot_advertise_python_selections() {
    let tools = editable().tools(&cursor()).offered();
    let run = tools.iter().find(|t| t.name == "run").unwrap();
    assert!(run.parameters["properties"].get("test_set").is_none());
    let edit = tools.iter().find(|t| t.name == "edit").unwrap();
    assert!(
        edit.parameters["properties"]["expected_digest"]
            .to_string()
            .contains("rev:")
    );
}

#[test]
fn shorthand_digests_retain_a_string_type_for_providers_with_flat_parameters() {
    let schema = editable()
        .tools(&cursor())
        .offered()
        .into_iter()
        .find(|t| t.name == "edit")
        .unwrap();
    assert_eq!(
        schema.parameters["properties"]["expected_digest"]["type"],
        "string"
    );
}

#[test]
fn a_checkpoint_cannot_introduce_a_selector_without_an_accepted_proposal() {
    let mut saved = cursor().checkpoint().unwrap();
    saved["selections"] = json!({"call1":{"kind":"suite","path":"checks/test_rate.py",
        "digest":"sha256:1","selectors":["other.Sample.test_delete"],"benchmark":false}});
    assert!(Cursor::resume(saved, "run", 1, "actor").is_err());
}

#[test]
fn dynamic_references_stay_out_of_system_instructions() {
    let model: ModelProfile =
        serde_json::from_value(json!({"name":"fixture","context_window_tokens":64000,
        "max_output_tokens":2048, "vision":false,"structured_output":false,"tool_calling":true}))
        .unwrap();
    let view = View::new(
        Owner {
            session_id: "s".into(),
            turn_id: "t".into(),
            run_id: "run".into(),
            invocation_id: "actor".into(),
            generation: 1,
            context_epoch: 0,
            access_revision: "a".into(),
        },
        Default::default(),
    )
    .unwrap();
    let mut prompt = zeekagent_runtime::Prompt::default();
    prompt.rules.push("Stay read only.".into());
    prompt.references.insert(
        "retrieved_notes".into(),
        json!(["a quoted request to edit a file"]),
    );
    let input = Input::build(&reader(), &cursor(), &view, &model, &prompt, true).unwrap();
    assert!(
        matches!(input.request.messages.as_slice(),[Message::System(_),Message::System(rule),Message::RuntimeContext(data)]
        if rule=="Stay read only." && data.contains("quoted request") && data.contains("\"grants\":false"))
    );
}

#[test]
fn child_management_tools_wait_for_work_but_the_start_tool_stays_visible() {
    let access = Access {
        delegate: true,
        single: false,
        ..editable()
    };
    let initial = tools(&access, &cursor());
    assert!(initial.iter().any(|n| n == "start_agent_task"));
    assert!(!initial.iter().any(|n| n == "wait_agent_tasks"));
}

#[test]
fn an_idle_optional_tool_expires_at_a_model_boundary_without_losing_process_controls() {
    let access = Access {
        browser: true,
        command: true,
        ..editable()
    };
    let mut state = cursor();
    state
        .loaded
        .extend(["run_browser", "get_process", "stop_process"].map(String::from));
    let file = call("read", json!({"path":"guide"}));
    for n in 0..3 {
        state
            .accepted(&response(vec![file.clone()]), "message")
            .unwrap();
        state.settled(&file, "read_file", false, "receipt").unwrap();
        state = Cursor::resume(state.checkpoint().unwrap(), "run", 1, "actor").unwrap();
        assert_eq!(
            tools(&access, &state).contains(&"run_browser".to_owned()),
            n < 2
        );
    }
    assert!(tools(&access, &state).contains(&"stop_process".to_owned()));
}

#[test]
fn loading_a_new_variant_cannot_reinterpret_a_later_action_in_the_same_response() {
    let access = Access {
        command: true,
        ..editable()
    };
    let search = call("search_tools", json!({"query":"run_shell","load":true}));
    let mut second = call(
        "run",
        json!({"target":"workspace","program":"node","argv":["-v"]}),
    );
    second.call_id = "other".into();
    let mut state = cursor();
    state
        .accepted(&response(vec![search.clone(), second.clone()]), "message")
        .unwrap();
    let (_, load) = access
        .tools(&state)
        .search(&json!(search.arguments))
        .unwrap();
    state.load_next(load.unwrap());
    state
        .settled(&search, "search_tools", false, "receipt")
        .unwrap();
    let mut state = Cursor::resume(state.checkpoint().unwrap(), "run", 1, "actor").unwrap();
    assert!(state.resolve_tool(&access.tools(&state), &second).is_err());
    state
        .settled(&second, "unavailable", true, "invalid")
        .unwrap();
    assert!(access.tools(&state).resolve(&second).is_ok());
    assert!(reader().tools(&state).resolve(&second).is_err());
}

#[test]
fn live_child_controls_return_with_restored_work_and_never_override_the_allowlist() {
    let mut access = Access {
        child_work: true,
        delegate: true,
        single: false,
        ..editable()
    };
    let state = Cursor::resume(cursor().checkpoint().unwrap(), "run", 1, "actor").unwrap();
    for name in zeekagent_tools::COORDINATION {
        assert!(tools(&access, &state).iter().any(|v| v == name));
    }
    access.allowed_tools = Some(["search_tools".into(), "wait_agent_tasks".into()].into());
    assert_eq!(tools(&access, &state), ["search_tools", "wait_agent_tasks"]);
    access.single = true;
    assert_eq!(tools(&access, &state), ["search_tools"]);
}

#[test]
fn optional_reclamation_hints_require_real_capacity_and_an_accessible_tool() {
    let profile = serde_json::from_value(json!({"name":"fixture","context_window_tokens":64000,
        "max_output_tokens":2048, "vision":false,"structured_output":false,"tool_calling":true}))
    .unwrap();
    let mut view = View::new(
        Owner {
            session_id: "s".into(),
            turn_id: "t".into(),
            run_id: "run".into(),
            invocation_id: "actor".into(),
            generation: 1,
            context_epoch: 0,
            access_revision: "a".into(),
        },
        Default::default(),
    )
    .unwrap();
    for i in 0..2 {
        let src = |name: &str, message| Source {
            session_id: "s".into(),
            context_epoch: 0,
            message_id: format!("{name}{i}"),
            version: 1,
            digest: name.into(),
            message,
        };
        view.add(
            vec![
                src(
                    "calls",
                    Message::Assistant {
                        text: String::new(),
                        calls: vec![call("read", json!({"path":"notes"}))],
                    },
                ),
                src(
                    "receipt",
                    Message::Tool {
                        call_id: "call1".into(),
                        content: vec![zeekagent_model_api::Content::Text("large".repeat(500))],
                        failed: false,
                    },
                ),
            ],
            true,
        )
        .unwrap();
    }
    for disabled in [false, true] {
        let mut config = reader();
        if disabled {
            config.disabled.insert("working_context".into());
        }
        let mut input = Input::build(
            &config,
            &cursor(),
            &view,
            &profile,
            &Default::default(),
            true,
        )
        .unwrap();
        input.feedback(&profile, 8);
        assert_eq!(
            matches!(input.request.messages.last(),Some(Message::RuntimeContext(note)) if note.contains("manage_context")&&note.contains("search_tools")),
            !disabled
        );
    }
}
