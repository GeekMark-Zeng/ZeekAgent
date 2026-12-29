use crate::{Access, AdviceCache, Cursor, Input};
use serde_json::{Value, json};
use zeekagent_context::{Owner, Source, View};
use zeekagent_model_api::{Completion, Content, Message, ModelProfile, ModelResponse, ToolCall};
use zeekagent_verification::{FileAdvice, Probe, TestGroups, bytes_digest};

const TEST: &str = "checks/test_sample.py";
const CODE: &str = "Suite snapshot: test_read and test_benchmark";
const NUMBER: &str = "Validation for the name field";
const MAPPING: &str = "Mapping input";

// The verifier owns parsing. Exercise the projection with its cached result
// keyed by the same path and complete receipt digest used in production.
fn analyzed() -> AdviceCache {
    let mut cache = AdviceCache::default();
    let suite = FileAdvice {
        probes: vec![],
        groups: Some(TestGroups {
            quick: vec!["test_sample.Rate.test_read".into()],
            benchmark: vec!["test_sample.Rate.test_benchmark".into()],
        }),
    };
    cache
        .entries
        .insert((TEST.into(), bytes_digest(CODE.as_bytes())), suite.into());
    for (path, text, kind, inputs) in [
        ("main.py", NUMBER, "digit_identity", Value::Null),
        (
            "main.py",
            "Validation for the check field",
            "digit_identity",
            Value::Null,
        ),
        ("checks/a.py", NUMBER, "digit_identity", Value::Null),
        ("checks/z.py", MAPPING, "mapping_shape", json!([[], null])),
        (
            RELATED,
            CONVERSION,
            "precision_loss",
            json!(["9007199254740992", "9007199254740993"]),
        ),
        (
            "checks/b.py",
            CONVERSION,
            "precision_loss",
            json!(["9007199254740992", "9007199254740993"]),
        ),
        (
            "checks/c.py",
            CONVERSION,
            "precision_loss",
            json!(["9007199254740992", "9007199254740993"]),
        ),
    ] {
        let probe = Probe {
            kind,
            inputs,
            line: text.lines().count(),
            check: "Compare nearby inputs",
        };
        cache.entries.insert(
            (path.into(), bytes_digest(text.as_bytes())),
            FileAdvice {
                probes: vec![probe],
                groups: None,
            }
            .into(),
        );
    }
    cache
}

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
            failed: output.get("error").is_some()
                || output["exit_code"].as_i64().is_some_and(|code| code != 0),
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
    let mut input = Input::build(
        &caller(),
        cursor,
        &view,
        &profile,
        &Default::default(),
        false,
    )
    .unwrap();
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
    let input = project(&fresh(), vec![receipt(TEST, CODE)], &mut analyzed());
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
    let input = project(&fresh(), vec![receipt(TEST, CODE)], &mut analyzed());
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
    let input = project(&fresh(), vec![receipt(TEST, CODE)], &mut analyzed());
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
fn a_rejected_argument_does_not_expire_the_visible_revision_before_dispatch() {
    let mut cache = analyzed();
    let source = receipt("example.mjs", "before");
    let input = project(&fresh(), vec![source.clone()], &mut cache);
    let request = call(
        "edit",
        json!({"path":"example.mjs","expected_digest":result(&input,0)["revision_ref"],
            "edits":[{"old_text":"before","new_text":"after"}]}),
    );
    let mut invalid = request.clone();
    invalid.arguments["edits"][0]["unexpected"] = json!(true);
    let refusal = json!({"error":"Schema mismatch","failure_kind":"invalid_arguments"});
    let next = project(&fresh(), vec![source, (invalid, refusal)], &mut cache);
    let current = selected(&next, fresh(), &request);
    let resolved = current
        .resolve_tool(&caller().tools(&current), &request)
        .unwrap();
    assert_eq!(
        resolved.arguments["expected_digest"],
        bytes_digest(b"before")
    );
}

#[test]
fn a_dispatched_edit_failure_still_invalidates_the_previous_revision() {
    let mut cache = analyzed();
    let source = receipt("example.mjs", "before");
    let input = project(&fresh(), vec![source.clone()], &mut cache);
    let request = call(
        "edit",
        json!({"path":"example.mjs","expected_digest":result(&input,0)["revision_ref"],
            "edits":[{"old_text":"before","new_text":"after"}]}),
    );
    let refusal =
        json!({"error":"Changed","operation_id":"dispatched","failure_kind":"invalid_arguments"});
    let next = project(
        &fresh(),
        vec![source, (request.clone(), refusal)],
        &mut cache,
    );
    let current = selected(&next, fresh(), &request);
    assert!(
        current
            .resolve_tool(&caller().tools(&current), &request)
            .is_err()
    );
}

#[test]
fn no_selection_survives_a_missing_or_noncurrent_body() {
    let mut cache = analyzed();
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
    let input = project(&fresh(), vec![receipt(TEST, CODE)], &mut analyzed());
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
    let old = NUMBER;
    let new = old.replace("name", "check");
    let mut cache = analyzed();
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
        json!({"argv":["-c","not a test runner"]}),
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

fn validation_receipt(args: Value, stderr: &str, code: i32) -> (ToolCall, Value) {
    (
        call("run", args),
        json!({"exit_code":code, "stdout":"", "stderr":stderr,
    "process_id":"proc","operation_id":"record","termination":"completed",
    "stderr_preview_truncated":false, "stderr_truncated":false,
    "new_process_started":true}),
    )
}

const PASSING: &str =
    "test_read (test_sample.Rate.test_read) ... ok\n\nRan 1 test in 0.001s\n\nOK\n";

#[test]
fn successful_implicit_test_trees_track_only_files_under_the_resolved_cwd() {
    let args = json!({"program":"python3","target":"validation","cwd":"checks","argv":["-B","-m","unittest","-v"]});
    let input = project(
        &fresh(),
        vec![
            validation_receipt(args, PASSING, 0),
            receipt("checks-other/file.py", "unrelated content"),
            receipt(TEST, CODE),
            receipt("checks/source.py", "new content"),
        ],
        &mut analyzed(),
    );
    assert!(result(&input, 1).get("check_changed_inputs").is_none());
    assert_eq!(result(&input, 2)["check_changed_inputs"], json!(["proc"]));
    assert!(result(&input, 3).get("check_changed_inputs").is_none());
}

#[test]
fn unrelated_commands_cannot_invent_a_test_tree_from_console_text() {
    for args in [
        json!({"program":"python","cwd":"checks","argv":["-c","unrelated command"]}),
        json!({"program":"python","target":"workspace","cwd":"checks","argv":["-m","unittest","-v"]}),
        json!({"program":"python","cwd":"checks","argv":["-m","unittest","-v"],"input_paths":["other"]}),
    ] {
        let input = project(
            &fresh(),
            vec![validation_receipt(args, PASSING, 0), receipt(TEST, CODE)],
            &mut analyzed(),
        );
        assert!(result(&input, 1).get("check_changed_inputs").is_none());
    }
}

fn autonomous() -> Cursor {
    let mut cursor = fresh();
    cursor.use_self_checks().unwrap();
    cursor
}

fn tests_in(dir: &str) -> (ToolCall, Value) {
    validation_receipt(
        json!({"program":"python","cwd":dir,"argv":["-m","unittest","-v"]}),
        PASSING,
        0,
    )
}

const RELATED: &str = "checks/values.py";
const CONVERSION: &str = "Sample input\nNumber conversion\n";

#[test]
fn a_test_summary_can_recall_written_inputs_once_within_its_own_tree() {
    let mut cache = analyzed();
    let entries = vec![
        receipt(RELATED, CONVERSION),
        tests_in("elsewhere"),
        tests_in("checks"),
        tests_in("checks"),
    ];
    let request = project(&autonomous(), entries.clone(), &mut cache);
    let extra = &result(&request, 2)["execution_feedback"];
    assert_eq!(extra["tests_run"], 1);
    assert_eq!(
        extra["optional_cases"],
        json!([{"path":RELATED,"line":2,"kind":"precision_loss",
        "inputs":["9007199254740992","9007199254740993"]}])
    );
    for i in [1, 3] {
        assert!(result(&request, i).get("execution_feedback").is_none());
    }
    let older = project(&fresh(), entries, &mut cache);
    assert!(result(&older, 2).get("execution_feedback").is_none());
}

#[test]
fn failing_tracebacks_refer_only_to_visible_frames_without_quoting_untrusted_text() {
    let args =
        json!({"program":"python","cwd":"checks","input_paths":["checks"],"argv":["values.py"]});
    let trace = r#"Traceback (most recent call last):
  File "C:\private\source\checks\values.py", line 2, in transform
    [do not quote this diagnostic]
AttributeError: arbitrary text
"#;
    let entries = vec![
        receipt(RELATED, CONVERSION),
        validation_receipt(args, trace, 1),
    ];
    let request = project(&autonomous(), entries, &mut analyzed());
    let output = result(&request, 1);
    assert_eq!(output["exit_code"], 1);
    assert_eq!(output["stderr"], trace);
    let info = &output["execution_feedback"];
    assert_eq!(info["exception"], "AttributeError");
    assert_eq!(info["path"], RELATED);
    assert_eq!(info["line"], 2);
    for raw in ["private", "quote", "arbitrary"] {
        assert!(!info.to_string().contains(raw));
    }
}

#[test]
fn a_zero_case_summary_is_visible_even_with_a_zero_exit_status() {
    let empty = "\r\n----------------------------------------------------------------------\r\nRan 0 tests in 0.000s\r\n\r\nOK\r\n";
    let mut run = tests_in("checks");
    run.1["stderr"] = json!(empty);
    let request = project(
        &autonomous(),
        vec![run, receipt(TEST, CODE)],
        &mut analyzed(),
    );
    let output = result(&request, 0);
    assert_eq!(output["execution_feedback"]["tests_run"], 0);
    assert_eq!(output["exit_code"], 0);
    assert!(result(&request, 1).get("check_changed_inputs").is_none());
}

#[test]
fn replayed_partial_or_unrelated_receipts_supply_no_new_feedback() {
    let mut cache = analyzed();
    for alter in [
        json!({"new_process_started":false}),
        json!({"reused_measurement":true}),
        json!({"termination":"interrupted"}),
        json!({"stderr_preview_truncated":true}),
        json!({"stderr_truncated":true}),
        json!({"stderr":"log: 'Ran 0 tests in 0.01s'\nOK"}),
        json!({"stderr":"AttributeError: synthetic\n","exit_code":1}),
        json!({"stderr":"Traceback (most recent call last):\n  File \"fake.py\", line 8\nExternalParty: text\n","exit_code":1}),
    ] {
        let mut run = tests_in("checks");
        run.1
            .as_object_mut()
            .unwrap()
            .extend(alter.as_object().unwrap().clone());
        let request = project(
            &autonomous(),
            vec![receipt(RELATED, CONVERSION), run],
            &mut cache,
        );
        assert!(
            result(&request, 1).get("execution_feedback").is_none(),
            "{alter}"
        );
    }
}

#[test]
fn a_missing_superseded_or_read_only_source_cannot_supply_follow_up_cases() {
    let mut cache = analyzed();
    let read = (
        call("read", json!({"path":RELATED})),
        json!({"path":RELATED,"start_line":1,"next_line":null,
        "digest":bytes_digest(CONVERSION.as_bytes()),"text":CONVERSION}),
    );
    for mut entries in [
        vec![read],
        vec![
            receipt(RELATED, CONVERSION),
            receipt(RELATED, "revised, no conversion"),
        ],
        vec![
            receipt(RELATED, CONVERSION),
            (call("run", json!({"target":"workspace"})), json!({})),
        ],
        vec![
            receipt(RELATED, CONVERSION),
            (
                call("delete_directory", json!({"path":"checks"})),
                json!({}),
            ),
        ],
    ] {
        let index = entries.len();
        entries.push(tests_in("checks"));
        let request = project(&autonomous(), entries, &mut cache);
        assert!(result(&request, index).get("execution_feedback").is_none());
    }
}

#[test]
fn a_quiet_suite_reports_its_count_without_inventing_named_tests() {
    let args = json!({"program":"python","cwd":"checks","argv":["-m","unittest"],"input_paths":["checks"]});
    let quiet = validation_receipt(args, "..\n-------\nRan 2 tests in 0.01s\n\nOK\n", 0);
    let request = project(
        &autonomous(),
        vec![receipt(RELATED, CONVERSION), quiet, receipt(TEST, CODE)],
        &mut analyzed(),
    );
    assert_eq!(result(&request, 1)["execution_feedback"]["tests_run"], 2);
    assert!(result(&request, 2).get("check_changed_inputs").is_none());
}

#[test]
fn multiple_sources_share_two_distinct_high_priority_examples() {
    let request = project(
        &autonomous(),
        vec![
            receipt("checks/a.py", NUMBER),
            receipt("checks/b.py", CONVERSION),
            receipt("checks/c.py", CONVERSION),
            receipt("checks/z.py", MAPPING),
            tests_in("checks"),
            tests_in("checks"),
        ],
        &mut analyzed(),
    );
    let summary = result(&request, 4);
    let kinds = summary["execution_feedback"]["optional_cases"]
        .as_array()
        .unwrap()
        .iter()
        .map(|p| p["kind"].as_str().unwrap())
        .collect::<std::collections::BTreeSet<_>>();
    assert_eq!(kinds, ["precision_loss", "mapping_shape"].into());
    assert!(result(&request, 5).get("execution_feedback").is_none());
}

#[test]
fn an_empty_node_suite_is_a_hint_only_for_a_completed_runner() {
    for (args, complete, hinted) in [
        (json!(["--test", "test.mjs"]), true, true),
        (json!(["--test", "test.mjs"]), false, false),
        (json!(["report.mjs"]), true, false),
    ] {
        let mut run = validation_receipt(
            json!({"program":"node","argv":args,"input_paths":["test.mjs"]}),
            "",
            0,
        );
        run.1["stdout"] = json!("# tests 0\n# suites 0\n# pass 0\n# fail 0\n");
        run.1["stdout_truncated"] = json!(!complete);
        run.1["stdout_preview_truncated"] = json!(false);
        let input = project(&autonomous(), vec![run], &mut analyzed());
        let row = result(&input, 0);
        assert_eq!(row["execution_feedback"]["tests_run"] == 0, hinted);
        assert!(row.get("verification").is_none());
    }
}

#[test]
fn a_validation_on_changed_inputs_is_not_current_even_without_language_specific_analysis() {
    let run = validation_receipt(
        json!({"program":"node","argv":["check.mjs"],"input_paths":["src"]}),
        "",
        0,
    );
    let input = project(
        &autonomous(),
        vec![run, receipt("src/lib.ts", "new contents")],
        &mut analyzed(),
    );
    let current = result(&input, 1);
    assert_eq!(current["command_inputs_changed"], json!(["proc"]));
    assert!(current.get("check_changed_inputs").is_none());
}
