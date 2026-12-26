use serde_json::json;
use std::collections::BTreeMap;
use zeekagent_coordination::{Claim, Edge, Invalid, Plan};

const CHECK: &str = "Verify each workspace separately.";
const IMPLEMENT: &str = "Implement a queue in Cedar.";
const INSPECT: &str = "Audit the report in Delta.";

fn split(left: &str) -> Plan {
    Plan::from_draft(
        json!({
            "summary": "Work in two projects",
            "proposals": [
                {"workspace_reference":"Cedar","outcome":"One"},
                {"workspace_reference":"Delta","outcome":"Two"},
                {"workspace_reference":"Delta","outcome":"Check two"},
                {"workspace_reference":"Cedar","outcome":"Check one"}
            ],
            "dependencies": [
                {"upstream_index":0,"downstream_index":3,"required_result":"Output"},
                {"upstream_index":1,"downstream_index":2,"required_result":"Report"}
            ],
            "source_assignments": [
                {"owner_index":0,"participant_indices":[0],"quote":left},
                {"owner_index":1,"participant_indices":[1],"quote":INSPECT}
            ]
        }),
        1,
    )
    .unwrap()
}

fn unchanged(mut plan: Plan, text: &str) {
    let before = serde_json::to_value(&plan).unwrap();
    plan.bind_local_checks(text).unwrap();
    assert_eq!(serde_json::to_value(plan).unwrap(), before);
}

#[test]
fn a_quoted_local_check_keeps_every_receiver_and_original_position() {
    let first = "\u{5728} Cedar \u{5b8c}\u{6210} README\u{3002}";
    let check = "\u{8bf7}\u{5206}\u{522b}\u{8865}\u{9f50}\u{56de}\u{5f52}\u{6d4b}\u{8bd5}\u{5e76}\u{5b9e}\u{9645}\u{9a8c}\u{6536}\u{ff0c}";
    let text = format!("{first}\n{INSPECT}\n{check}");
    let mut plan = split(first);
    for owner in [3, 2] {
        plan.source_assignments.as_mut().unwrap().push(Claim {
            input_revision: 1,
            quote: check.into(),
            occurrence: None,
            owner_index: Some(owner),
            participant_indices: vec![owner],
        });
    }
    plan.bind_local_checks(&text).unwrap();
    assert_eq!(plan.proposals.len(), 2);
    let rows = plan
        .assignments(&BTreeMap::from([(1, text.clone())]))
        .unwrap();
    let shared = rows.iter().find(|r| r.separate_acceptance).unwrap();
    assert_eq!(shared.participants, [0, 1]);
    assert_eq!(shared.end, text.chars().count());
    assert_eq!(shared.start + check.chars().count(), shared.end);
    for (index, source) in [first, INSPECT].into_iter().enumerate() {
        assert_eq!(plan.proposals[index].outcome, format!("{source}\n{check}"));
    }
}

#[test]
fn a_conditional_or_qualified_check_is_never_distributed_implicitly() {
    for tail in [
        "Run regression tests independently.",
        "Verify each workspace separately using payroll.csv.",
        "Only verify each workspace separately if approved.",
        "Verify each workspace separately. Publish the signed package.",
        "Verify each workspace separately.\nVerify each workspace separately.",
        "> Verify each workspace separately.",
        "Example:\n~~~\nVerify each workspace separately.\n~~~",
    ] {
        unchanged(split(IMPLEMENT), &format!("{IMPLEMENT}\n{INSPECT}\n{tail}"));
    }
}

#[test]
fn a_cross_workspace_dependency_is_not_internal_validation() {
    let mut plan = split(IMPLEMENT);
    plan.dependencies.push(Edge {
        upstream_index: 0,
        downstream_index: 2,
        required_result: "Shared export".into(),
    });
    unchanged(plan, &format!("{IMPLEMENT}\n{INSPECT}\n{CHECK}"));
}

#[test]
fn every_workspace_requires_an_unambiguous_terminal_owner() {
    let mut plan = split(IMPLEMENT);
    plan.dependencies.pop();
    unchanged(plan, &format!("{IMPLEMENT}\n{INSPECT}\n{CHECK}"));
}

#[test]
fn an_explicit_review_or_an_ambiguous_receiver_cannot_be_rewritten() {
    for anchor in [
        "Deliver an independent review in Cedar.",
        "Read this in Cedar01.",
        "Read both Cedar and Delta.",
        "Implement in Cedar in two separate phases.",
    ] {
        unchanged(split(anchor), &format!("{anchor}\n{INSPECT}\n{CHECK}"));
    }
}

#[test]
fn wrong_input_revisions_still_fail_before_rebinding() {
    let mut plan = split(IMPLEMENT);
    plan.source_assignments.as_mut().unwrap()[0].input_revision = 2;
    assert_eq!(
        plan.bind_local_checks(&format!("{IMPLEMENT}\n{INSPECT}\n{CHECK}")),
        Err(Invalid::Source)
    );
}
