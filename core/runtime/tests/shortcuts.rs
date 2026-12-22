use serde_json::{Value, json};
use zeekagent_context::{Owner, Source, View};
use zeekagent_model_api::{Completion, Content, Message, ModelProfile, ModelResponse, ToolCall};
use zeekagent_runtime::{Access, AdviceCache, Cursor, Input};
use zeekagent_verification::bytes_digest;

const TEST: &str = "checks/test_sample.py";
const CODE: &str = "class Rate(unittest.TestCase):\n    def test_read(self): pass\n    def test_benchmark(self): pass\n";

fn caller() -> Access {
    Access {
        single: true,
        workspace: true,
        can_write: true,
        validation: true,
        python: true,
        ..Default::default()
    }
}

fn call(name: &str, args: Value) -> ToolCall {
    ToolCall {
        call_id: "probe".into(),
        name: name.into(),
        arguments: args.as_object().unwrap().clone(),
    }
}

fn receipt(path: &str, code: &str) -> (ToolCall, Value) {
    let write = call("write", json!({"path":path,"content":code}));
    let result = json!({"status":"created","operation_id":"op","digest":bytes_digest(code.as_bytes()),"path":path});
    (write, result)
}

fn project(cursor: &Cursor, entries: Vec<(ToolCall, Value)>, cache: &mut AdviceCache) -> Input {
    let profile: ModelProfile = serde_json::from_value(json!({
        "name":"offline","context_window_tokens":1_000_000,
        "max_output_tokens":128_000,"tool_calling":true,"vision":false,"structured_output":false
    }))
    .unwrap();
    let mut view = View::new(
        Owner {
            session_id: "s".into(),
            turn_id: "t".into(),
            run_id: "run".into(),
            generation: 1,
            invocation_id: "actor".into(),
            context_epoch: 1,
            access_revision: "r".into(),
        },
        Default::default(),
    )
    .unwrap();
    for (i, (mut c, output)) in entries.into_iter().enumerate() {
        c.call_id = format!("file-{i}");
        let source = |kind: &str, message| Source {
            session_id: "s".into(),
            context_epoch: 1,
            message_id: format!("{kind}-{i}"),
            version: 1,
            digest: format!("digest-{i}"),
            message,
        };
        let tool = Message::Tool {
            call_id: c.call_id.clone(),
            content: vec![Content::Text(output.to_string())],
            failed: false,
        };
        view.add(
            vec![
                source(
                    "assistant",
                    Message::Assistant {
                        text: "".into(),
                        calls: vec![c],
                    },
                ),
                source("receipt", tool),
            ],
            true,
        )
        .unwrap();
    }
    let mut input = Input::build(&caller(), cursor, &view, &profile, &[], false).unwrap();
    input.advise(&profile, cache);
    input
}

fn result(input: &Input, index: usize) -> Value {
    let msg = input
        .request
        .messages
        .iter()
        .filter_map(|m| match m {
            Message::Tool { content, .. } => {
                if let [Content::Text(t)] = content.as_slice() {
                    Some(t)
                } else {
                    None
                }
            }
            _ => None,
        })
        .nth(index)
        .unwrap();
    serde_json::from_str(msg).unwrap()
}

fn selected(input: &Input, mut cursor: Cursor, proposal: &ToolCall) -> Cursor {
    let response = ModelResponse {
        response_id: None,
        text: String::new(),
        reasoning_summary: String::new(),
        usage: Default::default(),
        completion: Completion::Completed {
            tool_calls: vec![proposal.clone()],
        },
    };
    cursor.accepted(&response, "next").unwrap();
    cursor.bind_visible(input, response.tool_calls());
    cursor
}

fn fresh() -> Cursor {
    Cursor::start("run", 1, "actor", false).unwrap()
}

#[test]
fn an_accepted_selection_restores_without_the_source_map() {
    let input = project(
        &fresh(),
        vec![receipt(TEST, CODE)],
        &mut AdviceCache::default(),
    );
    let request = call(
        "run",
        json!({"test_set":result(&input,0)["test_sets"]["quick"]}),
    );
    let saved = selected(&input, fresh(), &request).checkpoint().unwrap();
    drop(input);
    let restored = Cursor::resume(saved, "run", 1, "actor").unwrap();
    let tool = restored
        .resolve_tool(&caller().tools(&restored), &request)
        .unwrap();
    assert_eq!(tool.name, "run_validation");
    assert_eq!(
        tool.arguments,
        json!({"program":"python","cwd":"checks","input_paths":["checks"],
        "argv":["-B","-m","unittest","-v","test_sample.Rate.test_read"]})
    );
    let mut revoked = caller();
    revoked.python = false;
    assert!(
        restored
            .resolve_tool(&revoked.tools(&restored), &request)
            .is_err()
    );
}

#[test]
fn a_substituted_method_invalidates_the_committed_selection() {
    let input = project(
        &fresh(),
        vec![receipt(TEST, CODE)],
        &mut AdviceCache::default(),
    );
    let request = call(
        "run",
        json!({"test_set":result(&input,0)["test_sets"]["quick"]}),
    );
    let mut saved = selected(&input, fresh(), &request).checkpoint().unwrap();
    let record = saved["selections"]
        .as_object_mut()
        .unwrap()
        .values_mut()
        .next()
        .unwrap();
    record["selectors"][0] = json!("test_sample.Rate.test_elsewhere");
    assert!(Cursor::resume(saved, "run", 1, "actor").is_err());
}

#[test]
fn a_short_revision_cannot_address_a_different_path() {
    let input = project(
        &fresh(),
        vec![receipt(TEST, CODE)],
        &mut AdviceCache::default(),
    );
    let token = result(&input, 0)["revision_ref"].clone();
    let request = call(
        "write",
        json!({"path":"other.py","expected_digest":token,"content":"replacement"}),
    );
    let current = selected(&input, fresh(), &request);
    assert!(
        current
            .resolve_tool(&caller().tools(&current), &request)
            .is_err()
    );
}

#[test]
fn no_selection_survives_a_missing_or_noncurrent_body() {
    let mut cache = AdviceCache::default();
    let old = receipt(TEST, CODE);
    let snapshot = project(&fresh(), vec![old.clone()], &mut cache);
    let request = call(
        "run",
        json!({"test_set":result(&snapshot,0)["test_sets"]["quick"]}),
    );
    for newer in [
        receipt(TEST, &CODE.replace("test_read", "test_write")),
        (
            call(
                "run",
                json!({"target":"workspace","program":"node","argv":["task.mjs"]}),
            ),
            json!({}),
        ),
        (
            call("read", json!({"path":TEST})),
            json!({"path":TEST,"start_line":1,"next_line":2,
            "digest":bytes_digest(CODE.as_bytes()),"text":"incomplete"}),
        ),
    ] {
        let view = project(&fresh(), vec![old.clone(), newer], &mut cache);
        let after = selected(&view, fresh(), &request);
        assert!(
            after
                .resolve_tool(&caller().tools(&after), &request)
                .is_err()
        );
    }
}

#[test]
fn a_selection_cannot_inject_other_commands_or_widen_execution() {
    let input = project(
        &fresh(),
        vec![receipt(TEST, CODE)],
        &mut AdviceCache::default(),
    );
    let key = result(&input, 0)["test_sets"]["quick"].clone();
    for mut args in [
        json!({"target":"workspace"}),
        json!({"argv":["-V"]}),
        json!({"write_paths":["."]}),
        json!({"program":"node"}),
        json!({"cwd":"."}),
    ] {
        args["test_set"] = key.clone();
        let request = call("run", args);
        let current = selected(&input, fresh(), &request);
        assert!(
            current
                .resolve_tool(&caller().tools(&current), &request)
                .is_err()
        );
    }
}

#[test]
fn an_edit_reconstructs_only_a_verified_replacement_and_does_not_repeat_advice() {
    let old = "def name(x): return x.isdigit()\n";
    let new = old.replace("name", "check");
    let mut cache = AdviceCache::default();
    let action = call(
        "edit",
        json!({"path":"main.py","expected_digest":bytes_digest(old.as_bytes()),
        "edits":[{"old_text":"name","new_text":"check"}]}),
    );
    let input = project(
        &fresh(),
        vec![
            receipt("main.py", old),
            (
                action,
                json!({"operation_id":"update",
        "path":"main.py","status":"updated","before_digest":bytes_digest(old.as_bytes()),"digest":bytes_digest(new.as_bytes())}),
            ),
        ],
        &mut cache,
    );
    assert_eq!(
        result(&input, 0)["input_probes"][0]["kind"],
        "digit_identity"
    );
    assert!(result(&input, 1).get("input_probes").is_none());
    assert_ne!(
        result(&input, 1)["revision_ref"],
        result(&input, 0)["revision_ref"]
    );
}

#[test]
fn a_verbose_unittest_command_can_freeze_its_explicit_relative_directory() {
    let surface = caller().tools(&fresh());
    for argv in [
        json!(["-m", "unittest", "discover", "-v"]),
        json!([
            "-B",
            "-m",
            "unittest",
            "--verbose",
            "test_rates.Sample.test_start"
        ]),
        json!(["-m", "unittest", "-v"]),
    ] {
        let c = call(
            "run",
            json!({"program":"python","cwd":"project/components","argv":argv}),
        );
        let request = surface.resolve(&c).unwrap();
        assert_eq!(
            request.arguments["input_paths"],
            json!(["project/components"])
        );
    }
}

#[test]
fn invalid_cwd_and_arbitrary_commands_cannot_inherit_a_validation_scope() {
    let surface = caller().tools(&fresh());
    for alter in [
        json!({"input_paths":[]}),
        json!({"cwd":"."}),
        json!({"cwd":"../outside"}),
        json!({"cwd":"C:/other"}),
        json!({"cwd":"work/.git"}),
        json!({"cwd":"wild*"}),
        json!({"target":"workspace"}),
        json!({"shell":"powershell"}),
        json!({"argv":["-c","print(1)"]}),
        json!({"argv":["-m","unittest","discover","-s","../outside","-v"]}),
        json!({"argv":["-m","unittest","-v","../file.py"]}),
        json!({"write_paths":[]}),
    ] {
        let mut args = json!({"program":"python","cwd":"project","argv":["-m","unittest","-v"]});
        args.as_object_mut()
            .unwrap()
            .extend(alter.as_object().unwrap().clone());
        assert!(
            surface.resolve(&call("run", args.clone())).is_err(),
            "{args}"
        );
    }
}
