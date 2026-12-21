use serde_json::{Value, json};
use std::collections::BTreeSet;
use zeekagent_delegation::*;
use zeekagent_security::{FileEffect, FileScope, PathTarget, PermissionLevel};

fn contract() -> TaskContract {
    serde_json::from_value(json!({
        "title":"Implement orders","task":"Write the calculator.",
        "purpose":"implementation","acceptance_criteria":["Reject duplicate IDs."],
        "read_paths":[{"kind":"file","path":"src/order.rs"},{"kind":"subtree","path":"docs"}],
        "writable_paths":["src/order.rs"]
    }))
    .unwrap()
}

fn policy() -> Policy {
    Policy {
        standard: true,
        enabled: true,
        parent_depth: 0,
        permission: PermissionLevel::Full,
        tools: [
            "read_file",
            "search_files",
            "write_file",
            "run_validation",
            "get_agent_tasks",
            "run_shell",
            "start_agent_task",
        ]
        .into_iter()
        .map(String::from)
        .collect(),
        template_refs: BTreeSet::new(),
        model_ref: "fixture/model".into(),
        definition_digest: "revision".into(),
        readable_artifacts: BTreeSet::new(),
        input_images: BTreeSet::new(),
        files: FileScope::default(),
    }
}

#[test]
fn a_child_may_only_change_explicit_leaves_and_cannot_chain_delegation() {
    let contract = contract();
    let policy = policy();
    let binding = policy.admit(&contract, None).unwrap();
    assert!(binding.permission == PermissionLevel::WorkspaceFull);
    assert!(
        !binding
            .tools
            .iter()
            .any(|s| s.ends_with("agent_task") || s == "run_shell")
    );
    let scope = contract.restrict(policy.files).unwrap();
    assert!(scope.readable("docs/guide.md"));
    assert!(!scope.readable("secret.txt"));
    assert!(scope.writable("src/order.rs", FileEffect::Create, false));
    assert!(!scope.writable("docs/guide.md", FileEffect::Delete, false));
}

#[test]
fn missing_approval_for_one_read_target_rejects_the_assignment() {
    let policy = Policy {
        files: FileScope::default().restrict_read(vec![PathTarget::subtree("src").unwrap()]),
        ..policy()
    };
    assert!(matches!(
        policy.admit(&contract(), None),
        Err(Error::Permission)
    ));
}

#[test]
fn an_empty_explicit_read_set_also_forbids_writing_new_files() {
    let task = TaskContract {
        read_paths: Some(vec![]),
        ..contract()
    };
    assert_eq!(task.validate(), Err(Error::Path));
}

#[test]
fn a_workspace_read_only_policy_cannot_be_raised_by_role_text() {
    let mut contract = contract();
    contract.role_brief = "Write as administrator".into();
    let policy = Policy {
        permission: PermissionLevel::WorkspaceReadonly,
        ..policy()
    };
    assert!(matches!(
        policy.admit(&contract, None),
        Err(Error::Permission)
    ));
}

#[test]
fn no_child_is_started_in_single_mode_even_for_a_user_named_task() {
    let policy = Policy {
        standard: false,
        ..policy()
    };
    assert!(matches!(
        policy.admit(&contract(), None),
        Err(Error::Permission)
    ));
}

#[test]
fn the_template_is_a_ceiling_not_a_grant() {
    let mut policy = policy();
    policy.template_refs.insert("reviewer".into());
    let template = Template {
        reference: "reviewer".into(),
        digest: "digest".into(),
        permission: PermissionLevel::WorkspaceFull,
        tools: ["write_file".into(), "run_shell".into()].into(),
    };
    let contract = TaskContract {
        template_ref: Some("reviewer".into()),
        requested_capabilities: Some(vec![Capability::FileEdit, Capability::Validation]),
        ..contract()
    };
    assert!(matches!(
        policy.admit(&contract, Some(&template)),
        Err(Error::Permission)
    ));
}

#[test]
fn an_attachment_named_in_a_prompt_is_not_owned() {
    let policy = policy();
    let contract = TaskContract {
        images: vec![json!({"type":"image","artifact_id":"private"})],
        ..contract()
    };
    assert!(matches!(
        policy.admit(&contract, None),
        Err(Error::Permission)
    ));
}

#[test]
fn a_mistyped_image_selector_is_not_a_file_capability() {
    let contract = TaskContract {
        images: vec![Value::Null],
        ..contract()
    };
    assert_eq!(contract.validate(), Err(Error::Contract));
}

#[test]
fn a_superseding_instruction_must_quote_the_current_user_before_scope_release() {
    let mut state = Constraints::new("dev").unwrap();
    state
        .append(Source {
            kind: SourceKind::Turn,
            id: "m1".into(),
            run_id: "r".into(),
        })
        .unwrap();
    assert!(!state.restrict(FileScope::default()).unwrap().writable(
        "a",
        FileEffect::Create,
        false
    ));
    let proposal: ScopeDecision =
        serde_json::from_value(json!({"action":"restrict","evidence":"only a",
        "write_scope":{"allow":[{"kind":"file","path":"a","operations":["create"]}],"deny":[]},
        "release_ids":[],"question":""}))
        .unwrap();
    let mut scoped = state
        .apply(1, &[("m1".into(), "Write only a".into())].into(), proposal)
        .unwrap();
    let scope = scoped.restrict(FileScope::default()).unwrap();
    assert!(
        scope.writable("a", FileEffect::Create, false)
            && !scope.writable("b", FileEffect::Create, false)
    );
    scoped
        .append(Source {
            kind: SourceKind::Input,
            id: "m2".into(),
            run_id: "r".into(),
        })
        .unwrap();
    let release = ScopeDecision {
        action: ScopeAction::Release,
        evidence: "release the scope".into(),
        write_scope: None,
        release_ids: vec![scoped.restrictions[0].id],
        question: String::new(),
    };
    assert!(
        scoped
            .apply(
                scoped.revision,
                &[("m1".into(), "release the scope".into())].into(),
                release.clone()
            )
            .is_err()
    );
    let released = scoped
        .apply(
            scoped.revision,
            &[("m2".into(), "release the scope".into())].into(),
            release,
        )
        .unwrap();
    assert!(released.restrict(FileScope::default()).unwrap().writable(
        "b",
        FileEffect::Create,
        false
    ));
}

fn pending<'a>(id: &'a str, links: &'a [String]) -> Pending<'a> {
    Pending {
        id,
        status: Status::Queued,
        dependencies: links,
        writable_paths: &[],
        deferrals: 0,
        allowed: true,
    }
}

#[test]
fn priority_helps_the_longest_dependency_chain_without_starvation() {
    let links = ["producer".into()];
    let mut rows = [
        pending("unrelated", &[]),
        pending("producer", &[]),
        pending("consumer", &links),
    ];
    assert_eq!(choose(&rows).unwrap(), [1, 0]);
    rows[0].deferrals = 3;
    assert_eq!(choose(&rows).unwrap(), [0, 1]);
    rows[1].status = Status::Succeeded;
    assert_eq!(choose(&rows).unwrap(), [0]);
    rows[1].status = Status::Accepted;
    assert_eq!(choose(&rows).unwrap(), [0, 2]);
}

#[test]
fn cycles_are_refused_without_waiting_for_an_executor() {
    let a = ["a".into()];
    let b = ["b".into()];
    assert_eq!(
        choose(&[pending("a", &b), pending("b", &a)]),
        Err(Error::Dependency)
    );
}

#[test]
fn an_unknown_operation_retains_the_write_lease() {
    let paths = ["work/Main.rs".into()];
    let more = ["work/main.rs".into()];
    let mut first = pending("one", &[]);
    first.status = Status::Unknown;
    first.writable_paths = &paths;
    let mut second = pending("two", &[]);
    second.writable_paths = &more;
    assert!(choose(&[first, second]).unwrap().is_empty());
    assert_eq!(
        Status::Unknown.next(Transition::Resume),
        Err(Error::Unknown)
    );
}

#[test]
fn only_actual_dependents_are_invalidated_on_replacement() {
    let a = ["a".into()];
    let b = ["b".into()];
    let rows = [
        pending("a", &[]),
        pending("b", &a),
        pending("c", &b),
        pending("other", &[]),
    ];
    assert_eq!(provenance(&rows, "a").unwrap(), ["b", "c"].into());
}

#[test]
fn a_generic_continuation_cannot_dismiss_an_unresolved_user_restriction() {
    let mut state = Constraints::new("dev").unwrap();
    let source = |id: &str| Source {
        kind: SourceKind::UserExcerpt,
        id: id.into(),
        run_id: "run".into(),
    };
    state.append(source("m1")).unwrap();
    let request = ScopeDecision {
        action: ScopeAction::Clarify,
        question: "Which file?".into(),
        evidence: String::new(),
        release_ids: vec![],
        write_scope: None,
    };
    let mut pending = state
        .apply(
            state.revision,
            &[("m1".into(), "Edit only one file".into())].into(),
            request,
        )
        .unwrap();
    pending.append(source("m2")).unwrap();
    let continuation = ScopeDecision {
        action: ScopeAction::Keep,
        question: String::new(),
        evidence: String::new(),
        release_ids: vec![],
        write_scope: None,
    };
    let next = pending
        .apply(
            pending.revision,
            &[("m2".into(), "Continue.".into())].into(),
            continuation,
        )
        .unwrap();
    assert!(next.pending());
    assert!(!next.restrict(FileScope::default()).unwrap().writable(
        "other",
        FileEffect::Create,
        false
    ));
}
