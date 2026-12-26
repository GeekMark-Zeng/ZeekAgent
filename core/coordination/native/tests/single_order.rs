use serde_json::json;
use zeekagent_coordination::{Invalid, Plan};

const PREFIX: &str = "Assign a single work item to the Bay workspace: ";
const BUILD: &str = "Build the CLI under ledger/ only";
const TEST: &str = "Test a restart.";

fn draft() -> Plan {
    Plan::from_draft(
        json!({"summary":"Develop and exercise the CLI",
            "proposals":[
                {"workspace_reference":"Bay","outcome":"Build"},
                {"workspace_reference":"Bay","outcome":"Test"}],
            "dependencies":[{"upstream_index":0,"downstream_index":1,"required_result":"Working CLI"}],
            "source_assignments":[
                {"quote":BUILD,"owner_index":0,"participant_indices":[0]},
                {"quote":TEST,"owner_index":1,"participant_indices":[0,1]}]}),
        1,
    )
    .unwrap()
}

fn original(gap: &str) -> String {
    format!("{PREFIX}{BUILD}{gap}{TEST}")
}

fn assert_original(mut plan: Plan, text: &str) {
    plan.bind_single_order(text).unwrap();
    assert_eq!(plan.proposals.len(), 1);
    assert_eq!(plan.proposals[0].outcome, text);
    let claims = plan.source_assignments.unwrap();
    assert_eq!(claims.len(), 1);
    assert_eq!(claims[0].input_revision, 1);
    assert_eq!(claims[0].quote, text);
}

#[test]
fn supporting_deliverables_stay_with_their_local_chain() {
    for gap in [
        ", README and tests. ",
        ", documentation, and reproducible automated tests. ",
        concat!(
            "\u{3001}\u{4e2d}\u{6587} README \u{548c}\u{53ef}\u{91cd}\u{590d}\u{7684}",
            "\u{81ea}\u{52a8}\u{5316}\u{6d4b}\u{8bd5}\u{3002}"
        ),
    ] {
        assert_original(draft(), &original(gap));
    }
}

fn complete_build() -> Plan {
    let mut plan = draft();
    plan.source_assignments.as_mut().unwrap()[0].quote.push('.');
    plan
}

#[test]
fn a_standalone_quantity_constraint_stays_with_the_implementation() {
    for gap in [
        ". At most one reservation can succeed. ",
        ". \u{540c}\u{4e00}\u{5e93}\u{5b58}\u{53ea}\u{80fd}\u{4e00}\u{4eba}\u{6210}\u{529f}\u{3002}",
    ] {
        assert_original(complete_build(), &original(gap));
    }
}

#[test]
fn only_unambiguous_original_words_can_replace_model_revision_hints() {
    let mut plan = complete_build();
    for claim in plan.source_assignments.as_mut().unwrap() {
        claim.input_revision = 2;
        claim.participant_indices.clear();
    }
    assert_original(plan, &original(". "));
}

#[test]
fn unrelated_instructions_are_not_additional_deliverables() {
    for gap in [
        ", README. Archive a copy. ",
        ", README and send a copy to Finance. ",
        ", then send a copy to Finance. ",
        "\u{ff0c}\u{7136}\u{540e}\u{5220}\u{9664}\u{5907}\u{4efd}\u{3002}",
    ] {
        assert_eq!(
            draft().bind_single_order(&original(gap)),
            Err(Invalid::Owner)
        );
    }
}

#[test]
fn quoted_or_compound_constraints_cannot_fill_a_missing_instruction() {
    for gap in [
        ". At most one reservation can succeed. Send a copy to Finance. ",
        ". At most one reservation can succeed, then send a copy to Finance. ",
        ".\n> At most one reservation can succeed.\n",
        concat!(
            ". \u{540c}\u{6279}\u{53ea}\u{80fd}\u{4e00}\u{4eba}\u{6210}\u{529f}",
            "\u{5e76}\u{5220}\u{9664}\u{5907}\u{4efd}\u{3002}"
        ),
    ] {
        assert_eq!(
            complete_build().bind_single_order(&original(gap)),
            Err(Invalid::Owner)
        );
    }
}

#[test]
fn a_later_stage_cannot_authorize_a_gap_in_an_earlier_quote() {
    let mut plan = draft();
    plan.source_assignments.as_mut().unwrap()[0].participant_indices = vec![0, 1];
    assert_eq!(
        plan.bind_single_order(&original(", README. ")),
        Err(Invalid::Owner)
    );
}

#[test]
fn the_original_dependency_graph_must_be_valid_before_a_merge() {
    let mut plan = complete_build();
    plan.dependencies[0].downstream_index = 0;
    assert_eq!(plan.bind_single_order(&original(". ")), Err(Invalid::Cycle));
}

#[test]
fn an_ambiguous_quote_cannot_choose_a_stage() {
    let mut plan = complete_build();
    let second = &mut plan.source_assignments.as_mut().unwrap()[1];
    second.quote = format!("{BUILD}.");
    let text = format!("{PREFIX}{BUILD}. {BUILD}.");
    assert_eq!(plan.bind_single_order(&text), Err(Invalid::Ambiguous));
}

#[test]
fn a_new_recipient_in_a_quoted_stage_prevents_rebinding() {
    let mut plan = complete_build();
    let suffix = " Ask Archive to confirm the figures.";
    plan.source_assignments.as_mut().unwrap()[1]
        .quote
        .push_str(suffix);
    assert_eq!(
        plan.bind_single_order(&(original(". ") + suffix)),
        Err(Invalid::Owner)
    );
}

#[test]
fn another_workspace_cannot_be_absorbed_into_the_initial_order() {
    let mut plan = complete_build();
    plan.proposals[1].workspace_reference = Some("Delta".into());
    let original_plan = serde_json::to_value(&plan).unwrap();
    plan.bind_single_order(&original(". ")).unwrap();
    assert_eq!(serde_json::to_value(plan).unwrap(), original_plan);
}
