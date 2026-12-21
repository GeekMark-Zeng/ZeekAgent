use super::*;

#[test]
fn quotes_across_observed_pages_report_physical_line_numbers() {
    let (plan, facts, candidate) = source();
    let check = assess(&plan, &facts, candidate).unwrap();
    assert_eq!(check.status, Status::Passed);
    assert_eq!(check.items[0].citations[0].label(), "README.md:2-3");
    assert_eq!(
        check.items[0].citations[0].operation_ids,
        ["read-1", "read-2"]
    );
    assert_eq!(check.source_bindings[0].observations, [0]);
}

#[test]
fn a_gap_between_reads_cannot_be_filled_from_the_blob() {
    let (plan, mut facts, candidate) = source();
    facts.reads[0].paired_success = false;
    assert!(matches!(
        assess(&plan, &facts, candidate),
        Err(Error::Citation)
    ));
}

#[test]
fn altered_page_cannot_be_used_even_if_the_source_matches() {
    let (plan, mut facts, candidate) = source();
    facts.reads[0].text = "Guesses are final.".into();
    assert!(matches!(
        assess(&plan, &facts, candidate),
        Err(Error::Citation)
    ));
}

#[test]
fn historical_read_without_current_permission_is_not_a_citation() {
    let (plan, mut facts, candidate) = source();
    facts.authorized.remove("read-2");
    assert!(matches!(
        assess(&plan, &facts, candidate),
        Err(Error::Citation)
    ));
}

#[test]
fn the_reviewer_must_see_the_original_pages_personally() {
    let (mut plan, facts, candidate) = source();
    plan.observer = persona(Role::Reviewer);
    plan.strategy = Strategy::Goal;
    assert!(matches!(
        assess(&plan, &facts, candidate),
        Err(Error::Citation)
    ));
}

#[test]
fn exact_quote_start_is_required_when_an_excerpt_is_ambiguous() {
    let (plan, facts, _) = source();
    let mut reference = SourceQuote {
        path: README.into(),
        quote: ".".into(),
        start_line: None,
    };
    assert!(matches!(
        locate_quote(&plan, &facts, &reference),
        Err(Error::Citation)
    ));
    reference.start_line = Some(3);
    assert_eq!(
        locate_quote(&plan, &facts, &reference).unwrap().label(),
        "README.md:3"
    );
}

#[test]
fn authored_line_references_cannot_override_trusted_locations() {
    let (plan, facts, mut candidate) = source();
    candidate["finding"] = json!("The description is found at README.md:1.");
    assert!(matches!(
        assess(&plan, &facts, candidate),
        Err(Error::Citation)
    ));
}

#[test]
fn freeform_read_only_inspection_cannot_bypass_the_quote_contract() {
    let (plan, facts, _) = source();
    let candidate = json!({
       "status":"passed","summary":"Read.","findings":[],"dependency_paths":[README],
       "affected_paths":[],"process_ids":[],"acceptance_items":[
        {"requirement":plan.passages[0].text,"status":"passed","evidence_kind":"inspection",
         "evidence":"Read the file.","dependency_paths":[README]}]
    });
    let result = assess(&plan, &facts, candidate).unwrap();
    assert!(result.reasons().contains(&Issue::Read));
}

#[test]
fn offsets_follow_unicode_characters_and_the_assigned_work_item() {
    let (mut plan, _, _) = source();
    let prefix = "\u{1f4da} ";
    plan.original.insert(
        "message".into(),
        format!("{prefix}{}", plan.passages[0].text),
    );
    plan.passages[0].start = 2;
    plan.passages[0].end += 2;
    let hash = plan.passages[0].criterion_id();
    plan.validate().unwrap();
    plan.passages[0].work_item_id = Some("other".into());
    assert_ne!(plan.passages[0].criterion_id(), hash);
    plan.passages[0].start = 3;
    assert_eq!(plan.validate(), Err(Error::Plan));
}

#[test]
fn a_separate_agenda_owner_cannot_claim_an_original_passage() {
    let (mut plan, _, _) = source();
    plan.owner = "someone_else".into();
    assert_eq!(plan.validate(), Err(Error::Plan));
}

#[test]
fn directory_listing_and_zero_exit_do_not_satisfy_a_behavioral_request() {
    let (mut plan, facts, candidate) = source();
    plan.passages[0].requires_execution = true;
    assert!(matches!(
        assess(&plan, &facts, candidate),
        Err(Error::Report)
    ));
}

#[test]
fn punctuation_is_not_an_acceptance_owner() {
    let (mut plan, _, _) = source();
    plan.passages[0].start = plan.passages[0].end - 1;
    plan.passages[0].text = "?".into();
    assert_eq!(plan.validate(), Err(Error::Plan));
}
