use super::*;

fn review_page(issued: &str, observed: &str, twice: bool) -> (Plan, Facts, Value) {
    let (mut plan, mut facts, mut proposal) = execution();
    plan.criteria.clear();
    plan.cli_entry = None;
    let p = &mut facts.processes[0];
    let action = json!({"tool":"browser_click","arguments":{"target":"#save"}});
    let check = json!({"tool":"browser_verify_text_visible","arguments":{"text":"Saved."},"requirement":issued});
    let click = json!({"tool":"browser_click","status":"success"});
    let receipt = json!({"tool":"browser_verify_text_visible","requirement":observed,"status":"success","text":"Saved."});
    let mut calls = vec![action, check.clone()];
    let mut steps = vec![
        json!({"tool":"browser_navigate","status":"success"}),
        click,
        receipt.clone(),
    ];
    if twice {
        calls.push(check);
        steps.push(receipt);
    }
    p.arguments = json!({"entry_path":ENTRY,"input_paths":p.input_paths,"calls":calls});
    p.command_digest = digest(&p.arguments);
    let report = json!({"backend":"playwright_sdk","engine":"chromium","runtime":"electron","error":"",
        "security_profile":"electron_sandboxed_snapshot_v1","security":{"renderer_sandbox":true,
        "node_integration_disabled":true,"isolated_session":true,"manual_intervention":false},
        "steps":steps,"completed_calls":steps.len(),"assertions":steps.len()-2});
    p.output = ExecutionOutput::Browser {
        report_digest: digest(&report),
        report,
        artifact_digests: Default::default(),
    };
    facts
        .action_digests
        .insert(p.operation_id.clone(), p.action_digest());
    let row = proposal["acceptance_items"][0].as_object_mut().unwrap();
    row.remove("criterion_id");
    row.remove("scenario");
    (plan, facts, proposal)
}
const SOURCE: &str = "The save action must be observed.";

#[test]
fn unique_issued_and_confirmed_browser_assertion_is_bound_to_its_original_passage() {
    let (plan, facts, report) = review_page(SOURCE, SOURCE, false);
    let accepted = assess(&plan, &facts, report).unwrap();
    assert_eq!(accepted.status, Status::Passed, "{:?}", accepted.reasons());
    assert_eq!(accepted.items[0].assertions.len(), 1);
}

#[test]
fn another_requirement_on_a_real_browser_receipt_does_not_count() {
    let (plan, facts, report) = review_page(SOURCE, "Another step.", false);
    assert_ne!(
        assess(&plan, &facts, report).unwrap().status,
        Status::Passed
    );
}

#[test]
fn unissued_requirement_on_a_browser_response_does_not_count() {
    let (plan, facts, report) = review_page("Something else.", SOURCE, false);
    assert_ne!(
        assess(&plan, &facts, report).unwrap().status,
        Status::Passed
    );
}

#[test]
fn ambiguous_browser_step_requires_an_explicit_reference() {
    let (plan, facts, report) = review_page(SOURCE, SOURCE, true);
    assert_ne!(
        assess(&plan, &facts, report).unwrap().status,
        Status::Passed
    );
}

#[test]
fn an_explicit_incorrect_reference_is_never_repaired_by_inference() {
    let (plan, facts, mut report) = review_page(SOURCE, SOURCE, false);
    report["acceptance_items"][0]["scenario"] = json!({"given":"form","when":"save","then":"saved",
        "observed":"saved","oracle":"acknowledged","assertions":[{"process_id":"p1","browser_step":0}]});
    assert_ne!(
        assess(&plan, &facts, report).unwrap().status,
        Status::Passed
    );
}
