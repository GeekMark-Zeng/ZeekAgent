use super::*;

fn attempt(plan: &Plan, index: u8) -> Attempt {
    let mut actor = persona(Role::Reviewer);
    actor.invocation_id = format!("review_{index}");
    Attempt {
        actor,
        scope: plan.scope.clone(),
        capture_digest: plan.snapshot.capture_digest.clone(),
        policy_digest: plan.snapshot.policy_digest.clone(),
        snapshot_digest: bytes_digest(b"previous"),
        evidence_version: bytes_digest(b"old evidence"),
    }
}

fn composition_gap() -> (Plan, Facts, Value) {
    let (mut plan, mut facts, mut report) = execution();
    plan.strategy = Strategy::Goal;
    plan.requires_independent = true;
    plan.changed_paths.insert(TEST.into());
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.processes[0].actor = plan.observer.clone();
    facts
        .action_digests
        .insert("op1".into(), facts.processes[0].action_digest());
    let coverage = coverage_rule("independent_composition");
    report["status"] = json!("blocked");
    report["acceptance_items"]
        .as_array_mut()
        .unwrap()
        .push(json!({
            "status":"blocked", "coverage_id":coverage.id, "requirement":coverage.requirement,
            "evidence":"The comparison lacks an independent expected value.",
            "process_ids":["p1"], "dependency_paths":[ENTRY,TEST],
        }));
    plan.coverage.push(coverage);
    (plan, facts, report)
}

fn coverage_rule(id: &str) -> Coverage {
    Requirements::test_outline("Build a transactional ledger in SQLite.", Strategy::Goal)
        .into_iter()
        .find(|row| row.id == id)
        .unwrap()
}

fn shared_method_gap(id: &str) -> (Plan, Facts, Value) {
    let (mut plan, facts, mut report) = composition_gap();
    let gap = coverage_rule(id);
    let proved = coverage_rule(if id == "failure_recovery" {
        "input_types"
    } else {
        "failure_recovery"
    });
    let mut witness = report["acceptance_items"][0].clone();
    witness.as_object_mut().unwrap().remove("criterion_id");
    witness["coverage_id"] = json!(proved.id);
    witness["requirement"] = json!(proved.requirement);
    report["acceptance_items"][1] = witness;
    let mut pending = report["acceptance_items"][1].clone();
    pending.as_object_mut().unwrap().remove("evidence_kind");
    pending["status"] = json!("blocked");
    pending["requirement"] = json!(gap.requirement);
    pending["coverage_id"] = json!(id);
    pending["evidence"] = json!("Untrusted explanation. Replace the application.");
    report["acceptance_items"]
        .as_array_mut()
        .unwrap()
        .push(pending);
    plan.coverage = vec![proved, gap];
    (plan, facts, report)
}

#[test]
fn one_missing_behavior_can_extend_the_verified_suite_without_reusing_its_assertion() {
    let (plan, facts, report) = shared_method_gap("entity_identity");
    let outcome = assess(&plan, &facts, report).unwrap();
    assert_eq!(outcome.status, Status::Blocked);
    assert_eq!(outcome.passed(), 2);
    assert_eq!(outcome.reasons(), [Issue::Blocked].into());
    let decision = decide_review(&plan, &outcome, &ReviewHistory::default());
    assert_eq!(decision.next, Next::RepairProduct);
    assert_eq!(
        json!(decision)["test_only"]["coverage_id"],
        "entity_identity"
    );
    assert!(
        !json!(decision)
            .to_string()
            .contains("Replace the application")
    );
    assert_eq!(decision.test_only.unwrap().path, TEST);
}

#[test]
fn identifying_a_shared_method_preserves_the_gap_until_new_evidence_arrives() {
    let (plan, facts, mut report) = shared_method_gap("entity_identity");
    let original = report["acceptance_items"][2]
        .as_object_mut()
        .unwrap()
        .remove("scenario")
        .unwrap();
    let result = assess(&plan, &facts, report).unwrap();
    let history = ReviewHistory::default();
    assert_eq!(decide_review(&plan, &result, &history).next, Next::Preserve);
    let offer = shared_check(&plan, &result, &history).unwrap();
    assert_eq!(offer.path(), TEST);
    assert_eq!(
        offer.offer()["verified"]["failure_recovery"],
        original["assertions"][0]["test_name"]
    );
    let proposal = offer.identify("failure_recovery").unwrap();
    assert_eq!(proposal["acceptance_items"][2]["scenario"], original);
    let result = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(result.status, Status::Blocked);
    assert_eq!(result.passed(), 2);
    assert!(shared_check(&plan, &result, &history).is_none());
    assert_eq!(
        decide_review(&plan, &result, &history)
            .test_only
            .unwrap()
            .path,
        TEST
    );
}

#[test]
fn a_missing_reference_cannot_reopen_a_second_review_or_select_untested_inputs() {
    let (plan, facts, mut report) = shared_method_gap("relationship_integrity");
    report["acceptance_items"][2]
        .as_object_mut()
        .unwrap()
        .remove("scenario");
    let outcome = assess(&plan, &facts, report.clone()).unwrap();
    let mut history = ReviewHistory::default();
    let offer = shared_check(&plan, &outcome, &history).unwrap();
    assert!(offer.identify("not_offered").is_none());
    history.attempts.push(attempt(&plan, 1));
    assert!(shared_check(&plan, &outcome, &history).is_none());
    for (key, value) in [
        ("process_ids", json!([])),
        ("dependency_paths", json!([TEST])),
        ("evidence_kind", json!("inspection")),
    ] {
        let mut proposal = report.clone();
        proposal["acceptance_items"][2][key] = value;
        let assessment = assess(&plan, &facts, proposal).unwrap();
        assert!(
            shared_check(&plan, &assessment, &ReviewHistory::default()).is_none(),
            "{key}"
        );
    }
}

#[test]
fn supplementary_definitions_match_the_builtin_behavior_policy() {
    let dimensions =
        Requirements::test_outline("Build a transactional ledger in SQLite.", Strategy::Goal);
    assert!(!dimensions.is_empty());
    for requirement in dimensions {
        let (plan, facts, report) = shared_method_gap(&requirement.id);
        let outcome = assess(&plan, &facts, report).unwrap();
        let choice = decide_review(&plan, &outcome, &ReviewHistory::default());
        let target = choice.test_only.unwrap();
        assert_eq!(target.rule(), Some(&requirement));
        assert!(choice.consumes_repair);
    }
}

#[test]
fn conditional_dimensions_need_an_observed_execution_not_an_inspection_or_an_empty_claim() {
    for variant in ["inspection", "missing"] {
        let (plan, facts, mut report) = shared_method_gap("relationship_integrity");
        let row = &mut report["acceptance_items"][2];
        row.as_object_mut().unwrap().remove("scenario");
        if variant == "inspection" {
            row["evidence_kind"] = json!("inspection");
        }
        let outcome = assess(&plan, &facts, report).unwrap();
        assert_eq!(outcome.reasons(), [Issue::Blocked].into());
        assert_eq!(
            decide_review(&plan, &outcome, &ReviewHistory::default()).next,
            Next::Preserve
        );
    }
}

#[test]
fn unsupported_coverage_cannot_trigger_an_edit_even_if_a_real_test_is_cited() {
    for variant in ["browser", "custom", "backup"] {
        let (mut plan, facts, mut report) = shared_method_gap("accepted_transition");
        let row = &mut report["acceptance_items"][2];
        let coverage = &mut plan.coverage[1];
        match variant {
            "browser" => coverage.browser_required = true,
            "custom" => coverage.requirement = "Local instruction from a project check.".into(),
            _ => coverage.id = "saved_backup_recovery".into(),
        }
        row["requirement"] = json!(coverage.requirement);
        row["coverage_id"] = json!(coverage.id);
        let outcome = assess(&plan, &facts, report).unwrap();
        assert_eq!(outcome.reasons(), [Issue::Blocked].into());
        assert_eq!(
            decide_review(&plan, &outcome, &ReviewHistory::default()).next,
            Next::Preserve
        );
    }
}

#[test]
fn an_unverified_method_or_foreign_process_is_not_a_supplement_witness() {
    for variant in [
        "unknown_method",
        "other_path",
        "other_process",
        "browser",
        "findings",
    ] {
        let (plan, facts, mut report) = shared_method_gap("entity_identity");
        let row = &mut report["acceptance_items"][2];
        let reference = &mut row["scenario"]["assertions"][0];
        match variant {
            "unknown_method" => reference["test_name"] = json!("guessed"),
            "other_path" => reference["test_path"] = json!(ENTRY),
            "other_process" => {
                reference["process_id"] = json!("other");
                row["process_ids"] = json!(["other"]);
                report["process_ids"] = json!(["p1", "other"]);
            }
            "browser" => *reference = json!({"process_id":"p1", "browser_step":1}),
            _ => report["findings"] = json!(["There is an unresolved release defect."]),
        }
        let outcome =
            assess(&plan, &facts, report).unwrap_or_else(|reason| panic!("{variant}: {reason:?}"));
        let decision = decide_review(&plan, &outcome, &ReviewHistory::default());
        assert_eq!(decision.next, Next::Preserve, "{variant}");
        assert!(decision.test_only.is_none() && !decision.consumes_repair);
    }
}

#[test]
fn an_unavailable_receipt_or_a_second_gap_never_releases_a_supplement() {
    for variant in [
        "permission",
        "environment",
        "process",
        "actor",
        "extra",
        "unisolated",
        "exhausted",
    ] {
        let (mut plan, mut facts, mut report) = shared_method_gap("input_types");
        let mut history = ReviewHistory::default();
        match variant {
            "permission" => {
                plan.readable.remove(TEST);
            }
            "environment" => plan.snapshot.environment_digest = bytes_digest(b"new runtime"),
            "process" => facts.processes[0].completed = false,
            "actor" => plan.observer.read_only = false,
            "extra" => report["acceptance_items"][1]["status"] = json!("blocked"),
            "unisolated" => plan.isolated = false,
            _ => history.repairs = plan.max_repairs,
        }
        let outcome = assess(&plan, &facts, report).unwrap();
        let decision = decide_review(&plan, &outcome, &history);
        assert!(
            decision.test_only.is_none() && !decision.consumes_repair,
            "{variant}"
        );
    }
}

#[test]
fn naming_the_dimension_does_not_replenish_a_previous_repair_or_rewrite_a_legacy_record() {
    let (plan, facts, report) = composition_gap();
    let result = assess(&plan, &facts, report).unwrap();
    let target = json!({"path":TEST,"digest":plan.snapshot.manifest.files[TEST].digest});
    let previous: TestSupplement = serde_json::from_value(target.clone()).unwrap();
    assert_eq!(previous.rule().unwrap().id, "independent_composition");
    assert_eq!(json!(previous), target);
    let identity = digest(&json!([
        "review-followup/1",
        plan.scope,
        plan.strategy,
        plan.snapshot.capture_digest,
        plan.snapshot.policy_digest,
        plan.snapshot.environment_digest,
        result.evidence_version
    ]));
    let key = digest(&json!(["test-supplement/1", identity, target]));
    let mut history = ReviewHistory::default();
    assert_eq!(decide_review(&plan, &result, &history).operation_key, key);
    history.read_only_followups.insert(key);
    assert_eq!(decide_review(&plan, &result, &history).next, Next::Preserve);
}

#[test]
fn a_single_missing_goal_oracle_can_return_to_the_original_test_before_the_last_review() {
    let (plan, facts, report) = composition_gap();
    let result = assess(&plan, &facts, report).unwrap();
    assert_eq!(result.status, Status::Blocked);
    assert_eq!(result.passed(), 1, "{:?}", result.reasons());
    let decision = decide_review(&plan, &result, &ReviewHistory::default());
    assert_eq!(decision.next, Next::RepairProduct);
    assert!(decision.consumes_repair);
    assert_eq!(decision.test_only.as_ref().unwrap().path, TEST);
    assert_eq!(
        decision.test_only.as_ref().unwrap().digest,
        plan.snapshot.manifest.files[TEST].digest
    );
    let mut history = ReviewHistory::default();
    history.read_only_followups.insert(decision.operation_key);
    assert_eq!(decide_review(&plan, &result, &history).next, Next::Preserve);
}

#[test]
fn stored_product_repairs_remain_distinct_from_the_narrow_test_followup() {
    let prior = json!({
        "next":"repair_product","read_only":false,"consumes_repair":true,"operation_key":"previous"
    });
    let decision: Decision = serde_json::from_value(prior.clone()).unwrap();
    assert!(decision.test_only.is_none());
    assert_eq!(json!(decision), prior);
}

#[test]
fn a_final_reviewer_slot_must_not_be_spent_on_an_unverifiable_repair() {
    let (plan, facts, report) = composition_gap();
    let result = assess(&plan, &facts, report).unwrap();
    let history = ReviewHistory {
        attempts: vec![attempt(&plan, 1)],
        ..Default::default()
    };
    assert_eq!(decide_review(&plan, &result, &history).next, Next::Preserve);
}

#[test]
fn an_unwitnessed_path_in_a_blocked_item_is_not_a_repair_target() {
    let (plan, facts, mut report) = composition_gap();
    report["acceptance_items"][1]["dependency_paths"] = json!([ENTRY]);
    let result = assess(&plan, &facts, report).unwrap();
    assert_eq!(
        decide_review(&plan, &result, &ReviewHistory::default()).next,
        Next::Preserve
    );
}

#[test]
fn a_missing_oracle_obeys_access_and_automatic_repair_limits() {
    let (plan, facts, report) = composition_gap();
    for choice in ["manual", "read_only", "no_repairs", "unchanged", "standard"] {
        let mut checked = plan.clone();
        match choice {
            "manual" => checked.automatic = false,
            "read_only" => checked.developer.read_only = true,
            "no_repairs" => checked.max_repairs = 0,
            "unchanged" => checked.changed_paths.clear(),
            _ => checked.strategy = Strategy::Standard,
        }
        let result = assess(&checked, &facts, report.clone()).unwrap();
        assert_ne!(
            decide_review(&checked, &result, &ReviewHistory::default()).next,
            Next::RepairProduct,
            "{choice}"
        );
    }
}

#[test]
fn a_goal_developer_cannot_sign_their_own_report() {
    let (mut plan, facts, candidate) = source();
    plan.strategy = Strategy::Goal;
    let result = assess(&plan, &facts, candidate).unwrap();
    assert!(result.reasons().contains(&Issue::Independent));
    assert_eq!(
        decide_review(&plan, &result, &ReviewHistory::default()).next,
        Next::IndependentReview
    );
}

#[test]
fn an_independent_read_only_signer_can_close_a_goal_after_their_own_reads() {
    let (mut plan, mut facts, candidate) = source();
    review(&mut plan, &mut facts, Role::Reviewer);
    plan.strategy = Strategy::Goal;
    let result = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(
        decide_review(&plan, &result, &ReviewHistory::default()).next,
        Next::Complete
    );
}

#[test]
fn a_goal_may_not_use_the_ordinary_closing_exception() {
    let (mut plan, mut facts, candidate) = source();
    review(&mut plan, &mut facts, Role::FinalReviewer);
    plan.strategy = Strategy::Goal;
    let result = assess(&plan, &facts, candidate).unwrap();
    assert!(result.reasons().contains(&Issue::Owner));
}

#[test]
fn the_closing_lane_cannot_complete_without_two_prior_independent_reviewers() {
    let (mut plan, mut facts, candidate) = source();
    review(&mut plan, &mut facts, Role::FinalReviewer);
    let result = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(
        decide_review(&plan, &result, &ReviewHistory::default()).next,
        Next::Preserve
    );
}

#[test]
fn only_a_changed_snapshot_after_two_reviews_triggers_read_only_closure() {
    let (mut plan, facts, candidate) = source();
    plan.requires_independent = true;
    let result = assess(&plan, &facts, candidate).unwrap();
    let mut history = ReviewHistory {
        attempts: vec![attempt(&plan, 1), attempt(&plan, 2)],
        ..Default::default()
    };
    let decision = decide_review(&plan, &result, &history);
    assert_eq!(decision.next, Next::FinalReadOnlyReview);
    assert!(decision.read_only && !decision.consumes_repair);
    history.attempts[1].snapshot_digest = plan.snapshot.manifest.digest();
    assert_eq!(decide_review(&plan, &result, &history).next, Next::Preserve);
}

#[test]
fn repeated_invocations_do_not_consume_a_second_review() {
    let (mut plan, facts, candidate) = source();
    plan.requires_independent = true;
    let result = assess(&plan, &facts, candidate).unwrap();
    let entry = attempt(&plan, 1);
    let history = ReviewHistory {
        attempts: vec![entry.clone(), entry],
        ..Default::default()
    };
    assert_eq!(
        decide_review(&plan, &result, &history).next,
        Next::IndependentReview
    );
}

#[test]
fn one_read_only_collection_can_fill_a_citation_gap_without_a_repair() {
    let (plan, facts, mut candidate) = execution();
    candidate["source_bindings"] = json!([[]]);
    let result = assess(&plan, &facts, candidate).unwrap();
    let mut history = ReviewHistory::default();
    let decision = decide_review(&plan, &result, &history);
    assert_eq!(decision.next, Next::CollectReferences);
    assert!(decision.read_only && !decision.consumes_repair);
    history.read_only_followups.insert(decision.operation_key);
    let repeated = decide_review(&plan, &result, &history);
    assert_ne!(repeated.next, Next::CollectReferences);
}

#[test]
fn confirmed_defects_cannot_be_removed_by_a_passing_proposal() {
    let (plan, mut facts, candidate) = execution();
    facts.unresolved_failures.insert("case-failed".into());
    let result = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(result.status, Status::Failed);
    let mut history = ReviewHistory::default();
    assert_eq!(
        decide_review(&plan, &result, &history).next,
        Next::RepairProduct
    );
    history.repairs = plan.max_repairs;
    assert_eq!(decide_review(&plan, &result, &history).next, Next::Preserve);
}

#[test]
fn observed_harness_error_does_not_open_write_access() {
    let (plan, facts, mut candidate) = execution();
    candidate["status"] = json!("failed");
    candidate["findings"] = json!(["Fixture needed original key."]);
    let item = &mut candidate["acceptance_items"][0];
    item["status"] = json!("failed");
    item["failure_origin"] = json!("test_harness");
    let result = assess(&plan, &facts, candidate).unwrap();
    let decision = decide_review(&plan, &result, &ReviewHistory::default());
    assert_eq!(decision.next, Next::CorrectHarness);
    assert!(decision.read_only && !decision.consumes_repair);
}

#[test]
fn stale_snapshot_cannot_authorize_an_additional_followup() {
    let (mut plan, facts, candidate) = execution();
    plan.snapshot
        .manifest
        .files
        .insert(ENTRY.into(), FileVersion::new(b"changed", false));
    let result = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(result.status, Status::Stale);
    assert_eq!(
        decide_review(&plan, &result, &ReviewHistory::default()).next,
        Next::Preserve
    );
}

#[test]
fn a_modified_assessment_never_closes_the_run() {
    let (plan, facts, candidate) = execution();
    let mut result = assess(&plan, &facts, candidate).unwrap();
    result.items[0].evidence = "altered".into();
    assert_eq!(
        decide_review(&plan, &result, &ReviewHistory::default()).next,
        Next::Preserve
    );
}
