use super::*;

fn select(
    plan: &Plan,
    facts: &Facts,
    request: &Value,
    sample: Option<&str>,
) -> Option<Measurement> {
    reuse_measurement(
        plan,
        facts,
        request,
        &facts.processes[0].input_paths,
        &plan.snapshot.environment_digest,
        sample,
    )
}

#[test]
fn reuse_retains_the_original_process_for_a_stricter_timeout() {
    let (plan, facts, _) = execution();
    let mut request = facts.processes[0].arguments.clone();
    request["timeout_seconds"] = json!(3);
    let reused = select(&plan, &facts, &request, None).unwrap();
    assert_eq!(reused.process_id, "p1");
    assert!(reused.reused_measurement);
    assert!(!reused.new_process_started);
}

#[test]
fn elapsed_time_must_fit_both_deadlines_strictly() {
    let (plan, facts, _) = execution();
    let mut request = facts.processes[0].arguments.clone();
    request["timeout_seconds"] = json!(2);
    assert!(select(&plan, &facts, &request, None).is_none());
}

#[test]
fn changing_a_tool_limit_does_not_change_the_original_request_digest() {
    let (plan, mut facts, _) = execution();
    facts.processes[0].arguments["timeout_seconds"] = json!(120);
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn remeasurement_only_accepts_the_latest_process_id() {
    let (plan, facts, _) = execution();
    let request = &facts.processes[0].arguments;
    assert!(select(&plan, &facts, request, Some("p1")).is_none());
    assert!(select(&plan, &facts, request, Some("earlier")).is_some());
}

#[test]
fn independent_review_never_reuses_a_developer_benchmark_as_a_new_measurement() {
    let (mut plan, mut facts, _) = execution();
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn a_newer_failure_cancels_earlier_benchmark_reuse() {
    let (plan, mut facts, _) = execution();
    let mut rejected = facts.processes[0].clone();
    rejected.operation_id = "op2".into();
    rejected.process_id = "p2".into();
    rejected.sequence = 2;
    rejected.exit_code = Some(1);
    facts.processes.push(rejected);
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn only_the_latest_thirty_two_compatible_measurements_are_considered() {
    let (plan, mut facts, _) = execution();
    let request = facts.processes[0].arguments.clone();
    for number in 2..=33 {
        let mut record = facts.processes[0].clone();
        record.sequence = number;
        record.operation_id = format!("op{number}");
        record.process_id = format!("p{number}");
        record.arguments["argv"][4] = json!("test_other");
        facts.processes.push(record);
    }
    assert!(select(&plan, &facts, &request, None).is_none());
    facts.processes.pop();
    assert!(select(&plan, &facts, &request, None).is_some());
}

#[test]
fn shared_capture_configuration_cannot_substitute_for_the_closed_view() {
    let (plan, mut facts, _) = execution();
    facts
        .current_views
        .insert("op1".into(), bytes_digest(b"new closed capture"));
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn changing_the_test_invalidates_the_benchmark() {
    let (mut plan, facts, _) = execution();
    plan.snapshot
        .manifest
        .files
        .insert(TEST.into(), FileVersion::new(b"revised", false));
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn mixed_quick_and_slow_tests_are_not_benchmarks() {
    let (plan, mut facts, _) = execution();
    let record = &mut facts.processes[0];
    record.arguments["argv"]
        .as_array_mut()
        .unwrap()
        .push(json!("test_quick"));
    facts
        .action_digests
        .insert(record.operation_id.clone(), record.action_digest());
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn changing_the_environment_disallows_reuse() {
    let (mut plan, facts, _) = execution();
    plan.snapshot.environment_digest = bytes_digest(b"new toolchain");
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}
