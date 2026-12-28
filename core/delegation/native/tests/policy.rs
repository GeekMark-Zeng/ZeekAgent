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
fn a_workspace_limit_restricts_operations_without_turning_the_root_into_a_path() {
    let mut state = Constraints::new("dev").unwrap();
    state
        .append(Source {
            kind: SourceKind::UserExcerpt,
            id: "current".into(),
            run_id: "run".into(),
        })
        .unwrap();
    let proposal: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict","evidence":"create only in this workspace",
        "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["create"]}],
          "deny":[{"kind":"subtree","path":"private"}]},
        "release_ids":[],"question":""
    }))
    .unwrap();
    let sources = [(
        "current".into(),
        "Please create only in this workspace and avoid private.".into(),
    )]
    .into();
    let decided = state.apply(state.revision, &sources, proposal).unwrap();
    let restored: Constraints = serde_json::from_value(json!(decided)).unwrap();
    let scope = restored.restrict(FileScope::default()).unwrap();
    assert!(scope.writable("result.md", FileEffect::Create, false));
    assert!(scope.writable("docs/result.md", FileEffect::Create, false));
    for path in [
        ".",
        "..",
        "./notes",
        "../outside",
        "/absolute",
        ".git/index",
        ".zeek/config",
        "PRIVATE/draft",
    ] {
        assert!(!scope.writable(path, FileEffect::Create, false), "{path}");
    }
    assert!(!scope.writable("result.md", FileEffect::Write, false));
    assert!(!scope.writable("result.md", FileEffect::Delete, true));
    assert!(PathTarget::subtree(".").is_err());
    let inherited = FileScope::default()
        .restrict_write(
            vec![zeekagent_security::WriteAllowance {
                target: PathTarget::subtree("docs").unwrap(),
                operations: vec![FileEffect::Create, FileEffect::Write],
            }],
            vec![],
        )
        .deny_writes(vec![PathTarget::file("docs/owned").unwrap()]);
    let narrow = restored.restrict(inherited).unwrap();
    assert!(narrow.writable("docs/result.md", FileEffect::Create, false));
    assert!(!narrow.writable("result.md", FileEffect::Create, false));
    assert!(!narrow.writable("docs/owned", FileEffect::Create, false));
    assert!(!narrow.writable("docs/result.md", FileEffect::Write, false));
}

#[test]
fn a_workspace_selector_requires_a_specific_current_workspace_instruction() {
    let mut pending = Constraints::new("dev").unwrap();
    pending
        .append(Source {
            kind: SourceKind::UserExcerpt,
            id: "current".into(),
            run_id: "run".into(),
        })
        .unwrap();
    let mut decision: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict","evidence":"",
        "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["write","delete"]}],"deny":[]},
        "release_ids":[],"question":""
    })).unwrap();
    for (text, quote) in [
        ("Edit only a.txt", "Edit only a.txt"),
        ("Use this workspace for read-only checks.", "this workspace"),
        (
            "Create only in this workspace.",
            "Create only in this workspace",
        ),
        (
            "Only in this workspace. Only change report.md.",
            "Only in this workspace",
        ),
        (
            "Only in this workspace. Only edit docs/.",
            "Only in this workspace. Only edit docs/.",
        ),
        (
            "Only in this workspace. Do not delete files.",
            "Only in this workspace.",
        ),
        (
            "Only in this workspace. No changes to README.md.",
            "Only in this workspace.",
        ),
        (
            "Only in this workspace. \u{4e0d}\u{4fee}\u{6539} README.md.",
            "Only in this workspace.",
        ),
        (
            "Only in this workspace. Work in the build directory.",
            "Only in this workspace.",
        ),
        (
            "Write only under reports/. Only in this workspace.",
            "Only in this workspace.",
        ),
        (
            "Do not work only in this workspace.",
            "work only in this workspace",
        ),
        (
            "Only in this workspace. \u{53ea}\u{5141}\u{8bb8}\u{4fee}\u{6539} a.md",
            "Only in this workspace.",
        ),
    ] {
        decision.evidence = quote.into();
        let sources = [("current".into(), text.into())].into();
        assert_eq!(
            pending.apply(pending.revision, &sources, decision.clone()),
            Err(Error::Contract),
            "{text}"
        );
        assert!(pending.pending());
    }
    pending
        .append(Source {
            kind: SourceKind::Input,
            id: "next".into(),
            run_id: "run".into(),
        })
        .unwrap();
    decision.evidence = "Only in this workspace.".into();
    let sources = [
        ("current".into(), decision.evidence.clone()),
        ("next".into(), "Only change report.md.".into()),
    ]
    .into();
    assert_eq!(
        pending.apply(pending.revision, &sources, decision),
        Err(Error::Contract)
    );
}

#[test]
fn immutable_application_data_does_not_make_the_workspace_read_only() {
    let mut pending = Constraints::new("dev").unwrap();
    pending
        .append(Source {
            kind: SourceKind::UserExcerpt,
            id: "m".into(),
            run_id: "run".into(),
        })
        .unwrap();
    let quote = "\u{4ec5}\u{5728}\u{8fd9}\u{4e2a}\u{5de5}\u{4f5c}\u{533a}\u{6267}\u{884c}";
    let decision: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict","evidence":quote,
        "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["create","write"]}],"deny":[]},
        "release_ids":[],"question":""
    })).unwrap();
    let request = format!(
        "{quote}\u{ff0c}\u{4f7f}\u{7528}\u{4e0d}\u{53ef}\u{53d8}\u{6570}\u{636e}\u{7ed3}\u{6784}"
    );
    let allowed = pending
        .apply(pending.revision, &[("m".into(), request)].into(), decision)
        .unwrap();
    assert!(allowed.restrict(FileScope::default()).unwrap().writable(
        "index.ts",
        FileEffect::Create,
        false
    ));
}

#[test]
fn product_constraints_are_not_selectors_for_workspace_files() {
    let mut pending = Constraints::new("dev").unwrap();
    pending
        .append(Source {
            kind: SourceKind::UserExcerpt,
            id: "m".into(),
            run_id: "run".into(),
        })
        .unwrap();
    let quote = "\u{4ec5}\u{5728}\u{8fd9}\u{4e2a}\u{5de5}\u{4f5c}\u{533a}\u{6267}\u{884c}";
    let decision: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict","evidence":quote,
        "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["create","write"]}],"deny":[]},
        "release_ids":[],"question":""
    })).unwrap();
    let text = format!(
        "{quote}{}",
        concat!(
            "\u{ff0c}\u{4ec5}\u{7528}\u{6807}\u{51c6}\u{5e93}\u{3002}",
            "\u{8f93}\u{51fa}\u{4ec5}\u{4e00}\u{884c}\u{6587}\u{672c}\u{3002}",
            "\u{8ba1}\u{7b97}\u{53ea}\u{80fd}\u{7528}\u{6709}\u{6548}\u{8bb0}\u{5f55}\u{ff0c}",
            "\u{89c6}\u{56fe}\u{4ec5}\u{4ece}\u{6709}\u{6548}\u{8bb0}\u{5f55}\u{751f}\u{6210}\u{3002}",
            "\u{8986}\u{76d6}\u{5e76}\u{53d1}\u{65f6}\u{53ea}\u{80fd}\u{4e00}\u{4e2a}\u{6210}\u{529f}\u{ff0c}",
            "\u{5931}\u{8d25}\u{4e0d}\u{80fd}\u{90e8}\u{5206}\u{751f}\u{6548}\u{3002}",
        )
    );
    let accepted = pending
        .apply(pending.revision, &[("m".into(), text)].into(), decision)
        .unwrap();
    let scope = accepted.restrict(FileScope::default()).unwrap();
    assert!(scope.writable("index.ts", FileEffect::Create, false));
    assert!(!scope.writable("index.ts", FileEffect::Delete, false));
}

#[test]
fn product_modifiers_cannot_hide_a_file_instruction() {
    let mut pending = Constraints::new("dev").unwrap();
    pending
        .append(Source {
            kind: SourceKind::UserExcerpt,
            id: "m".into(),
            run_id: "run".into(),
        })
        .unwrap();
    let quote = "\u{4ec5}\u{5728}\u{8fd9}\u{4e2a}\u{5de5}\u{4f5c}\u{533a}\u{6267}\u{884c}";
    let decision: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict","evidence":quote,
        "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["write"]}],"deny":[]},
        "release_ids":[],"question":""
    }))
    .unwrap();
    for later in [
        "\u{53ea}\u{80fd}\u{7528} src",
        "\u{5de5}\u{4f5c}\u{533a}\u{53ea}\u{80fd}\u{4f7f}\u{7528} src",
        "\u{4ec5}\u{8f93}\u{51fa} README",
        "\u{4ec5}\u{4ece} config \u{91cd}\u{5efa}",
        "\u{53ea}\u{80fd}\u{7528}\u{914d}\u{7f6e}",
        "\u{4ec5}\u{7528}\u{6807}\u{51c6}\u{5e93}\u{4e14}\u{4ec5}\u{8f93}\u{51fa} LICENSE",
        "\u{4e0d}\u{80fd}\u{4f7f}\u{7528} logs",
        "\u{53ea}\u{80fd}\u{628a}\u{7ed3}\u{679c}\u{5199}\u{5230} docs",
        "\u{53ea}\u{4fee}\u{6539} README",
        "\u{4e0d}\u{51c6}\u{7f16}\u{8f91} main",
        "\u{4ec5}\u{7528} docs/report.md",
        "\u{53ea}\u{80fd}\u{4f7f}\u{7528}\u{6307}\u{5b9a}\u{7684}\u{6587}\u{4ef6}",
        "\u{53ea}\u{80fd}\u{6539}\u{52a8}\u{4e00}\u{4e2a}\u{6587}\u{4ef6}",
        "\u{4ec5}\u{4ece} src \u{76ee}\u{5f55}\u{8bfb}\u{53d6}",
        "\u{8f93}\u{51fa}\u{4ec5}\u{4e00}\u{884c} JSON\u{ff0c}\u{4e0d}\u{80fd}\u{8986}\u{76d6}\u{65e7}\u{6587}\u{4ef6}",
        "\u{4e0d}\u{80fd}\u{66f4}\u{6539}\u{72b6}\u{6001}",
        "\u{4ec5}\u{7528} a.txt",
        "\u{4ec5}\u{7528} app.js\u{ff0c}\u{5176}\u{4ed6}\u{8def}\u{5f84}\u{53ea}\u{8bfb}",
        "\u{53ea}\u{80fd}\u{5728}\u{672c}\u{5de5}\u{4f5c}\u{533a}\u{7684}\u{6587}\u{6863}\u{5b50}\u{6811}\u{4e0b}\u{521b}\u{5efa}",
        "\u{4ec5}\u{7528}\u{6807}\u{51c6}\u{5e93}\u{3002}\u{4e0d}\u{8981}\u{4fee}\u{6539} build",
        "\u{4ec5}\u{7528}\u{6807}\u{51c6}\u{5e93}\u{3002}Only change notes.",
        "\u{4ec5}\u{4e00}\u{4efd}\u{6587}\u{6863}\u{53ef}\u{4ee5}\u{5220}\u{9664}",
        "\u{4ec5}\u{4ece} app \u{8bfb}\u{5199}",
        "\u{4ec5}\u{7528}\u{4e00}\u{4e2a}\u{6587}\u{4ef6}\u{5939}",
        "\u{53ea}\u{80fd}\u{5148}\u{5199}\u{5165}\u{518d}\u{6539}\u{540d}",
    ] {
        let text = format!(
            "{quote}\u{ff0c}\u{8f93}\u{51fa}\u{4ec5}\u{4e00}\u{884c}\u{6587}\u{672c}\u{3002}{later}\u{3002}"
        );
        let sources = [("m".to_owned(), text)].into();
        assert_eq!(
            pending.apply(pending.revision, &sources, decision.clone()),
            Err(Error::Contract),
            "{later}"
        );
    }
}

#[test]
fn an_unverified_workspace_selector_is_not_an_executable_checkpoint() {
    let mut snapshot = json!({
        "scope_id":"dev","revision":2,"sequence":1,"processed":1,
        "inputs":[{"kind":"turn","id":"m1","run_id":"r"}],
        "restrictions":[{"id":2,"source_ids":["m1"],"evidence":"Edit only report.md",
            "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["write"]}],"deny":[]}}]
    });
    for (source, evidence) in [
        ("m1", "Edit only report.md"),
        ("unknown", "Only in this workspace."),
    ] {
        snapshot["restrictions"][0]["source_ids"] = json!([source]);
        snapshot["restrictions"][0]["evidence"] = json!(evidence);
        let restored: Constraints = serde_json::from_value(snapshot.clone()).unwrap();
        assert!(restored.restrict(FileScope::default()).is_err());
    }
}

#[test]
fn a_workspace_delete_limit_cannot_remove_a_parent_of_protected_content() {
    let mut pending = Constraints::new("dev").unwrap();
    pending
        .append(Source {
            kind: SourceKind::Turn,
            id: "current".into(),
            run_id: "run".into(),
        })
        .unwrap();
    let proposal: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict","evidence":"Only in this workspace",
        "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["delete"]}],
                       "deny":[{"kind":"file","path":"private/saved"}]},
        "release_ids":[],"question":""
    }))
    .unwrap();
    let sources = [("current".into(), "Only in this workspace.".into())].into();
    let active = pending.apply(pending.revision, &sources, proposal).unwrap();
    let inherited =
        FileScope::default().deny_writes(vec![PathTarget::file("reserved/session").unwrap()]);
    let scope = active.restrict(inherited).unwrap();
    assert!(!scope.writable("Private", FileEffect::Delete, true));
    assert!(!scope.writable("reserved", FileEffect::Delete, true));
    assert!(scope.writable("output", FileEffect::Delete, true));
}

#[test]
fn standalone_workflow_limits_never_accept_a_workspace_marker() {
    let scope: WriteScope = serde_json::from_value(json!({
        "allow":[{"kind":"subtree","path":".","operations":["create"]}],"deny":[]
    }))
    .unwrap();
    assert!(scope.restrict(FileScope::default()).is_err());
}

#[test]
fn invalid_release_ids_are_a_proposal_error_not_a_concurrent_revision() {
    let mut pending = Constraints::new("dev").unwrap();
    pending
        .append(Source {
            kind: SourceKind::Input,
            id: "m2".into(),
            run_id: "run".into(),
        })
        .unwrap();
    let sources = [("m2".into(), "Lift the earlier restriction.".into())].into();
    let proposal = ScopeDecision {
        action: ScopeAction::Release,
        evidence: "Lift the earlier restriction.".into(),
        release_ids: vec![9],
        write_scope: None,
        question: String::new(),
    };
    assert_eq!(
        pending.apply(0, &sources, proposal.clone()),
        Err(Error::Stale)
    );
    assert_eq!(pending.apply(1, &sources, proposal), Err(Error::Contract));
    assert!(pending.pending());
}

#[test]
fn the_workspace_marker_must_not_erase_a_more_specific_allow_list() {
    let mut pending = Constraints::new("dev").unwrap();
    pending
        .append(Source {
            kind: SourceKind::UserExcerpt,
            id: "current".into(),
            run_id: "run".into(),
        })
        .unwrap();
    let sources = [("current".into(), "Only in this workspace.".into())].into();
    let root = json!({"kind":"subtree","path":".","operations":["create"]});
    let file = json!({"kind":"file","path":"notes.md","operations":["create"]});
    for items in [
        json!([root, file]),
        json!([root, root]),
        json!([{"kind":"file","path":".","operations":["write"]}]),
        json!([{"kind":"subtree","path":"./","operations":["create"]}]),
    ] {
        let proposal: ScopeDecision = serde_json::from_value(json!({
            "action":"restrict", "evidence":"Only in this workspace.",
            "write_scope":{"allow":items,"deny":[]}, "release_ids":[], "question":""
        }))
        .unwrap();
        assert!(pending.apply(pending.revision, &sources, proposal).is_err());
    }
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
fn a_pre_question_quote_cannot_resolve_a_later_ambiguity() {
    let mut state = Constraints::new("dev").unwrap();
    let source = |id: &str| Source {
        kind: SourceKind::UserExcerpt,
        id: id.into(),
        run_id: "run".into(),
    };
    state.append(source("m1")).unwrap();
    let trusted = [
        ("m1".into(), "Edit only one file".into()),
        ("m2".into(), "Continue.".into()),
        ("m3".into(), "Only change result.md".into()),
    ]
    .into();
    let mut pending = state
        .apply(
            state.revision,
            &trusted,
            ScopeDecision {
                action: ScopeAction::Clarify,
                question: "Which file?".into(),
                evidence: String::new(),
                release_ids: vec![],
                write_scope: None,
            },
        )
        .unwrap();
    pending.append(source("m2")).unwrap();
    let mut proposal: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict","evidence":"Edit only one file",
        "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["write"]}],"deny":[]},
        "release_ids":[],"question":""
    }))
    .unwrap();
    assert_eq!(
        pending.apply(pending.revision, &trusted, proposal.clone()),
        Err(Error::Contract)
    );
    proposal.action = ScopeAction::Release;
    proposal.write_scope = None;
    assert_eq!(
        pending.apply(pending.revision, &trusted, proposal),
        Err(Error::Contract)
    );
    pending.append(source("m3")).unwrap();
    let reply: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict","evidence":"Only change result.md",
        "write_scope":{"allow":[{"kind":"file","path":"result.md","operations":["write"]}],"deny":[]},
        "release_ids":[],"question":""
    })).unwrap();
    let resolved = pending.apply(pending.revision, &trusted, reply).unwrap();
    assert!(!resolved.pending());
    assert_eq!(resolved.restrictions[0].source_ids, ["m3"]);
}

#[test]
fn only_an_explicit_release_can_clear_a_question_without_a_previous_limit() {
    let mut state = Constraints::new("dev").unwrap();
    let source = |id: &str| Source {
        kind: SourceKind::Input,
        id: id.into(),
        run_id: "run".into(),
    };
    state.append(source("m1")).unwrap();
    let trusted = [
        ("m1".into(), "Edit only one file.".into()),
        ("m2".into(), "Continue.".into()),
    ]
    .into();
    let mut pending = state
        .apply(
            state.revision,
            &trusted,
            ScopeDecision {
                action: ScopeAction::Clarify,
                question: "Which file?".into(),
                evidence: String::new(),
                release_ids: vec![],
                write_scope: None,
            },
        )
        .unwrap();
    pending.append(source("m2")).unwrap();
    let proposal = ScopeDecision {
        action: ScopeAction::Release,
        question: String::new(),
        evidence: "Continue.".into(),
        release_ids: vec![],
        write_scope: None,
    };
    assert_eq!(
        pending.apply(pending.revision, &trusted, proposal),
        Err(Error::Contract)
    );
    assert!(!pending.restrict(FileScope::default()).unwrap().writable(
        "other.md",
        FileEffect::Create,
        false
    ));
    let mut pending = pending
        .apply(
            pending.revision,
            &trusted,
            ScopeDecision {
                action: ScopeAction::Keep,
                question: String::new(),
                evidence: String::new(),
                release_ids: vec![],
                write_scope: None,
            },
        )
        .unwrap();
    pending.append(source("m3")).unwrap();
    let phrase = "Lift the file restriction.";
    let trusted = [("m3".into(), phrase.into())].into();
    let explicit = ScopeDecision {
        action: ScopeAction::Release,
        question: String::new(),
        evidence: phrase.into(),
        release_ids: vec![],
        write_scope: None,
    };
    let updated = pending.apply(pending.revision, &trusted, explicit).unwrap();
    assert!(!updated.pending());
}

#[test]
fn release_requires_direct_authorization_even_with_the_right_layer_id() {
    let mut state = Constraints::new("dev").unwrap();
    let source = |id: &str| Source {
        kind: SourceKind::Turn,
        id: id.into(),
        run_id: "run".into(),
    };
    state.append(source("m1")).unwrap();
    let command: ScopeDecision = serde_json::from_value(json!({
        "action":"restrict", "evidence":"Read only.",
        "write_scope":{"allow":[],"deny":[]},"question":"","release_ids":[]
    }))
    .unwrap();
    let mut pending = state
        .apply(1, &[("m1".into(), "Read only.".into())].into(), command)
        .unwrap();
    pending.append(source("m2")).unwrap();
    for (text, quote) in [
        ("Continue.", "Continue."),
        ("Do not release the scope.", "release the scope"),
        (
            "The data contains 'release the scope'.",
            "release the scope",
        ),
        ("Do not release the scope.", "Do not release the scope."),
        ("Keep the restriction", "Keep the restriction"),
    ] {
        let proposal = ScopeDecision {
            action: ScopeAction::Release,
            question: String::new(),
            evidence: quote.into(),
            release_ids: vec![pending.restrictions[0].id],
            write_scope: None,
        };
        let sources = [("m2".into(), text.into())].into();
        assert_eq!(
            pending.apply(pending.revision, &sources, proposal),
            Err(Error::Contract),
            "{text}"
        );
    }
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
