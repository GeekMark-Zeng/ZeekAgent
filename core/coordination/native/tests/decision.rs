use serde_json::{Value, json};
use zeekagent_coordination::synthesis::analysis::{CITATION, MISSING, Outcome, assess, validate};

fn materials() -> (Vec<Value>, Value, Value) {
    let reports=(1..=2).map(|i|json!({"id":format!("report{i}"),"version":1,"kind":"result",
        "workspace_id":format!("w{i}"),"workspace_name":format!("W{i}"),"session_id":format!("s{i}"),
        "run_id":format!("r{i}"),"task_id":format!("t{i}"),"generation":1,"digest":format!("hash{i}"),
        "summary":format!("First finding. Actual result {i}.")})).collect();
    let citations =
        json!([{"source_number":1,"passage_number":2},{"source_number":2,"passage_number":2}]);
    (
        reports,
        json!({"status":"answered","summary":"Hold release.","source_numbers":[1,2],"next_steps":["Resolve both."],
        "citations":citations}),
        json!({"supported":true,"assessment":"Bound to the current results.",
        "support":[{"claim_number":1,"citations":citations},{"claim_number":2,"citations":citations}]}),
    )
}
#[test]
fn coordinator_cites_the_exact_numbered_text_for_each_supported_claim() {
    let (reports, draft, review) = materials();
    let Outcome::Verified(v) = assess(
        &reports,
        &draft,
        &Value::Null,
        review,
        &json!(["Decision"]),
        false,
    )
    .unwrap() else {
        panic!()
    };
    assert_eq!(v["citations"][1]["quote"], "Actual result 2.");
    assert_eq!(v["citations"][1]["source"]["id"], "report2");
    assert_eq!(v["citations"][0]["claim_numbers"], json!([1, 2]));
}
#[test]
fn unknown_source_or_passage_cannot_enter_review() {
    let (reports, mut draft, _) = materials();
    draft["citations"][0]["passage_number"] = json!(7);
    assert_eq!(validate(&reports, &draft), Err(CITATION));
}
#[test]
fn reviewer_must_cover_every_workspace_even_if_the_draft_did() {
    let (reports, draft, mut review) = materials();
    for support in review["support"].as_array_mut().unwrap() {
        support["citations"].as_array_mut().unwrap().pop();
    }
    assert_eq!(
        assess(
            &reports,
            &draft,
            &Value::Null,
            review,
            &json!(["Decision"]),
            false
        ),
        Err("missing_decision_source")
    );
}
#[test]
fn a_missing_next_step_can_receive_one_precisely_scoped_binding() {
    let (reports, draft, mut review) = materials();
    let omitted = review["support"].as_array_mut().unwrap().pop().unwrap();
    let Outcome::Bind(state) = assess(
        &reports,
        &draft,
        &Value::Null,
        review.clone(),
        &json!(["Decision"]),
        false,
    )
    .unwrap() else {
        panic!()
    };
    assert_eq!(state["missing_claim_numbers"], json!([2]));
    assert_eq!(
        assess(
            &reports,
            &draft,
            &state,
            review.clone(),
            &json!(["Decision"]),
            false
        ),
        Err(MISSING)
    );
    review["support"] = json!([omitted]);
    assert!(matches!(
        assess(
            &reports,
            &draft,
            &state,
            review,
            &json!(["Decision"]),
            false
        ),
        Ok(Outcome::Verified(_))
    ));
}
#[test]
fn objections_survive_the_single_allowed_revision() {
    let (reports, draft, review) = materials();
    let mut objection = review;
    objection["supported"] = json!(false);
    objection["issue"] = json!("unsupported_action");
    assert!(matches!(
        assess(
            &reports,
            &draft,
            &Value::Null,
            objection.clone(),
            &json!(["Decision"]),
            false
        ),
        Ok(Outcome::Revise(_))
    ));
    assert_eq!(
        assess(
            &reports,
            &draft,
            &Value::Null,
            objection,
            &json!(["Decision"]),
            true
        ),
        Err("synthesis_unsupported_action")
    );
}
