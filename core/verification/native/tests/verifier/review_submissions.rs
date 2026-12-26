use super::*;

fn two_checks() -> (Plan, Facts, Value) {
    let (mut plan, mut facts, mut proposal) = execution();
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    let mut probe = facts.processes[0].clone();
    probe.actor = plan.observer.clone();
    probe.sequence += 1;
    probe.operation_id = "inspect".into();
    probe.process_id = "probe".into();
    probe.arguments["argv"] = json!(["-B", "-c", "print('probe')"]);
    probe.command_digest = digest(&probe.arguments);
    facts.authorized.insert(probe.operation_id.clone());
    facts
        .action_digests
        .insert(probe.operation_id.clone(), probe.action_digest());
    facts.processes.push(probe);
    let mut missing = proposal["acceptance_items"][0].clone();
    missing.as_object_mut().unwrap().remove("criterion_id");
    missing["requirement"] = json!("An additional boundary must be covered.");
    missing["process_ids"] = json!(["probe"]);
    missing["evidence"] = json!("Observed the edge case in the diagnostic command.");
    // The same name exists in p1. A different process cannot bind to that source.
    missing["scenario"]["assertions"] = json!([{"process_id":"probe","test_name":"test_save"}]);
    proposal["process_ids"] = json!(["p1", "probe"]);
    proposal["acceptance_items"]
        .as_array_mut()
        .unwrap()
        .push(missing);
    proposal["user_answer"] = json!("Everything passed.");
    (plan, facts, proposal)
}

#[test]
fn a_receipt_without_a_test_source_blocks_only_its_own_observation() {
    let (plan, facts, proposal) = two_checks();
    assert!(jsonschema::is_valid(
        &submission_schema(false, true),
        &proposal
    ));
    let result = assess(&plan, &facts, proposal.clone()).unwrap();
    assert_eq!(result.status, Status::Blocked);
    assert_eq!(result.items.len(), 2);
    assert_eq!(result.items[0].status, Status::Passed);
    assert_eq!(result.items[1].status, Status::Blocked);
    assert_eq!(
        result.items[1].evidence,
        proposal["acceptance_items"][1]["evidence"]
    );
    assert_eq!(result.source_bindings[0].observations, [0]);
    assert_eq!(
        result.original_report["acceptance_items"][0],
        proposal["acceptance_items"][0]
    );
    assert!(result.original_report["user_answer"].is_null());
    assert!(
        result.original_report["summary"]
            .as_str()
            .unwrap()
            .contains("assertion")
    );
    assert!(result.items[1].assertions.is_empty());
    let replayed = assess_explicit(&plan, &facts, result.original_report.clone()).unwrap();
    assert_eq!(replayed.version, result.version);
}

#[test]
fn a_diagnostic_with_an_omitted_item_index_stays_blocked_and_preserves_siblings() {
    let (plan, facts, mut proposal) = two_checks();
    let explicit = assess(&plan, &facts, proposal.clone()).unwrap();
    proposal["acceptance_items"][1]
        .as_object_mut()
        .unwrap()
        .remove("process_ids");
    assert!(jsonschema::is_valid(
        &submission_schema(false, true),
        &proposal
    ));
    let result = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(result.version, explicit.version);
    assert_eq!(result.items[0].status, Status::Passed);
    assert_eq!(result.items[1].status, Status::Blocked);
    assert_eq!(result.items[1].process_ids, ["probe"]);
}

#[test]
fn a_mixed_diagnostic_restores_only_its_own_original_receipts() {
    let (plan, facts, mut proposal) = two_checks();
    let offer = AssertionCatalog::observe(&plan, &facts, true).available();
    let key = offer[0]["assertion_refs"]
        .as_object()
        .unwrap()
        .keys()
        .next()
        .unwrap();
    let item = &mut proposal["acceptance_items"][1];
    item.as_object_mut().unwrap().remove("process_ids");
    item["scenario"]["assertions"]
        .as_array_mut()
        .unwrap()
        .insert(0, json!(key));
    let result = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(result.items[1].status, Status::Blocked);
    assert_eq!(result.items[1].process_ids, ["p1", "probe"]);
    assert_eq!(
        result.original_report["acceptance_items"][1]["scenario"]["assertions"],
        json!([{"process_id":"p1","test_name":METHOD,"test_path":TEST}])
    );
}

#[test]
fn an_omitted_item_index_cannot_borrow_an_unlisted_or_revoked_receipt() {
    let (plan, mut facts, mut proposal) = two_checks();
    proposal["acceptance_items"][1]
        .as_object_mut()
        .unwrap()
        .remove("process_ids");
    for claimed in [json!([]), json!(["p1"]), Value::Null] {
        let mut altered = proposal.clone();
        altered["process_ids"] = claimed;
        assert_eq!(assess(&plan, &facts, altered).unwrap_err(), Error::Report);
    }
    facts.authorized.remove("inspect");
    assert_eq!(assess(&plan, &facts, proposal).unwrap_err(), Error::Report);
}

#[test]
fn a_mistyped_file_method_cannot_supply_a_missing_diagnostic_index() {
    let (plan, facts, mut proposal) = two_checks();
    let item = &mut proposal["acceptance_items"][1];
    item.as_object_mut().unwrap().remove("process_ids");
    item["scenario"]["assertions"] = json!([{"process_id":"p1","test_name":"test_unexecuted"}]);
    assert_eq!(assess(&plan, &facts, proposal).unwrap_err(), Error::Report);
}

#[test]
fn an_unavailable_sibling_reference_is_never_rewritten_to_fit_the_derived_index() {
    let (plan, facts, mut proposal) = two_checks();
    let item = &mut proposal["acceptance_items"][1];
    item.as_object_mut().unwrap().remove("process_ids");
    item["scenario"]["assertions"]
        .as_array_mut()
        .unwrap()
        .push(json!({"process_id":"p1","test_name":METHOD,"test_path":"another.py"}));
    assert_eq!(assess(&plan, &facts, proposal).unwrap_err(), Error::Report);
}

#[test]
fn a_mixed_observation_keeps_the_good_reference_but_cannot_pass() {
    let (plan, facts, mut proposal) = two_checks();
    let offer = AssertionCatalog::observe(&plan, &facts, true).available();
    let key = offer[0]["assertion_refs"]
        .as_object()
        .unwrap()
        .keys()
        .next()
        .unwrap();
    let item = &mut proposal["acceptance_items"][1];
    item["process_ids"] = json!(["p1", "probe"]);
    item["scenario"]["assertions"]
        .as_array_mut()
        .unwrap()
        .insert(0, json!(key));
    let retained = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(retained.items[1].status, Status::Blocked);
    let witnesses = &retained.original_report["acceptance_items"][1]["scenario"]["assertions"];
    assert_eq!(
        *witnesses,
        json!([{"process_id":"p1","test_name":METHOD,"test_path":TEST}])
    );
}

#[test]
fn missing_short_references_cannot_change_failures_into_inconclusive_observations() {
    let (plan, facts, mut proposal) = two_checks();
    proposal["status"] = json!("failed");
    proposal["findings"] = json!(["The operation failed."]);
    proposal["acceptance_items"][1]["status"] = json!("failed");
    let result = assess(&plan, &facts, proposal.clone()).unwrap();
    assert_eq!(result.status, Status::Failed);
    assert_eq!(result.items[1].status, Status::Failed);
    assert_eq!(result.original_report["findings"], proposal["findings"]);
}

#[test]
fn reviewer_fallback_cannot_hide_unrelated_contract_or_authority_errors() {
    let (plan, facts, proposal) = two_checks();
    assert_eq!(
        assess_explicit(&plan, &facts, proposal.clone()).unwrap_err(),
        Error::Report
    );
    let mut unknown_field = proposal.clone();
    unknown_field["acceptance_items"][1]["scenario"]["invented"] = json!(true);
    assert_eq!(
        assess(&plan, &facts, unknown_field).unwrap_err(),
        Error::Report
    );
    let mut contradictory = proposal.clone();
    contradictory["acceptance_items"][1]["process_ids"] = json!([]);
    assert_eq!(
        assess(&plan, &facts, contradictory).unwrap_err(),
        Error::Report
    );
    let mut revoked = facts;
    revoked.authorized.remove("inspect");
    assert_eq!(
        assess(&plan, &revoked, proposal).unwrap_err(),
        Error::Report
    );
}

#[test]
fn a_bare_method_is_resolved_only_from_the_actual_test_process() {
    let (plan, facts, original) = execution();
    let mut proposal = original.clone();
    proposal["acceptance_items"][0]["scenario"]["assertions"] =
        json!([{"process_id":"p1","test_name":"test_save"}]);
    let report = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(report.status, Status::Passed);
    assert_eq!(
        report.items[0].assertions,
        assess(&plan, &facts, original).unwrap().items[0].assertions
    );
}
