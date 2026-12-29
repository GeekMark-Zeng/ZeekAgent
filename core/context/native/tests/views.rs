use serde_json::{Value, json};
use zeekagent_context::{Error, Owner, Source, State, View, Window};
use zeekagent_model_api::{Message, ModelProfile, ToolCall};

fn owner() -> Owner {
    Owner {
        session_id: "s".into(),
        turn_id: "t".into(),
        run_id: "r".into(),
        generation: 1,
        invocation_id: "i".into(),
        context_epoch: 7,
        access_revision: "rev".into(),
    }
}
fn source(id: &str, message: Message) -> Source {
    Source {
        session_id: "s".into(),
        context_epoch: 7,
        message_id: id.into(),
        version: 1,
        digest: id.into(),
        message,
    }
}
fn batch(failed: bool) -> Vec<Source> {
    let call = ToolCall {
        call_id: "a".into(),
        name: "read".into(),
        arguments: Default::default(),
    };
    vec![
        source(
            "call",
            Message::Assistant {
                text: String::new(),
                calls: vec![call],
            },
        ),
        source(
            "tool",
            Message::Tool {
                call_id: "a".into(),
                content: vec!["observation".into()],
                failed,
            },
        ),
    ]
}
fn note(id: &str, text: &str) -> Source {
    source(
        id,
        Message::Assistant {
            text: text.into(),
            calls: vec![],
        },
    )
}
fn view() -> View {
    let mut v = View::new(owner(), State::default()).unwrap();
    v.add(vec![source("user", Message::user("retain this"))], true)
        .unwrap();
    v.add(batch(false), true).unwrap();
    v
}
fn room(n: u64) -> Window {
    let profile: ModelProfile = serde_json::from_value(
        json!({"name":"m","context_window_tokens":100+n,"max_output_tokens":100,
        "vision":false,"structured_output":false,"tool_calling":true}),
    )
    .unwrap();
    Window::for_model(&profile, 0, true).unwrap()
}
fn action(v: &View, kind: &str, slot: usize) -> Value {
    json!({"action":kind,"revision":v.revision().unwrap(),"groups":[v.groups()[slot].key()]})
}
#[test]
fn remove_and_recall_original_tool_exchange_without_changing_history() {
    let mut v = view();
    let first = v.project(room(300)).unwrap();
    v.manage(action(&v, "release", 1), true).unwrap();
    assert_eq!(v.project(room(300)).unwrap().source_ids, ["user"]);
    let state = serde_json::to_string(v.state()).unwrap();
    assert!(!state.contains("observation"));
    v.manage(action(&v, "recall", 1), true).unwrap();
    assert_eq!(v.project(room(300)).unwrap().source_ids, first.source_ids);
}
#[test]
fn only_retained_tool_groups_can_select_scoped_instructions() {
    let mut v = view();
    assert_eq!(v.tool_exchanges().count(), 1);
    v.manage(action(&v, "release", 1), true).unwrap();
    assert_eq!(v.tool_exchanges().count(), 0);
    v.manage(action(&v, "recall", 1), true).unwrap();
    let mut command = action(&v, "summarize", 1);
    command["summary"] = json!("A historical note.");
    v.manage(command, true).unwrap();
    assert_eq!(v.tool_exchanges().count(), 0);
}

#[test]
fn inspect_never_returns_the_private_content() {
    let mut v = view();
    let info = v.manage(json!({"action":"inspect"}), true).unwrap();
    assert_eq!(info["groups"].as_array().unwrap().len(), 1);
    assert!(!info.to_string().contains("observation"));
}
#[test]
fn summary_is_untrusted_and_cannot_replace_evidence() {
    let mut v = view();
    let mut command = action(&v, "summarize", 1);
    command["summary"] = json!("details");
    v.manage(command, true).unwrap();
    let projected = v.project(room(500)).unwrap();
    assert_eq!(projected.source_ids, ["user"]);
    let Message::RuntimeContext(value) = &projected.messages[1] else {
        panic!()
    };
    assert_eq!(
        serde_json::from_str::<Value>(value).unwrap()["evidence"],
        false
    );
}
#[test]
fn checked_batch_rejects_user_input_without_partial_changes() {
    let mut v = view();
    let before = v.revision().unwrap();
    let mut command = action(&v, "release", 1);
    command["groups"]
        .as_array_mut()
        .unwrap()
        .push(json!(v.groups()[0].key()));
    assert_eq!(v.manage(command, true), Err(Error::Protected));
    assert_eq!(before, v.revision().unwrap());
}
#[test]
fn a_stale_revision_cannot_modify_pins() {
    let mut v = view();
    let stale = action(&v, "archive", 1);
    v.manage(action(&v, "pin", 1), true).unwrap();
    assert_eq!(v.manage(stale, true), Err(Error::Stale));
    assert_eq!(
        v.manage(action(&v, "release", 1), true),
        Err(Error::Protected)
    );
    v.manage(action(&v, "unpin", 1), true).unwrap();
    v.manage(action(&v, "archive", 1), true).unwrap();
}
#[test]
fn control_receipts_do_not_invalidate_their_own_inspection() {
    let mut v = view();
    let before = action(&v, "pin", 1);
    let mut batch = batch(false);
    batch[1].message_id = "ctl_result".into();
    batch[0].message_id = "ctl".into();
    if let Message::Assistant { calls, .. } = &mut batch[0].message {
        calls[0].name = "manage_context".into();
    }
    v.add(batch, true).unwrap();
    v.manage(before, true).unwrap();
}
#[test]
fn current_scope_and_epoch_are_rechecked() {
    let mut v = view();
    let mut cross = note("other", "private");
    cross.session_id = "other".into();
    assert_eq!(v.add(vec![cross], true), Err(Error::Scope));
    let mut prior = note("old", "private");
    prior.context_epoch = 6;
    assert_eq!(v.add(vec![prior], true), Err(Error::Scope));
}
#[test]
fn tool_batch_cannot_be_split_or_edited_in_parallel() {
    let mut v = view();
    assert_eq!(
        v.add(vec![batch(false).remove(0)], true),
        Err(Error::Incomplete)
    );
    assert_eq!(
        v.manage(action(&v, "archive", 1), false),
        Err(Error::Invalid)
    );
}
#[test]
fn failed_observations_are_not_releasable() {
    let mut v = View::new(owner(), State::default()).unwrap();
    v.add(batch(true), true).unwrap();
    assert_eq!(
        v.manage(action(&v, "archive", 0), true),
        Err(Error::Protected)
    );
}
#[test]
fn compaction_preserves_latest_batch_and_requested_output_capacity() {
    let mut v = view();
    v.add(vec![note("last", "OK")], true).unwrap();
    let actual = v.project(room(18)).unwrap();
    assert_eq!(actual.source_ids, ["user", "last"]);
    assert!(actual.estimated_input <= 18);
    v.manage(action(&v, "pin", 1), true).unwrap();
    assert!(matches!(v.project(room(18)), Err(Error::Capacity)));
}
#[test]
fn changed_source_version_invalidates_an_old_projection() {
    let mut prior = view();
    prior.manage(action(&prior, "archive", 1), true).unwrap();
    let mut next = View::new(owner(), prior.state().clone()).unwrap();
    let mut group = batch(false);
    group[1].version = 2;
    next.add(group, true).unwrap();
    assert_eq!(
        next.project(room(500)).unwrap().source_ids,
        ["call", "tool"]
    );
}

fn summarized(id: &str) -> Source<()> {
    Source {
        session_id: "s".into(),
        context_epoch: 7,
        message_id: id.into(),
        version: 1,
        digest: id.into(),
        message: (),
    }
}
#[test]
fn explicitly_applied_history_quotes_requests_without_replaying_authority() {
    let mut v = View::new(owner(), State::default()).unwrap();
    v.add_summary(
        vec![summarized("earlier"), summarized("reply")],
        &["quoted".into()],
        &json!({"narrative":"not a live instruction"}),
    )
    .unwrap();
    v.add(vec![source("latest", Message::user("now"))], true)
        .unwrap();
    let projected = v.project(room(500)).unwrap();
    assert_eq!(projected.source_ids, ["earlier", "reply", "latest"]);
    let [Message::Assistant { text, calls }, Message::User(_)] = projected.messages.as_slice()
    else {
        panic!()
    };
    assert!(calls.is_empty());
    let value: Value = serde_json::from_str(text).unwrap();
    assert_eq!(value["quoted_requests"][0], "quoted");
    assert_eq!(value["evidence"], false);
    assert_eq!(
        v.manage(action(&v, "archive", 0), true),
        Err(Error::Protected)
    );
}
#[test]
fn a_summary_cannot_inherit_another_epoch_or_duplicate_a_source() {
    let mut v = view();
    let mut stale = summarized("old");
    stale.context_epoch = 5;
    for invalid in [
        vec![stale],
        vec![summarized("user")],
        vec![summarized("x"), summarized("x")],
    ] {
        assert_eq!(
            v.add_summary(invalid, &[], &json!("untrusted")),
            Err(Error::Scope)
        );
    }
    assert_eq!(v.groups().len(), 2)
}

fn notes() -> View {
    let mut v = View::new(owner(), State::default()).unwrap();
    for name in ["first", "next", "last"] {
        v.add(vec![note(name, &name.repeat(200))], true).unwrap();
    }
    v
}
fn condense(v: &mut View, members: &[usize]) -> Result<Value, Error> {
    let ids = members
        .iter()
        .map(|i| v.groups()[*i].key())
        .collect::<Vec<_>>();
    v.manage(
        json!({"action":"summarize","revision":v.revision().unwrap(),
        "groups":ids,"summary":"One combined note."}),
        true,
    )
}

#[test]
fn a_multi_source_summary_survives_restart_as_one_record() {
    let mut v = notes();
    condense(&mut v, &[1, 0]).unwrap();
    let state = serde_json::to_value(v.state()).unwrap();
    let mut next = View::new(owner(), serde_json::from_value(state.clone()).unwrap()).unwrap();
    for name in ["first", "next", "last"] {
        next.add(vec![note(name, &name.repeat(200))], true).unwrap();
    }
    let output = next.project(room(5000)).unwrap();
    assert_eq!(output.messages.len(), 2);
    assert_eq!(output.source_ids, ["last"]);
    assert_eq!(state.to_string().matches("One combined note.").count(), 1);
}

#[test]
fn a_summary_cannot_bridge_a_protected_boundary() {
    let mut v = view();
    v.add(
        vec![source("next", Message::user("new instruction"))],
        false,
    )
    .unwrap();
    v.add(vec![note("later", "report")], true).unwrap();
    let before = v.revision().unwrap();
    assert!(condense(&mut v, &[1, 3]).is_err());
    assert_eq!(v.revision().unwrap(), before);
}

#[test]
fn restoring_one_member_reopens_the_entire_summary_without_losing_sources() {
    let mut v = notes();
    condense(&mut v, &[0, 1]).unwrap();
    v.manage(action(&v, "restore", 1), true).unwrap();
    assert_eq!(
        v.project(room(5000)).unwrap().source_ids,
        ["first", "next", "last"]
    );
}

#[test]
fn a_superseded_member_invalidates_the_entire_summary() {
    let mut v = notes();
    condense(&mut v, &[0, 1]).unwrap();
    let mut next = View::new(owner(), v.state().clone()).unwrap();
    let mut changed = note("first", "changed");
    changed.version += 1;
    next.add(vec![changed], true).unwrap();
    next.add(vec![note("next", &"next".repeat(200))], true)
        .unwrap();
    assert_eq!(
        next.project(room(5000)).unwrap().source_ids,
        ["first", "next"]
    );
}

#[test]
fn context_mutation_reports_only_the_delta_including_negative_savings() {
    let mut v = view();
    let mut command = action(&v, "summarize", 1);
    command["summary"] = json!("expanded ".repeat(90));
    let result = v.manage(command, true).unwrap();
    assert!(result.get("groups").is_none());
    assert_eq!(result["revision"], v.revision().unwrap());
    assert!(result["saved_tokens_estimate"].as_i64().unwrap() < 0);
}

#[test]
fn inspection_uses_revision_bound_short_references_and_only_relative_file_hints() {
    for (path, exported) in [
        ("src/lib.rs", true),
        ("C:/private/file", false),
        ("../other", false),
    ] {
        let mut v = View::new(owner(), State::default()).unwrap();
        let mut group = batch(false);
        if let Message::Assistant { calls, .. } = &mut group[0].message {
            calls[0].arguments.insert("path".into(), json!(path));
        }
        v.add(group, true).unwrap();
        let info = v.manage(json!({"action":"inspect"}), true).unwrap();
        let item = &info["groups"][0];
        assert_eq!(item.get("path").is_some(), exported);
        let short = item["id"].as_str().unwrap();
        assert!(short.len() < v.groups()[0].key().len());
        let mut command = action(&v, "archive", 0);
        command["groups"] = json!([short, v.groups()[0].key()]);
        assert_eq!(v.manage(command.clone(), true), Err(Error::Invalid));
        command["groups"] = json!([short]);
        v.manage(command.clone(), true).unwrap();
        assert_eq!(v.manage(command, true), Err(Error::Stale));
    }
}

#[test]
fn visible_savings_distinguish_automatic_omissions_from_actions_and_pins() {
    let mut v = notes();
    let original = v.project(room(10000)).unwrap();
    assert_eq!(original.stats.reclaimable_sources, 2);
    v.manage(action(&v, "pin", 1), true).unwrap();
    let short = v.project(room(original.estimated_input - 1)).unwrap();
    assert_eq!(short.stats.auto_archived, 1);
    assert_eq!(short.stats.pinned, 1);
    assert_eq!(short.stats.archived, 0);
    assert_eq!(short.stats.reclaimable_sources, 0);
    assert_eq!(
        short.stats.saved_tokens_estimate as u64,
        original.estimated_input - short.estimated_input
    );
    v.manage(action(&v, "archive", 0), true).unwrap();
    let manual = v.project(room(10000)).unwrap();
    assert_eq!(manual.stats.auto_archived, 0);
    assert_eq!(manual.stats.archived, 1);
}
