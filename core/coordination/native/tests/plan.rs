use serde_json::{Value, json};
use std::collections::BTreeMap;
use zeekagent_coordination::{
    Invalid, Plan,
    conversation::{Action, Destination, route},
    directory::{Workspace, candidates, choose},
};

fn plan(claims: Value) -> Value {
    json!({"summary":"Audit each service","proposals":[
        {"outcome":"Audit client","workspace_reference":"client"},
        {"outcome":"Audit service","workspace_reference":"service"}],
        "dependencies":[],"source_assignments":claims})
}
fn claim(text: &str, index: usize) -> Value {
    json!({"quote":text,"owner_index":index,"participant_indices":[index]})
}
fn resolve(data: Value, text: &str) -> Result<Vec<zeekagent_coordination::Assignment>, Invalid> {
    let p = Plan::from_draft(data, 3)?;
    let rows = p.assignments(&BTreeMap::from([(3, text.into())]))?;
    p.authorize(&rows)?;
    Ok(rows)
}
#[test]
fn offsets_are_scalar_positions_and_connectors_do_not_become_assignments() {
    let rows = resolve(
        plan(json!([claim("A\u{1f40b}", 0), claim("B", 1)])),
        "A\u{1f40b} and B.",
    )
    .unwrap();
    assert_eq!(rows.len(), 2);
    assert_eq!((rows[1].start, rows[1].end), (7, 8));
}
#[test]
fn all_substantive_requirements_have_an_owner_before_dispatch() {
    assert_eq!(
        resolve(
            plan(json!([claim("first", 0), claim("second", 1)])),
            "first; second; third"
        ),
        Err(Invalid::Owner)
    );
}
#[test]
fn no_claim_can_hide_inside_another() {
    assert_eq!(
        resolve(
            plan(json!([claim("first second", 0), claim("second", 1)])),
            "first second"
        ),
        Err(Invalid::Overlap)
    );
}
#[test]
fn duplicate_quote_requires_an_explicit_occurrence() {
    assert_eq!(
        resolve(
            plan(json!([claim("Audit", 0), claim("Audit", 1)])),
            "Audit; Audit"
        ),
        Err(Invalid::Ambiguous)
    );
}
#[test]
fn multiple_clauses_may_belong_to_the_same_task() {
    let rows = resolve(
        plan(json!([
            claim("first", 0),
            claim("second", 0),
            claim("third", 1)
        ])),
        "first; second; third",
    )
    .unwrap();
    assert_eq!(rows.iter().filter(|r| r.owner == Some(0)).count(), 2);
}
#[test]
fn each_dependency_precedes_its_successors() {
    let mut draft = plan(json!([]));
    draft["dependencies"] = json!([
        {"upstream_index":1,"downstream_index":0,"required_result":"input"},
        {"upstream_index":0,"downstream_index":1,"required_result":"output"}
    ]);
    assert_eq!(
        Plan::from_draft(draft, 1).unwrap().validate(),
        Err(Invalid::Cycle)
    );
}
fn local_plan(
    shared: &str,
    other: &str,
) -> Result<Vec<zeekagent_coordination::Assignment>, Invalid> {
    resolve(
        plan(json!([
            claim("client: test UI", 0),
            claim(other, 1),
            claim(shared, 1),
            claim(shared, 0)
        ])),
        &format!("client: test UI; {other}; {shared}"),
    )
}

#[test]
fn repeated_local_check_is_assigned_to_every_named_owner() {
    let rows = local_plan("Verify each workspace", "service: test data").unwrap();
    assert_eq!(rows.len(), 3);
    assert_eq!(rows[2].participants, vec![0, 1]);
    assert_eq!(
        serde_json::to_value(&rows[2]).unwrap()["separate_acceptance"],
        true
    );
}
#[test]
fn repeated_joint_duty_is_not_projection_of_independent_results() {
    assert_eq!(
        local_plan("Verify each workspace together", "service: test data"),
        Err(Invalid::Overlap)
    );
}
#[test]
fn proposed_name_does_not_grant_an_unmentioned_recipient() {
    assert_eq!(
        local_plan("Verify each workspace", "test data"),
        Err(Invalid::Overlap)
    );
}
#[test]
fn a_single_multi_receiver_claim_retains_its_joint_gate() {
    let rows = resolve(
        plan(json!([{"quote":"Verify each workspace","owner_index":0,
        "participant_indices":[0,1]}])),
        "Verify each workspace",
    )
    .unwrap();
    assert_ne!(
        serde_json::to_value(&rows[0]).unwrap()["separate_acceptance"],
        true
    );
}

#[test]
fn explicit_batch_header_belongs_to_all_named_workspaces() {
    let shared = "Dispatch one task per workspace.";
    let d = plan(json!([
        claim(shared, 0),
        claim(shared, 1),
        claim("client: test UI", 0),
        claim("service: test data", 1)
    ]));
    let rows = resolve(d, &format!("{shared}\nclient: test UI\nservice: test data")).unwrap();
    assert!(rows[0].separate_acceptance);
}
#[test]
fn discussion_only_is_not_a_batch_mandate() {
    let shared = "Dispatch one task per workspace if approved.";
    let d = plan(json!([
        claim(shared, 0),
        claim(shared, 1),
        claim("client: test UI", 0),
        claim("service: test data", 1)
    ]));
    assert_eq!(
        resolve(d, &format!("{shared}\nclient: test UI\nservice: test data")),
        Err(Invalid::Overlap)
    );
}

fn workspace(id: &str, path: &str) -> Workspace {
    Workspace {
        id: id.into(),
        root_path: path.into(),
        aliases: vec![],
        description: String::new(),
        name: "project".into(),
        version: 1,
        location_epoch: 1,
        binding_revision: 1,
    }
}
#[test]
fn an_ambiguous_name_cannot_be_resolved_by_a_provider_inventing_an_id() {
    let catalog = [
        workspace("one", "C:/Client/project"),
        workspace("two", "C:/Server/project"),
    ];
    assert_eq!(candidates(&catalog, "project").len(), 2);
    assert!(choose(&catalog, Some("one"), "Inspect project").is_none());
    assert_eq!(
        choose(
            &catalog,
            Some("C:/client/project"),
            r#"Read "C:\Client\project"."#
        )
        .unwrap()
        .0
        .id,
        "one"
    );
}
#[test]
fn no_substring_match_for_a_similarly_named_folder() {
    assert!(
        choose(
            &[workspace("one", "C:/App")],
            Some("C:/App"),
            "Inspect C:/App-backup."
        )
        .is_none()
    );
}
fn delegate(auth: &str) -> Value {
    json!({"decision":{"kind":"delegate","authorization":auth,"destination":"new","plan":plan(json!([]))}})
}
#[test]
fn explicit_followup_overrides_a_model_proposing_a_new_goal() {
    let text = "Follow up on the current task and audit both services.";
    assert!(matches!(
        route(text, true, delegate(text), 2),
        Ok(Action::Delegate(Destination::Current, _))
    ));
}
#[test]
fn a_missing_target_cannot_redirect_ambiguous_or_unrelated_work() {
    let header = "Assign one ticket to the Bay workspace:";
    for (text, quote, recipient) in [
        ("Continue the current task.", "Continue", "Bay"),
        (
            "Assign one ticket to the Bay workspace: build it.",
            "build",
            "Bay",
        ),
        (
            "Assign one ticket to the Bay workspace: build it.",
            header,
            "Other",
        ),
        (
            "Assign one ticket to the Bay workspace: do not dispatch.",
            header,
            "Bay",
        ),
        (
            "Assign one ticket to the Bay workspace: continue the current task.",
            header,
            "Bay",
        ),
        (
            "Assign one ticket to the Bay workspace: continue the current task or open a new task.",
            header,
            "Bay",
        ),
        (
            "Assign one ticket to the Bay workspace: inspect files?",
            header,
            "Bay",
        ),
        (
            "Explain \"Assign one ticket to the Bay workspace: build it.\"",
            header,
            "Bay",
        ),
    ] {
        let proposal = json!({"decision":{"kind":"delegate","destination":"current","authorization":quote,
            "plan":{"summary":"Build","proposals":[{"workspace_reference":recipient,"outcome":"Build"}],
            "dependencies":[]}}});
        assert!(route(text, false, proposal, 1).is_err(), "{text}");
    }
}

#[test]
fn a_quoted_action_is_not_permission() {
    assert!(
        route(
            "Explain \"dispatch now\"",
            false,
            delegate("dispatch now"),
            1
        )
        .is_err()
    );
}
#[test]
fn a_bare_continuation_cannot_start_work() {
    assert!(route("Continue", true, delegate("Continue"), 2).is_err());
}

#[test]
fn a_unique_model_alias_does_not_disambiguate_a_user_alias() {
    let mut first = workspace("first", "C:/Client");
    first.aliases = vec!["shared".into(), "one".into()];
    let mut second = workspace("second", "C:/Service");
    second.aliases = vec!["shared".into()];
    assert!(choose(&[first, second], Some("one"), "Check shared").is_none());
}

#[test]
fn a_suggestion_must_not_execute_a_question_about_dispatch() {
    let text = "What does a new task do?";
    assert!(route(text, false, delegate("new task"), 1).is_err());
}

#[test]
fn an_explicit_prohibition_has_priority_over_a_proposed_plan() {
    let text = "Do not create a new task";
    assert!(route(text, false, delegate("create a new task"), 1).is_err());
}

#[test]
fn overlapping_occurrences_require_disambiguation() {
    assert_eq!(
        resolve(plan(json!([claim("aa", 0), claim("b", 1)])), "aaa; b"),
        Err(Invalid::Ambiguous)
    );
}
