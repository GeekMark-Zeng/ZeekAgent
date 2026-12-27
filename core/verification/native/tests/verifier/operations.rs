use super::*;

#[test]
fn passed_named_test_binds_execution_and_original_input() {
    let (plan, facts, candidate) = execution();
    let result = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(result.status, Status::Passed);
    assert_eq!(result.items[0].assertions.len(), 1);
    assert_eq!(result.source_bindings[0].observations, [0]);
    assert!(result.matches(&plan));
}

#[test]
fn duplicated_operation_cannot_authorize_two_processes() {
    let (plan, mut facts, candidate) = execution();
    let mut duplicate = facts.processes[0].clone();
    duplicate.process_id = "other".into();
    facts.processes.push(duplicate);
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Receipt)
    );
}

#[test]
fn unidentified_outcome_never_allows_another_automatic_launch() {
    let (plan, mut facts, candidate) = execution();
    facts.processes[0].completed = false;
    facts.processes[0].exit_code = None;
    let result = assess(&plan, &facts, candidate).unwrap();
    assert!(result.reasons().contains(&Issue::Unknown));
    assert_eq!(
        decide_review(&plan, &result, &ReviewHistory::default()).next,
        Next::Preserve
    );
}

#[test]
fn newer_failure_supersedes_the_identical_execution_even_when_timeout_changes() {
    let (plan, mut facts, candidate) = execution();
    let mut newer = facts.processes[0].clone();
    newer.arguments["timeout_seconds"] = json!(120);
    newer.process_id = "p2".into();
    newer.operation_id = "op2".into();
    newer.sequence = 2;
    newer.exit_code = Some(1);
    facts.processes.push(newer);
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Execution)
    );
}

#[test]
fn declaration_of_closed_inputs_cannot_be_omitted() {
    let (plan, mut facts, candidate) = execution();
    let p = &mut facts.processes[0];
    p.arguments.as_object_mut().unwrap().remove("input_paths");
    facts
        .action_digests
        .insert(p.operation_id.clone(), p.action_digest());
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Inputs)
    );
}

#[test]
fn receipt_for_another_generation_is_never_admitted() {
    let (mut plan, facts, candidate) = execution();
    plan.scope.generation += 1;
    let result = assess(&plan, &facts, candidate).unwrap();
    assert!(result.reasons().contains(&Issue::Owner));
    assert_eq!(result.status, Status::Stale);
}

#[test]
fn authority_revocation_is_observed_on_reassessment() {
    let (plan, mut facts, candidate) = execution();
    facts.authorized.remove("op1");
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Permission)
    );
}

#[test]
fn proof_of_read_access_must_cover_the_whole_declared_subtree() {
    let (mut plan, facts, candidate) = execution();
    plan.readable.remove(TEST);
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Permission)
    );
}

#[test]
fn updating_the_source_invalidates_old_assertions() {
    let (mut plan, facts, candidate) = execution();
    plan.snapshot
        .manifest
        .files
        .insert(ENTRY.into(), FileVersion::new(b"console.log(2);", false));
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Inputs)
    );
}

#[test]
fn unchanged_closed_view_survives_unrelated_file_change() {
    let (mut plan, facts, candidate) = execution();
    plan.snapshot
        .manifest
        .files
        .insert(README.into(), FileVersion::new(b"updated", false));
    assert_eq!(
        assess(&plan, &facts, candidate).unwrap().status,
        Status::Passed
    );
}

#[test]
fn current_changed_file_still_requires_its_own_evidence() {
    let (mut plan, facts, candidate) = execution();
    plan.changed_paths.insert(README.into());
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::UncoveredChange)
    );
}

#[test]
fn unrelated_unknown_effect_preserves_the_current_checkpoint() {
    let (plan, mut facts, candidate) = execution();
    let mut unknown = facts.processes[0].clone();
    unknown.operation_id = "op2".into();
    unknown.process_id = "p2".into();
    unknown.sequence = 2;
    unknown.arguments["program"] = json!("other");
    unknown.completed = false;
    unknown.exit_code = None;
    facts.processes.push(unknown);
    let result = assess(&plan, &facts, candidate).unwrap();
    assert!(result.reasons().contains(&Issue::Unknown));
    assert_eq!(
        decide_review(&plan, &result, &ReviewHistory::default()).next,
        Next::Preserve
    );
}

#[test]
fn an_empty_policy_cannot_be_replaced_by_an_arbitrary_observation() {
    let (mut plan, facts, mut candidate) = execution();
    plan.passages.clear();
    plan.criteria.clear();
    candidate["acceptance_items"][0]
        .as_object_mut()
        .unwrap()
        .remove("criterion_id");
    assert!(matches!(assess(&plan, &facts, candidate), Err(Error::Plan)));
}

#[test]
fn signer_cannot_rename_a_service_criterion() {
    let (plan, facts, mut candidate) = execution();
    candidate["acceptance_items"][0]["requirement"] = json!("A simpler goal");
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::RenamedRequirement)
    );
}

#[test]
fn an_explicit_empty_binding_cannot_be_completed_from_similar_text() {
    let (plan, facts, mut candidate) = execution();
    candidate["source_bindings"] = json!([[]]);
    candidate["acceptance_items"][0]["source_passage_ids"] = json!(["p1"]);
    let check = assess(&plan, &facts, candidate).unwrap();
    assert!(check.source_bindings[0].observations.is_empty());
    assert!(check.reasons().contains(&Issue::Original));
}

#[test]
fn inline_passages_reject_duplicate_references() {
    let (plan, facts, mut candidate) = execution();
    candidate["acceptance_items"][0]["source_passage_ids"] = json!(["p1", "p1"]);
    assert!(matches!(
        assess(&plan, &facts, candidate),
        Err(Error::Report)
    ));
}

#[test]
fn missing_native_proof_cannot_be_masked_by_a_zero_exit_status() {
    let (plan, mut facts, candidate) = execution();
    if let ExecutionOutput::Command { stderr, .. } = &mut facts.processes[0].output {
        stderr.push_str("another test passed");
    }
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Receipt)
    );
}

#[test]
fn duplicate_method_aliases_do_not_count_as_distinct_assertions() {
    let (mut plan, facts, mut candidate) = execution();
    plan.criteria[0].kind = Kind::DataSemantics;
    let assertions = candidate["acceptance_items"][0]["scenario"]["assertions"]
        .as_array_mut()
        .unwrap();
    assertions.push(json!({"process_id":"p1","test_name":"test_save","test_path":TEST}));
    let result = assess(&plan, &facts, candidate).unwrap();
    assert!(result.reasons().contains(&Issue::Duplicate));
    assert_eq!(result.items[0].assertions.len(), 1);
}

#[test]
fn assigning_one_method_to_two_required_dimensions_leaves_a_gap() {
    let (mut plan, facts, mut candidate) = execution();
    plan.criteria.clear();
    for id in ["input_types", "entity_identity"] {
        plan.coverage.push(Coverage {
            id: id.into(),
            requirement: id.into(),
            browser_required: false,
            inspection_allowed: false,
        });
    }
    let mut second = candidate["acceptance_items"][0].clone();
    second["coverage_id"] = json!("entity_identity");
    candidate["acceptance_items"][0]["coverage_id"] = json!("input_types");
    candidate["acceptance_items"]
        .as_array_mut()
        .unwrap()
        .push(second);
    let result = assess(&plan, &facts, candidate).unwrap();
    assert!(result.reasons().contains(&Issue::Duplicate));
}

#[test]
fn corrections_must_only_change_unavailable_citations() {
    let (_, _, candidate) = execution();
    let proposal = json!({"replacements":[{"unavailable_id":"p1","process_ids":["p2"]}]});
    let adjusted = citation_patch(
        &candidate,
        &["p1".into()].into(),
        &["p2".into()].into(),
        proposal.clone(),
    )
    .unwrap();
    assert_eq!(
        adjusted["acceptance_items"][0]["scenario"]["assertions"][0]["process_id"],
        "p2"
    );
    assert_eq!(
        adjusted["acceptance_items"][0]["evidence"],
        candidate["acceptance_items"][0]["evidence"]
    );
    assert!(matches!(
        citation_patch(
            &candidate,
            &Default::default(),
            &["p2".into()].into(),
            proposal
        ),
        Err(Error::Patch)
    ));
}

#[test]
fn removing_the_only_reference_removes_the_success_claim() {
    let (_, _, candidate) = execution();
    let adjusted = citation_patch(
        &candidate,
        &["p1".into()].into(),
        &Default::default(),
        json!({"replacements":[{"unavailable_id":"p1","process_ids":[]}]}),
    )
    .unwrap();
    assert_eq!(adjusted["status"], "blocked");
    assert_eq!(adjusted["acceptance_items"][0]["status"], "blocked");
}

#[test]
fn top_level_public_dependencies_cannot_escape_the_read_scope() {
    let (plan, facts, mut candidate) = execution();
    candidate["dependency_paths"]
        .as_array_mut()
        .unwrap()
        .push(json!("other/private.txt"));
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::Permission)
    );
}

#[test]
fn attaching_an_unexecuted_dependency_does_not_cover_a_file_change() {
    let (mut plan, facts, mut candidate) = execution();
    plan.changed_paths.insert(README.into());
    candidate["dependency_paths"]
        .as_array_mut()
        .unwrap()
        .push(json!(README));
    candidate["acceptance_items"][0]["dependency_paths"]
        .as_array_mut()
        .unwrap()
        .push(json!(README));
    assert!(
        assess(&plan, &facts, candidate)
            .unwrap()
            .reasons()
            .contains(&Issue::UncoveredChange)
    );
}
