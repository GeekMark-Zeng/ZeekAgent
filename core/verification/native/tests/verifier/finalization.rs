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
