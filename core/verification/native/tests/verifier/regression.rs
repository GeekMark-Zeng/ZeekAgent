use super::*;

#[test]
fn a_new_executable_unit_cannot_self_certify_even_with_an_existing_unrelated_file() {
    let (mut plan, facts, candidate) = execution();
    plan.changed_paths.insert(ENTRY.into());
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Independent)
    );
}

#[test]
fn edits_of_sensitive_files_always_require_an_independent_observer() {
    for path in [
        "auth/config.ini",
        "storage/migrations/tables.sql",
        "app/credentials.json",
        "data/archive.sqlite3",
        "package.json",
        "docs/SKILL.md",
        ".github/release.yml",
    ] {
        let (mut plan, _, _) = execution();
        plan.changed_paths.insert(path.to_owned());
        plan.previous_versions
            .insert(path.to_owned(), bytes_digest(b"before"));
        plan.snapshot
            .manifest
            .files
            .insert(path.to_owned(), FileVersion::new(b"after", false));
        assert!(plan.independent_required(), "{path}");
    }
}

#[test]
fn a_rewritten_test_needs_a_bound_explanation_even_with_an_independent_passing_receipt() {
    let (mut plan, mut facts, report) = execution();
    plan.changed_paths.insert(TEST.into());
    plan.previous_versions
        .insert(TEST.into(), bytes_digest(b"old suite"));
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    assert_ne!(
        assess(&plan, &facts, report).unwrap().status,
        Status::Passed
    );
}

fn review_revision(changed: &str) -> (Plan, Facts, Value) {
    let (mut plan, mut facts, mut candidate) = execution();
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    plan.changed_paths.insert(changed.into());
    plan.previous_versions
        .insert(changed.into(), bytes_digest(b"old suite"));
    candidate["affected_paths"] = json!([changed]);
    candidate["acceptance_items"][0]["obligation_id"] = json!(plan.regression_obligations()[0].id);
    (plan, facts, candidate)
}

#[test]
fn a_deleted_test_can_only_be_replaced_by_a_current_executed_method() {
    let removed = "retired/tests/money.ts";
    let (plan, facts, candidate) = review_revision(removed);
    let result = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(result.status, Status::Passed, "{:?}", result.reasons());
    let markdown = result.markdown(&plan, &result.version).unwrap();
    let binding = &plan.regression_obligations()[0];
    assert!(
        markdown.contains(removed)
            && markdown.contains(binding.before)
            && markdown.contains(&binding.id)
            && markdown.contains("deleted")
            && markdown.contains(TEST)
            && markdown.contains(METHOD)
    );
}

#[test]
fn a_removed_path_cannot_be_reused_as_a_test_input() {
    let removed = "test_missing.py";
    let (plan, facts, mut candidate) = review_revision(removed);
    candidate["dependency_paths"] = json!([TEST, ENTRY, removed]);
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Permission)
    );
}

#[test]
fn a_rewritten_test_cannot_use_an_obligation_from_a_different_before_image() {
    let (mut plan, facts, candidate) = review_revision(TEST);
    let original = assess(&plan, &facts, candidate.clone()).unwrap();
    plan.previous_versions
        .insert(TEST.into(), bytes_digest(b"another previous suite"));
    let changed = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(original.status, Status::Passed);
    assert!(changed.reasons().contains(&Issue::Regression));
    assert_ne!(original.evidence_version, changed.evidence_version);
}

#[test]
fn each_test_change_requires_exactly_one_current_binding() {
    let (plan, facts, mut candidate) = review_revision(TEST);
    let second = candidate["acceptance_items"][0].clone();
    candidate["acceptance_items"]
        .as_array_mut()
        .unwrap()
        .push(second);
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Regression)
    );
}

#[test]
fn a_replacement_test_in_the_tree_but_outside_the_execution_cannot_count() {
    let (mut plan, mut facts, mut candidate) = review_revision(TEST);
    let path = "extra.spec.ts";
    plan.readable.insert(path.into());
    plan.snapshot
        .manifest
        .files
        .insert(path.into(), FileVersion::new(TEXT.as_bytes(), false));
    facts.sources.insert(path.into(), TEXT.into());
    for entry in &mut facts.reads {
        entry.path = path.into();
    }
    candidate["dependency_paths"] = json!([TEST, ENTRY, path]);
    candidate["acceptance_items"][0]["dependency_paths"] = json!([TEST, ENTRY, path]);
    let result = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(result.items[0].issues, [Issue::Regression].into());
    assert_eq!(result.status, Status::Blocked);
}

#[test]
fn editing_an_existing_unit_with_additive_tests_does_not_require_replacement_coverage() {
    let (mut plan, facts, candidate) = execution();
    plan.changed_paths.extend([ENTRY.into(), TEST.into()]);
    plan.previous_versions
        .insert(ENTRY.into(), bytes_digest(b"previous code"));
    assert!(plan.regression_obligations().is_empty());
    assert_eq!(
        assess(&plan, &facts, candidate).unwrap().status,
        Status::Passed
    );
}

#[test]
fn a_digest_outside_the_change_set_never_creates_an_obligation() {
    let (mut plan, _, _) = execution();
    plan.previous_versions
        .insert(TEST.into(), bytes_digest(b"previous code"));
    assert!(plan.validate().is_err());
}
