use super::*;

fn restart_using_library(requirement: &str, other: &str) -> Item {
    check_restart(requirement, other, &[ENTRY, other])
}

fn check_restart(requirement: &str, other: &str, changed: &[&str]) -> Item {
    let (mut plan, mut facts, mut report) = execution();
    plan.cli_entry = None;
    plan.original.insert("message".into(), requirement.into());
    plan.passages[0].text = requirement.into();
    plan.passages[0].end = requirement.len();
    let id = plan.passages[0].criterion_id();
    plan.criteria[0].id = id.clone();
    plan.criteria[0].requirement = requirement.into();
    plan.criteria[0].persistent = true;
    plan.changed_paths = changed.iter().map(|p| (*p).to_owned()).collect();
    plan.readable.insert(other.into());
    if let Some((dir, _)) = other.rsplit_once('/') {
        plan.snapshot.manifest.directories.insert(dir.into());
    }
    plan.snapshot
        .manifest
        .files
        .insert(other.into(), FileVersion::new(b"value = 1", false));
    facts.sources.insert(other.into(), "value = 1".into());
    let item = &mut report["acceptance_items"][0];
    item["criterion_id"] = json!(id);
    item["requirement"] = json!(requirement);
    assess(&plan, &facts, report).unwrap().items.remove(0)
}

const CLI_RESTART: &str = "Build a CLI that preserves the saved order after a restart.";

#[test]
fn testing_an_existing_python_cli_still_requires_a_restart_in_the_actual_program() {
    let task = "Test the existing Python CLI and verify the saved order after a restart.";
    for changes in [&[][..], &[TEST]] {
        let checked = check_restart(task, "library.py", changes);
        assert!(checked.issues.contains(&Issue::Launch), "{checked:?}");
    }
}

#[test]
fn unchanged_python_helpers_do_not_turn_a_different_runtime_into_a_python_cli() {
    let task = "Test the Node CLI with Python tests and verify the saved order after a restart.";
    assert!(
        !check_restart(task, "library.py", &[TEST])
            .issues
            .contains(&Issue::Launch)
    );
}

#[test]
fn a_library_check_cannot_prove_restart_when_cli_modules_have_not_been_disambiguated() {
    assert!(
        restart_using_library(CLI_RESTART, "library.py")
            .issues
            .contains(&Issue::Launch)
    );
}

#[test]
fn a_package_main_next_to_an_unrelated_script_cannot_hide_a_restart_requirement() {
    assert!(
        restart_using_library(CLI_RESTART, "pkg/__main__.py")
            .issues
            .contains(&Issue::Launch)
    );
}

#[test]
fn an_explicit_python_module_still_requires_a_real_restart() {
    let text = "Use a CLI invoked by py -m store that keeps the saved order after a restart.";
    assert!(
        restart_using_library(text, "library.py")
            .issues
            .contains(&Issue::Launch)
    );
}

#[test]
fn a_library_only_assignment_does_not_require_a_cli_launch() {
    let text = "Build a Python library that preserves the saved order after a restart.";
    assert!(
        !restart_using_library(text, "library.py")
            .issues
            .contains(&Issue::Launch)
    );
}

fn review_one_retry(source: &str) -> Item {
    let (mut plan, facts, mut report) = execution();
    let mut policy = Requirements::for_turn("m", source, "project", true).unwrap();
    policy.protect(Strategy::Standard, false).unwrap();
    let primary = &policy.passages[0];
    report["acceptance_items"][0]["criterion_id"] = json!(primary.criterion_id());
    report["acceptance_items"][0]["requirement"] = json!(primary.text);
    plan.original = policy.original;
    plan.passages = policy.passages;
    plan.criteria = policy.criteria;
    let mut result = assess(&plan, &facts, report).unwrap();
    result.items.remove(0)
}

#[test]
fn one_executed_method_does_not_cover_success_and_refusal_under_the_same_key() {
    let item =
        review_one_retry("Make retries idempotent and reject changed content under the same key.");
    assert!(item.issues.contains(&Issue::Duplicate), "{item:?}");
    assert!(item.issues.contains(&Issue::Launch));
}

#[test]
fn splitting_the_key_rule_into_two_adjacent_passages_keeps_the_replay_requirement() {
    let item =
        review_one_retry("Requests are idempotent. Reject changed content under the same key.");
    assert!(item.issues.contains(&Issue::Launch), "{item:?}");
    assert_eq!(item.requirement, "Requests are idempotent.");
}

#[test]
fn retry_qualification_does_not_force_reuse_after_a_business_refusal() {
    let item = review_one_retry(
        "Only successful requests are idempotent. Reject different content under the same key.",
    );
    assert!(!item.issues.contains(&Issue::Launch));
    assert!(!item.issues.contains(&Issue::Duplicate));
}

#[test]
fn retry_rules_do_not_inherit_key_constraints_from_another_turn() {
    let mut policy =
        Requirements::for_turn("a", "Make retries idempotent.", "owner", true).unwrap();
    policy
        .extend_turn("b", "Store preferences under the same key.", true)
        .unwrap();
    policy.protect(Strategy::Standard, false).unwrap();
    assert!(!policy.criteria.iter().any(|c| c.kind == Kind::Behavior));
}

#[test]
fn recovered_chinese_retry_rules_keep_the_original_obligation_and_work_item_identity() {
    let mut policy = Requirements::for_turn(
        "source",
        "\u{91cd}\u{590d}\u{8bf7}\u{6c42}\u{5e42}\u{7b49}\u{ff0c}\u{540c}\u{952e}\u{4e0d}\u{540c}\u{5185}\u{5bb9}\u{62d2}\u{7edd}\u{3002}",
        "worker",
        true,
    ).unwrap();
    policy.passages[0].work_item_id = Some("item".into());
    policy.protect(Strategy::Standard, false).unwrap();
    let mut loaded: Requirements = serde_json::from_value(json!(policy)).unwrap();
    loaded.protect(Strategy::Standard, false).unwrap();
    let (mut plan, ..) = execution();
    plan.passages = loaded.passages;
    plan.criteria = loaded.criteria;
    assert_eq!(
        plan.keyed_retries(),
        [plan.passages[0].criterion_id()].into()
    );
}

#[test]
fn a_retry_rule_does_not_spread_between_different_work_items() {
    let mut policy = Requirements::for_turn(
        "m",
        "Make imports idempotent. Store settings under the same key.",
        "owner",
        true,
    )
    .unwrap();
    policy.passages[0].work_item_id = Some("first".into());
    policy.passages[1].work_item_id = Some("second".into());
    policy.protect(Strategy::Standard, false).unwrap();
    assert!(!policy.criteria.iter().any(|c| c.kind == Kind::Behavior));
}

#[test]
fn two_executed_methods_with_separate_relaunch_receipts_can_cover_keyed_retries() {
    let (mut plan, mut facts, mut report) = execution();
    let source = r#"import unittest, sys, subprocess
class Run(unittest.TestCase):
    def test_save(self):
        first = subprocess.run([sys.executable, 'order.py', 'save'])
        second = subprocess.run([sys.executable, 'order.py', 'save'])
        self.assertEqual(first.returncode, second.returncode)
    def test_refuse(self):
        first = subprocess.run([sys.executable, 'order.py', 'refuse'])
        second = subprocess.run([sys.executable, 'order.py', 'refuse'])
        self.assertNotEqual(first.returncode, 0)
        self.assertEqual(first.returncode, second.returncode)
"#;
    let refused = "test_benchmark.Run.test_refuse";
    let rule = "Handle idempotent retries using the same key.";
    plan.original.insert("message".into(), rule.into());
    plan.passages[0].text = rule.into();
    plan.passages[0].end = rule.len();
    let key = plan.passages[0].criterion_id();
    plan.criteria[0].id = key.clone();
    plan.criteria[0].requirement = rule.into();
    plan.snapshot
        .manifest
        .files
        .insert(TEST.into(), FileVersion::new(source.as_bytes(), false));
    facts.sources.insert(TEST.into(), source.into());
    let process = &mut facts.processes[0];
    process.input_digest = plan
        .snapshot
        .manifest
        .project(&process.input_paths)
        .unwrap()
        .digest();
    let output = format!(
        "test_save ({METHOD}) ... ok\ntest_refuse ({refused}) ... ok\n\nRan 2 tests in 2.0s\n\nOK\n"
    );
    let seal = bytes_digest(output.as_bytes());
    let proofs = [METHOD, refused].map(|name| launch_reference(process, &seal, name, ENTRY, 2));
    let ExecutionOutput::Command {
        stderr,
        stderr_digest,
        launch_refs,
        ..
    } = &mut process.output
    else {
        unreachable!()
    };
    *stderr = output;
    *stderr_digest = seal;
    *launch_refs = proofs.into();
    facts
        .action_digests
        .insert(process.operation_id.clone(), process.action_digest());
    let row = &mut report["acceptance_items"][0];
    row["criterion_id"] = json!(key);
    row["requirement"] = json!(rule);
    row["scenario"]["assertions"]
        .as_array_mut()
        .unwrap()
        .push(json!({"process_id":"p1","test_path":TEST,"test_name":refused}));
    let result = assess(&plan, &facts, report).unwrap();
    assert_eq!(result.status, Status::Passed, "{:?}", result.reasons());
}

#[test]
fn a_shared_sort_key_cannot_create_a_retry_contract_for_an_unrelated_import() {
    let item = review_one_retry("Make imports idempotent. Sort exports by the same key.");
    assert!(!item.issues.contains(&Issue::Launch));
}

#[test]
fn an_explicit_key_release_limits_the_retry_rule_to_successful_operations() {
    for limit in [
        "Only successful requests reserve the key.",
        "Rejected requests do not consume a key.",
        "Failed requests don't reserve the key.",
    ] {
        let item = review_one_retry(&format!(
            "Requests are idempotent. Reject different content with the same key. {limit}"
        ));
        assert!(!item.issues.contains(&Issue::Launch), "{limit}");
    }
}

#[test]
fn a_qualified_idempotency_key_in_the_next_clause_does_not_require_an_extra_replay() {
    let text = "Only successful requests are idempotent. Reject changed content with the same idempotency key.";
    let mut policy = Requirements::for_turn("m", text, "owner", true).unwrap();
    policy.protect(Strategy::Standard, false).unwrap();
    assert!(!policy.criteria.iter().any(|c| c.kind == Kind::Behavior));
}

#[test]
fn an_unrelated_exclusive_success_does_not_waive_the_retry_rule() {
    let item = review_one_retry(
        "Requests are idempotent. Reject different content with the same key. Only successful exports are retained.",
    );
    assert!(item.issues.contains(&Issue::Launch));
}

#[test]
fn original_sentences_retain_file_names_decimals_and_exact_unicode_offsets() {
    let text = " \u{1f4ce} Check `a;b.md` and total 2.3. And. \u{6838}\u{5bf9}\u{3002}\u{5e76}\u{4e14}\u{ff1b}\n  Reopen it.";
    let policy = Requirements::for_turn("m1", text, "workspace", false).unwrap();
    assert_eq!(policy.passages.len(), 3);
    assert_eq!(
        policy.passages[0].text,
        "\u{1f4ce} Check `a;b.md` and total 2.3."
    );
    assert!(policy.complete_originals());
    for p in policy.passages {
        assert_eq!(
            text.chars()
                .skip(p.start)
                .take(p.end - p.start)
                .collect::<String>(),
            p.text
        );
    }
}

#[test]
fn a_missing_clause_is_not_hidden_by_success_of_a_different_check() {
    let mut policy =
        Requirements::for_turn("m1", "First request. Second request.", "workspace", true).unwrap();
    policy.passages.remove(0);
    assert!(!policy.complete_originals());
}

#[test]
fn preserving_both_originals_does_not_merge_identical_follow_up_text() {
    let mut policy = Requirements::for_turn("m1", "Record.", "workspace", true).unwrap();
    policy.extend_turn("m2", "Record.", true).unwrap();
    assert!(policy.complete_originals());
    assert_ne!(
        policy.passages[0].criterion_id(),
        policy.passages[1].criterion_id()
    );
}

#[test]
fn goal_data_contracts_are_idempotent_when_recovered() {
    let mut policy = Requirements::for_turn(
        "m1",
        "Build a transactional ledger in SQLite.",
        "workspace",
        true,
    )
    .unwrap();
    policy.protect(Strategy::Goal, false).unwrap();
    let original = json!(policy);
    policy.protect(Strategy::Goal, false).unwrap();
    assert_eq!(json!(policy), original);
    assert!(policy.requires_independent);
    assert_eq!(policy.coverage.len(), 6);
    assert!(
        policy
            .coverage
            .iter()
            .any(|p| p.id == "independent_composition")
    );
    assert!(
        policy
            .criteria
            .iter()
            .any(|p| p.kind == Kind::DataSemantics)
    );
}

#[test]
fn a_read_only_source_request_does_not_inherit_application_tests_from_keywords() {
    let mut policy = Requirements::for_turn(
        "m1",
        "Explain the SQLite migration notes.",
        "workspace",
        false,
    )
    .unwrap();
    policy.protect(Strategy::Goal, false).unwrap();
    assert!(policy.requires_independent);
    assert!(!policy.requires_process && policy.coverage.is_empty());
}

#[test]
fn changed_report_must_not_be_exported_with_the_previous_version() {
    let (plan, facts, candidate) = source();
    let mut result = assess(&plan, &facts, candidate).unwrap();
    let version = result.version.clone();
    result.items[0].evidence = "altered".into();
    assert_eq!(result.markdown(&plan, &version), Err(Error::Version));
}

#[test]
fn raw_agent_html_and_links_are_rendered_as_literal_observations() {
    let (plan, facts, mut candidate) = source();
    candidate["finding"] = json!("<b>review</b>\n\n[link](https://example.invalid)");
    let result = assess(&plan, &facts, candidate).unwrap();
    let markdown = result.markdown(&plan, &result.version).unwrap();
    assert!(markdown.contains("\n    <b>review</b>"));
    assert!(markdown.contains("\n    [link]("));
    assert!(markdown.contains("README.md:2-3"));
    assert!(!markdown.contains("\n[link]("));
}

#[test]
fn stale_evidence_blocks_export_even_when_the_version_matches() {
    let (mut plan, facts, candidate) = execution();
    plan.readable.remove(TEST);
    let report = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(report.markdown(&plan, &report.version), Err(Error::Version));
}

#[test]
fn intent_inspecting_an_absolute_path_does_not_request_a_process() {
    for text in [
        r#"Inspect the Blue release note in "C:\Temp\zeek-load-x\run\projects\Blue-01\project"."#,
        r#"Inspect the note under "D:\Team files\build\test-app"."#,
        "Inspect the note in /home/project/benchmark/README.md",
        "Check the specifications in ../deploy/overview.md",
        r"Review the notes in \\fileserver\team\execute\notes.",
    ] {
        assert!(!Requirements::requests_execution(text), "{text}");
        assert!(Requirements::requests_evidence(text), "{text}");
    }
}

#[test]
fn intent_a_directory_named_read_only_cannot_waive_an_execution_requirement() {
    assert!(Requirements::requests_execution(
        r#"Implement the new feature in "C:\projects\read-only\tools"."#
    ));
}

#[test]
fn intent_explicit_instructions_remain_authoritative_next_to_paths() {
    for text in [
        "Inspect /home/team/data and run the tests.",
        r#"Read the document "C:\Workspace\test\notes.txt", then execute the sample."#,
        r#"Please run "C:\tools\verify.exe"."#,
        "Build/test both products.",
        r"Use .\docs\README.md; run all checks.",
    ] {
        assert!(Requirements::requests_execution(text), "{text}");
    }
}
