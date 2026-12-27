use serde_json::json;
use zeekagent_coordination::{
    Plan, file_instructions,
    inquiry::covers_acceptance,
    synthesis::{allocate, passages},
};

#[test]
fn a_verified_addressee_does_not_replace_later_file_instructions() {
    let body = "Only write to Data/one.txt, never edit two.txt.";
    for header in [
        "Dispatch one ticket to the Data workspace, ",
        "Delegate a task only to the registered workspace Data: ",
    ] {
        assert_eq!(file_instructions(&format!("{header}{body}"), "Data"), body);
    }
}

#[test]
fn unrelated_directives_remain_verbatim() {
    for text in [
        "Assign one task to workspace Database: implement changes.",
        "Assign one task to workspace Data/app: implement changes.",
        "Assign one task to workspace Data: ",
        "Only change files under workspace Data.",
        "Quote: assign one task to workspace Data: build.",
        "Assign one read-only task to workspace Data: read the manifest.",
    ] {
        assert_eq!(file_instructions(text, "Data"), text);
    }
}

#[test]
fn repeating_one_duty_does_not_cover_another_approved_check() {
    let duty = json!({"id":"verify-weights","owner":true});
    assert!(!covers_acceptance(
        ["verify-weights".into(), "verify-prices".into()].into(),
        &[duty.clone(), duty]
    ));
}
fn draft() -> Plan {
    Plan::from_draft(json!({"summary":"Inspect two sites","proposals":[{"workspace_reference":"East","outcome":"Check data"},
 {"workspace_reference":"West","outcome":"Check service"}],"dependencies":[],
 "source_assignments":[{"owner_index":0,"participant_indices":[0],"quote":"East: check data."},
 {"owner_index":1,"participant_indices":[1],"quote":"West: check service."}]}), 1).unwrap()
}
const ORDER: &str = "East: check data.\nWest: check service.";
#[test]
fn unaddressed_conclusion_is_retained_without_a_separate_assignment() {
    let p = draft();
    let source = format!("{}\nGive a release decision.", ORDER);
    let parts = allocate(&p, 1, &source).unwrap();
    p.authorize(&parts.orders).unwrap();
    assert_eq!(parts.orders.len(), 2);
    assert_eq!(parts.conclusions[0].text, "Give a release decision.");
}
#[test]
fn mixed_action_and_summary_remain_blocked_until_an_owner_is_known() {
    let p = draft();
    let parts = allocate(
        &p,
        1,
        &format!("{}\nGive a recommendation and deploy it.", ORDER),
    )
    .unwrap();
    assert!(p.authorize(&parts.orders).is_err());
    assert!(parts.conclusions.is_empty());
}
#[test]
fn general_read_only_scope_governs_all_recipients() {
    let p = draft();
    let text = format!(
        "\u{5341}\u{4e8c}\u{6708}\u{8054}\u{5e2d}\u{4f1a}\u{8bf7}\u{4f60}\u{7ec4}\u{7ec7}\u{4e00}\u{6b21}\u{8de8}\u{5de5}\u{4f5c}\u{533a}\u{5019}\u{9009}\u{7248}\u{672c}\u{8bc4}\u{5ba1}\u{3002}\u{73b0}\u{5728}\u{6d3e}\u{5de5}\u{ff0c}\u{4fdd}\u{6301}\u{53ea}\u{8bfb}\u{ff0c}\u{8bf7}\u{6c47}\u{603b}\u{5404}\u{5de5}\u{4f5c}\u{533a}\u{7684}\u{53d1}\u{73b0}\u{ff0c}\u{7ed9}\u{51fa}\u{4e0a}\u{7ebf}\u{6216}\u{6682}\u{7f13}\u{5efa}\u{8bae}\u{3001}\u{4f18}\u{5148}\u{963b}\u{65ad}\u{9879}\u{548c}\u{4e0b}\u{4e00}\u{73ed}\u{7684}\u{5904}\u{7f6e}\u{987a}\u{5e8f}\u{3002}\n{}",
        ORDER
    );
    let parts = allocate(&p, 1, &text).unwrap();
    assert!(parts.read_only);
    assert_eq!(parts.conclusions.len(), 1);
    p.authorize(&parts.orders).unwrap();
}
#[test]
fn common_order_with_exact_members_is_distributed_without_copying_another_local_scope() {
    let p = draft();
    let parts = allocate(
        &p,
        1,
        &format!(
            "Build two projects, one task per workspace. Test locally.\n{}",
            ORDER
        ),
    )
    .unwrap();
    p.authorize(&parts.orders).unwrap();
    assert!(parts.orders[0].separate_acceptance);
    assert_eq!(parts.orders[0].participants, vec![0, 1]);
    assert_eq!(parts.orders.len(), 3)
}
#[test]
fn citation_numbers_preserve_sentences_and_decimal_values() {
    assert_eq!(
        passages("Net 3.42. Run test.\n Next."),
        vec!["Net 3.42.", "Run test.", "Next."]
    );
}
