use super::*;

#[test]
fn the_catalog_and_gate_agree_on_the_semantic_boundary_minimum() {
    let (mut plan, facts, submitted) = execution();
    plan.criteria[0].kind = Kind::DataSemantics;
    let key = plan.criteria[0].id.clone();
    let review = assess(&plan, &facts, submitted).unwrap();
    assert_eq!(plan.assertion_minima().get(key.as_str()), Some(&2));
    assert!(review.items[0].issues.contains(&Issue::Duplicate));
    plan.criteria[0].kind = Kind::Behavior;
    assert!(!plan.assertion_minima().contains_key(key.as_str()));
}

#[test]
fn a_review_can_bind_the_exact_frozen_requirement_by_its_unique_id() {
    let (plan, facts, original) = execution();
    let mut short = original.clone();
    short["acceptance_items"][0]
        .as_object_mut()
        .unwrap()
        .remove("requirement");
    assert!(jsonschema::is_valid(
        &submission_schema(false, true),
        &short
    ));
    assert!(assess_explicit(&plan, &facts, short.clone()).is_err());
    let restored = assess(&plan, &facts, short).unwrap();
    assert_eq!(restored.original_report, original);
    assert_eq!(
        restored.version,
        assess_explicit(&plan, &facts, original).unwrap().version
    );
}

#[test]
fn missing_or_ambiguous_requirement_ids_never_supply_an_original() {
    let (plan, facts, mut short) = execution();
    short["acceptance_items"][0]
        .as_object_mut()
        .unwrap()
        .remove("requirement");
    for bad in [json!(null), json!("criterion:unknown")] {
        short["acceptance_items"][0]["criterion_id"] = bad;
        assert!(assess(&plan, &facts, short.clone()).is_err());
    }
    short["acceptance_items"][0]["criterion_id"] = json!(plan.criteria[0].id);
    short["acceptance_items"][0]["coverage_id"] = json!("failure_recovery");
    assert!(assess(&plan, &facts, short).is_err());
}

#[test]
fn citation_catalog_distinguishes_a_method_without_cli_launches_from_restart_proof() {
    let (plan, facts, _) = execution();
    let available = AssertionCatalog::observe(&plan, &facts, true).available();
    let row = &available[0];
    let key = row["assertion_refs"]
        .as_object()
        .unwrap()
        .keys()
        .next()
        .unwrap();
    assert_eq!(row["verified_cli_launches"][key], json!(0));
}

#[test]
fn citation_a_unique_named_check_supplies_its_own_source_path() {
    let (plan, facts, original) = execution();
    let mut short = original.clone();
    short["acceptance_items"][0]["scenario"]["assertions"][0] =
        json!({"process_id":"p1","test_name":METHOD});
    let outcome = assess(&plan, &facts, short).unwrap();
    assert_eq!(outcome.status, Status::Passed);
    assert_eq!(outcome.original_report, original);
}

fn abbreviated(plan: &Plan, facts: &Facts, mut report: Value) -> Value {
    let available = AssertionCatalog::observe(plan, facts, true).available();
    let refs = available[0]["assertion_refs"].as_object().unwrap();
    assert_eq!(refs.len(), 1);
    let key = refs.keys().next().unwrap();
    assert!(key.starts_with('E') && key.len() == 13);
    report.as_object_mut().unwrap().remove("process_ids");
    let row = &mut report["acceptance_items"][0];
    row.as_object_mut().unwrap().remove("process_ids");
    row["scenario"]["assertions"] = json!([key]);
    report
}

#[test]
fn citation_short_keys_produce_the_same_signed_document_as_exact_witnesses() {
    let (plan, facts, report) = execution();
    let short = abbreviated(&plan, &facts, report.clone());
    let expected = assess_explicit(&plan, &facts, report).unwrap();
    let observed = assess(&plan, &facts, short).unwrap();
    assert_eq!(observed.version, expected.version);
    assert_eq!(observed.original_report, expected.original_report);
}

#[test]
fn citation_mode_can_be_disabled_without_losing_the_full_report_contract() {
    let (plan, facts, report) = execution();
    let short = abbreviated(&plan, &facts, report.clone());
    let full = AssertionCatalog::observe(&plan, &facts, false).available();
    assert!(full[0].get("assertion_refs").is_none());
    assert!(assess_explicit(&plan, &facts, short).is_err());
    assert_eq!(
        assess_explicit(&plan, &facts, report).unwrap().status,
        Status::Passed
    );
}

#[test]
fn citation_an_explicit_empty_process_list_cannot_be_filled() {
    let (plan, facts, report) = execution();
    let mut short = abbreviated(&plan, &facts, report);
    short["acceptance_items"][0]["process_ids"] = json!([]);
    assert!(assess(&plan, &facts, short).is_err());
}

#[test]
fn citation_a_revoked_process_is_neither_offered_nor_resolved() {
    let (plan, mut facts, report) = execution();
    let short = abbreviated(&plan, &facts, report);
    facts.authorized.clear();
    assert_eq!(
        AssertionCatalog::observe(&plan, &facts, true).available(),
        json!([])
    );
    assert!(assess(&plan, &facts, short).is_err());
}

#[test]
fn citation_code_cannot_be_transferred_to_a_different_snapshot() {
    let (plan, mut facts, report) = execution();
    let short = abbreviated(&plan, &facts, report);
    facts.processes[0].before_snapshot_id = "other".into();
    facts.processes[0].after_snapshot_id = "other".into();
    facts
        .action_digests
        .insert("op1".into(), facts.processes[0].action_digest());
    assert!(assess(&plan, &facts, short).is_err());
}

#[test]
fn citation_a_later_failure_removes_an_old_success_from_discovery() {
    let (plan, mut facts, report) = execution();
    let short = abbreviated(&plan, &facts, report);
    let mut failure = facts.processes[0].clone();
    failure.sequence += 1;
    failure.process_id = "later".into();
    failure.operation_id = "failure".into();
    failure.exit_code = Some(1);
    facts.processes.push(failure);
    assert_eq!(
        AssertionCatalog::observe(&plan, &facts, true).available(),
        json!([])
    );
    assert!(assess(&plan, &facts, short).is_err());
}

#[test]
fn citation_matching_method_names_do_not_choose_between_two_receipts() {
    let (plan, mut facts, mut report) = execution();
    let mut other = facts.processes[0].clone();
    other.sequence += 1;
    other.process_id = "p2".into();
    other.operation_id = "op2".into();
    facts
        .action_digests
        .insert(other.operation_id.clone(), other.action_digest());
    facts.authorized.insert(other.operation_id.clone());
    facts.processes.push(other);
    assert_eq!(
        AssertionCatalog::observe(&plan, &facts, true)
            .available()
            .as_array()
            .unwrap()
            .len(),
        2
    );
    report["process_ids"] = json!(["p1", "p2"]);
    let row = &mut report["acceptance_items"][0];
    row["process_ids"] = json!(["p1", "p2"]);
    row["scenario"]["assertions"] = json!([{"test_name":METHOD}]);
    assert!(assess(&plan, &facts, report).is_err());
}

#[test]
fn citation_tool_schema_accepts_the_short_form_before_durable_validation() {
    let (plan, facts, report) = execution();
    let proposed = abbreviated(&plan, &facts, report);
    let schema = submission_schema(false, true);
    assert!(jsonschema::is_valid(&schema, &proposed));
    assert!(assess(&plan, &facts, proposed).unwrap().matches(&plan));
}

#[test]
fn citation_generation_changes_invalidate_short_references() {
    let (mut plan, mut facts, report) = execution();
    let old = abbreviated(&plan, &facts, report.clone());
    assert_eq!(
        assess(&plan, &facts, old.clone()).unwrap().status,
        Status::Passed
    );
    plan.scope.generation += 1;
    for read in &mut facts.reads {
        read.scope = plan.scope.clone();
    }
    for process in &mut facts.processes {
        process.scope = plan.scope.clone();
        facts
            .action_digests
            .insert(process.operation_id.clone(), process.action_digest());
    }
    let fresh = abbreviated(&plan, &facts, report);
    assert_eq!(assess(&plan, &facts, fresh).unwrap().status, Status::Passed);
    assert!(!assess(&plan, &facts, old).is_ok_and(|decision| decision.status == Status::Passed));
}

#[test]
fn citation_inactive_nullable_fields_do_not_hide_an_exact_test_reference() {
    let (plan, facts, mut full) = execution();
    full["acceptance_items"][0]["scenario"]["assertions"][0]["browser_step"] = Value::Null;
    let expected = assess_explicit(&plan, &facts, full.clone()).unwrap();
    assert_eq!(expected.status, Status::Passed);
    full.as_object_mut().unwrap().remove("process_ids");
    full["acceptance_items"][0]
        .as_object_mut()
        .unwrap()
        .remove("process_ids");
    assert!(jsonschema::is_valid(&submission_schema(false, true), &full));
    let actual = assess(&plan, &facts, full).unwrap();
    assert_eq!(actual.status, Status::Passed);
    assert_eq!(actual.original_report, expected.original_report);
}

#[test]
fn citation_missing_top_level_ids_preserve_explicit_supporting_processes() {
    let (plan, mut facts, mut full) = execution();
    let mut other = facts.processes[0].clone();
    other.sequence += 1;
    other.operation_id = "op2".into();
    other.process_id = "p2".into();
    facts
        .action_digests
        .insert(other.operation_id.clone(), other.action_digest());
    facts.authorized.insert(other.operation_id.clone());
    facts.processes.push(other);
    full["process_ids"] = json!(["p1", "p2"]);
    full["acceptance_items"][0]["process_ids"] = full["process_ids"].clone();
    let expected = assess_explicit(&plan, &facts, full.clone()).unwrap();
    assert_eq!(expected.status, Status::Passed);
    let mut short = abbreviated(&plan, &facts, full);
    short["acceptance_items"][0]["process_ids"] = json!(["p1", "p2"]);
    assert!(jsonschema::is_valid(
        &submission_schema(false, true),
        &short
    ));
    let actual = assess(&plan, &facts, short).unwrap();
    assert_eq!(actual.status, Status::Passed);
    assert_eq!(actual.original_report, expected.original_report);
}
