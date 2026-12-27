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
    let coverage = Coverage {
        id: "independent_composition".into(),
        requirement: "Calculate the expected state independently.".into(),
        browser_required: false,
        inspection_allowed: false,
    };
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
