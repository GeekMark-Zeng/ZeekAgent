use serde_json::{Value, json};
use zeekagent_context::{Owner, Source, View};
use zeekagent_model_api::{Completion, Message, ModelProfile, ModelResponse, ToolCall};
use zeekagent_runtime::{Access, Cursor, Error, Input, Intent, Step, Transition};
use zeekagent_tools::Invalid;

fn cursor() -> Cursor {
    Cursor::start("run", 1, "actor", false).unwrap()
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

#[test]
fn single_developer_uses_only_the_four_development_aliases_and_discovery() {
    assert_eq!(
        tools(&editable(), &cursor()),
        ["edit", "read", "run", "search_tools", "write"]
    );
}

#[test]
fn no_ordinary_delegation_is_discoverable_in_single_mode() {
    let mut access = editable();
    access.delegate = true;
    access.extension_tools.insert("delegate".into());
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
    access.extension_tools.insert("write_file".to_string());
    assert!(!tools(&access, &cursor()).contains(&"write".to_string()));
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
    let input = Input::build(&editable(), &cursor(), &view, &model, &[], true).unwrap();
    assert!(input.request.tools.is_empty());
    assert_eq!(input.source_ids, ["m"]);
}
