use serde_json::json;
use zeekagent_coordination::{Plan, synthesis::allocate};

fn draft() -> Plan {
    Plan::from_draft(
        json!({"summary":"Check two locations","proposals":[
            {"outcome":"Verify shipping","workspace_reference":"Shipping"},
            {"outcome":"Verify funding","workspace_reference":"Funding"}
        ],"dependencies":[],"source_assignments":[
            {"quote":"Shipping: check shipments.","owner_index":0,"participant_indices":[0]},
            {"quote":"Funding: check accounts.","owner_index":1,"participant_indices":[1]}
        ]}),
        1,
    )
    .unwrap()
}
fn batch(tail: &str) -> String {
    format!(
        "Dispatch one independent task per workspace.\n\nShipping: check shipments.\n\nFunding: check accounts.\n\n{tail}"
    )
}
#[test]
fn a_complete_batch_uses_local_receipts_for_factual_aggregation() {
    let plan = draft();
    let text = batch("Finally report the workspace results.");
    let rows = allocate(&plan, 1, &text).unwrap();
    plan.authorize(&rows.orders).unwrap();
    assert!(rows.factual);
    assert_eq!(rows.orders.len(), 3);
    assert_eq!(rows.conclusions.len(), 1);
    assert!(rows.orders[0].separate_acceptance);
}
#[test]
fn additional_execution_cannot_hide_in_the_report_request() {
    let plan = draft();
    let rows = allocate(
        &plan,
        1,
        &batch("Finally report the workspace results and deploy."),
    )
    .unwrap();
    assert!(plan.authorize(&rows.orders).is_err());
    assert!(!rows.factual);
}
#[test]
fn an_unaddressed_action_between_local_instructions_and_the_tail_remains_blocking() {
    let plan = draft();
    let rows = allocate(
        &plan,
        1,
        &batch("Publish the draft.\n\nFinally report the workspace results."),
    )
    .unwrap();
    assert!(plan.authorize(&rows.orders).is_err());
    assert!(!rows.factual);
}

#[test]
fn a_release_recommendation_needs_independent_review() {
    let plan = draft();
    let rows = allocate(&plan, 1, &batch("Give a release recommendation.")).unwrap();
    assert!(!rows.factual);
    assert_eq!(rows.conclusions.len(), 1);
}
