use super::*;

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
