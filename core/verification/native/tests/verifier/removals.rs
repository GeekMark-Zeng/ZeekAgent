use super::*;

const OLD: &str = "obsolete.py";

fn retiring() -> (Plan, Facts, Value) {
    let (mut plan, mut facts, mut proposal) = execution();
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    plan.changed_paths.insert(OLD.into());
    plan.previous_versions
        .insert(OLD.into(), bytes_digest(b"previous implementation"));
    let request = "Retire obsolete.py and verify that the replacement still saves.";
    let passage = &mut plan.passages[0];
    passage.text = request.into();
    passage.end = request.chars().count();
    plan.original
        .insert(passage.input_id.clone(), request.into());
    let id = passage.criterion_id();
    plan.criteria[0].id = id.clone();
    plan.criteria[0].requirement = request.into();
    let item = &mut proposal["acceptance_items"][0];
    item["criterion_id"] = json!(id);
    item["requirement"] = json!(request);
    item["evidence"] = json!("The current order module still saves after removal.");
    item["removed_paths"] = json!([OLD]);
    proposal["affected_paths"] = json!([OLD]);
    (plan, facts, proposal)
}

fn blocked(plan: &Plan, facts: &Facts, proposal: Value) {
    assert!(!assess(plan, facts, proposal).is_ok_and(|r| r.status == Status::Passed));
}

#[test]
fn a_reviewed_removal_is_bound_to_the_original_and_the_executed_replacement() {
    let (plan, facts, proposal) = retiring();
    let passed = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(passed.status, Status::Passed, "{:?}", passed.reasons());
    let markdown = passed.markdown(&plan, &passed.version).unwrap();
    assert!(markdown.contains(OLD) && markdown.contains(&plan.previous_versions[OLD]));
    assert!(markdown.contains(ENTRY) && markdown.contains(METHOD));
}

#[test]
fn listing_a_deleted_path_is_not_a_review_of_its_replacement() {
    let (plan, facts, mut proposal) = retiring();
    proposal["acceptance_items"][0]
        .as_object_mut()
        .unwrap()
        .remove("removed_paths");
    blocked(&plan, &facts, proposal);
}

#[test]
fn a_removal_still_requires_the_reported_affected_path() {
    let (plan, facts, mut proposal) = retiring();
    proposal["affected_paths"] = json!([]);
    blocked(&plan, &facts, proposal);
}

#[test]
fn a_removed_file_is_never_a_current_process_dependency() {
    let (plan, facts, mut proposal) = retiring();
    proposal["dependency_paths"] = json!([ENTRY, TEST, OLD]);
    blocked(&plan, &facts, proposal);
}

#[test]
fn a_removal_without_a_recorded_preimage_is_not_an_authorized_change() {
    let (mut plan, facts, proposal) = retiring();
    plan.previous_versions.clear();
    blocked(&plan, &facts, proposal);
}

#[test]
fn a_file_still_present_cannot_be_certified_as_removed() {
    let (mut plan, facts, proposal) = retiring();
    plan.snapshot
        .manifest
        .files
        .insert(OLD.into(), FileVersion::new(b"recreated", false));
    plan.readable.insert(OLD.into());
    blocked(&plan, &facts, proposal);
}

#[test]
fn a_developer_cannot_approve_a_removal_using_its_own_execution() {
    let (mut plan, facts, proposal) = retiring();
    plan.observer = plan.developer.clone();
    blocked(&plan, &facts, proposal);
}

#[test]
fn a_removed_test_cannot_use_the_ordinary_removal_path() {
    let (mut plan, facts, mut proposal) = retiring();
    let test = "test_obsolete.py";
    plan.changed_paths = [test.into()].into();
    plan.previous_versions = [(test.into(), bytes_digest(b"old suite"))].into();
    proposal["affected_paths"] = json!([test]);
    proposal["acceptance_items"][0]["removed_paths"] = json!([test]);
    blocked(&plan, &facts, proposal);
}

#[test]
fn a_project_check_cannot_replace_an_original_instruction_for_a_deletion() {
    let (mut plan, facts, mut proposal) = retiring();
    let mut extra = plan.passages[0].clone();
    extra.input_id = "project-check/health".into();
    extra.text = "Run the current health checks.".into();
    extra.end = extra.text.chars().count();
    extra.work_item_id = None;
    plan.original
        .insert(extra.input_id.clone(), extra.text.clone());
    let mut check = proposal["acceptance_items"][0].clone();
    check["criterion_id"] = json!(extra.criterion_id());
    check["requirement"] = json!(extra.text);
    plan.passages.push(extra);
    proposal["acceptance_items"][0]
        .as_object_mut()
        .unwrap()
        .remove("removed_paths");
    proposal["acceptance_items"]
        .as_array_mut()
        .unwrap()
        .push(check);
    blocked(&plan, &facts, proposal);
}

#[test]
fn removal_of_redundant_documentation_requires_a_verified_current_quotation() {
    let (mut plan, mut facts, mut proposal) = source();
    let path = "previous.md";
    review(&mut plan, &mut facts, Role::Reviewer);
    let instruction = "Remove previous.md, then confirm the current booking policy in README.md.";
    plan.passages[0].text = instruction.into();
    plan.passages[0].end = instruction.chars().count();
    plan.original.insert("message".into(), instruction.into());
    plan.changed_paths.insert(path.into());
    plan.previous_versions
        .insert(path.into(), bytes_digest(b"old note"));
    proposal["removed_paths"] = json!([path]);
    let verified = assess(&plan, &facts, proposal.clone()).unwrap();
    assert_eq!(verified.status, Status::Passed, "{:?}", verified.reasons());
    assert_eq!(verified.original_report["affected_paths"], json!([path]));
    facts.reads.clear();
    blocked(&plan, &facts, proposal);
}

#[test]
fn too_many_test_obligations_prevent_a_futile_review_without_truncating_the_plan() {
    let (mut plan, mut facts, proposal) = execution();
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    for i in 0..65 {
        let path = format!("tests/case{i}.py");
        plan.changed_paths.insert(path.clone());
        plan.previous_versions
            .insert(path, bytes_digest(b"old test"));
    }
    assert_eq!(plan.regression_obligations().len(), 65);
    let assessment = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(assessment.status, Status::Blocked);
    let decision = decide_review(&plan, &assessment, &ReviewHistory::default());
    assert_eq!(decision.next, Next::Preserve);
    assert!(
        assessment
            .markdown(&plan, &assessment.version)
            .unwrap()
            .contains("64")
    );
}

#[test]
fn more_deletions_than_affected_paths_stop_even_when_the_test_limit_is_not_reached() {
    let (mut plan, mut facts, proposal) = execution();
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    for i in 0..257 {
        let path = format!("src/old_{i}.py");
        plan.changed_paths.insert(path.clone());
        plan.previous_versions
            .insert(path, bytes_digest(b"retired code"));
    }
    let assessment = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(assessment.status, Status::Blocked);
    assert_eq!(
        decide_review(&plan, &assessment, &ReviewHistory::default()).next,
        Next::Preserve
    );
    assert!(
        assessment
            .markdown(&plan, &assessment.version)
            .unwrap()
            .contains("256")
    );
}

#[test]
fn the_largest_representable_combination_still_requests_missing_observations() {
    let (mut plan, mut facts, proposal) = execution();
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    for i in 0..256 {
        let directory = if i < 64 { "tests" } else { "src" };
        let path = format!("{directory}/old_{i}.py");
        plan.changed_paths.insert(path.clone());
        plan.previous_versions
            .insert(path, bytes_digest(b"retired source"));
    }
    let assessment = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(
        decide_review(&plan, &assessment, &ReviewHistory::default()).next,
        Next::CollectReferences
    );
}
