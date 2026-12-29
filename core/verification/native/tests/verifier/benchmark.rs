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

const SCRIPT: &str = r#"import { performance } from 'node:perf_hooks';
import { save } from './order.mjs';
let completed = 0;
const started = performance.now();
for (let i = 0; i < 800; i++) completed += save(i);
const duration = (performance.now() - started) / 1000;
console.log(JSON.stringify({count: completed, latency: Number(duration.toFixed(3)), machine: 'test'}));
"#;

fn script_sample(source: &str, stdout: &str) -> (Plan, Facts, Value) {
    script_inputs(source, stdout, &["bench/throughput.mjs", "bench/order.mjs"])
}

fn script_inputs(source: &str, stdout: &str, inputs: &[&str]) -> (Plan, Facts, Value) {
    let (mut plan, mut facts, _) = execution();
    let script = "bench/throughput.mjs";
    plan.snapshot.manifest.directories.insert("bench".into());
    for (path, code) in [
        (
            "bench/order.mjs",
            "export const save = i => Number(i >= 0);",
        ),
        (script, source),
    ] {
        plan.snapshot
            .manifest
            .files
            .insert(path.into(), FileVersion::new(code.as_bytes(), false));
        facts.sources.insert(path.into(), code.into());
        plan.readable.insert(path.into());
    }
    let process = &mut facts.processes[0];
    process.input_paths = inputs.iter().map(|s| (*s).to_owned()).collect();
    process.arguments = json!({
        "program":"node", "argv":["throughput.mjs"], "cwd":"bench",
        "input_paths":process.input_paths,"timeout_seconds":120
    });
    process.command_digest = digest(&process.arguments);
    process.input_digest = plan
        .snapshot
        .manifest
        .project(&process.input_paths)
        .unwrap()
        .digest();
    process.capture_digest = digest(&json!([
        "closed-capture/1",
        plan.snapshot.capture_digest,
        process.input_paths
    ]));
    process.elapsed_ms = Some(23_125);
    process.output = ExecutionOutput::Command {
        stdout: stdout.into(),
        stdout_digest: bytes_digest(stdout.as_bytes()),
        stderr: String::new(),
        stderr_digest: bytes_digest(b""),
        launch_refs: Default::default(),
        complete: true,
    };
    facts.reusable.insert(process.process_id.clone());
    facts
        .current_views
        .insert(process.operation_id.clone(), process.capture_digest.clone());
    facts
        .action_digests
        .insert(process.operation_id.clone(), process.action_digest());
    let mut requested = process.arguments.clone();
    requested["timeout_seconds"] = json!(60);
    review(&mut plan, &mut facts, Role::Reviewer);
    (plan, facts, requested)
}

const METRICS: &str = "{\"count\":800,\"latency\":22.99,\"machine\":\"test\"}\n";

const WITH_BREAKDOWN: &str = r#"import { performance } from 'node:perf_hooks';
import { save } from './order.mjs';
const byType = { create: 0, change: 0 };
try {
    const start = performance.now();
    for (let i = 0; i < 800; i++) {
        save(i);
        byType[i % 2 ? 'create' : 'change']++;
    }
    const seconds = (performance.now() - start) / 1000;
    console.log(JSON.stringify({count: 800, seconds: Number(seconds.toFixed(3)), byType}));
} finally {}
"#;

#[test]
fn a_timed_script_with_per_operation_counts_can_reference_its_original_process() {
    let output = r#"{"count":800,"seconds":0.75,"byType":{"create":400,"change":400}}"#;
    let (mut plan, facts, request) = script_sample(WITH_BREAKDOWN, output);
    plan.observer = plan.developer.clone();
    let reference = select(&plan, &facts, &request, None).expect("one timed sample with counters");
    assert_eq!(reference.process_id, "p1");
    assert!(reference.reused_measurement && !reference.new_process_started);
}

#[test]
fn a_breakdown_cannot_carry_arbitrary_nested_data_or_replace_top_level_metrics() {
    for data in [
        json!({}),
        json!({"a": -1}),
        json!({"a": 0.5}),
        json!({"a": "1"}),
        json!({"a": true}),
        json!({"a": null}),
        json!({"a": {"b": 1}}),
        json!({" ": 1}),
        json!([1, 2]),
    ] {
        let output = json!({"count":800,"seconds":0.75,"byType":data}).to_string();
        let (plan, facts, request) = script_sample(WITH_BREAKDOWN, &output);
        assert!(select(&plan, &facts, &request, None).is_none(), "{output}");
    }
    let source = WITH_BREAKDOWN.replace("count: 800, ", "");
    let output = r#"{"seconds":0.75,"byType":{"create":400,"change":400}}"#;
    let (plan, facts, request) = script_sample(&source, output);
    assert!(select(&plan, &facts, &request, None).is_none());
}

fn unbound_measurement() -> (Plan, Facts) {
    let (mut plan, facts, _) = script_sample(SCRIPT, METRICS);
    let requirement = "Measure throughput with a reproducible benchmark and check the totals.";
    plan.observer = plan.developer.clone();
    plan.strategy = Strategy::Goal;
    plan.requires_independent = true;
    plan.changed_paths.insert("bench/throughput.mjs".into());
    plan.original.insert("message".into(), requirement.into());
    plan.passages[0].text = requirement.into();
    plan.passages[0].end = requirement.chars().count();
    plan.criteria[0].requirement = requirement.into();
    plan.criteria[0].id = plan.passages[0].criterion_id();
    plan.validate().unwrap();
    (plan, facts)
}

#[test]
fn a_plain_measurement_needs_a_named_check_before_the_first_goal_review() {
    let (plan, facts) = unbound_measurement();
    let missing = missing_evidence(&plan, &facts);
    assert_eq!(
        missing.measurements,
        ["bench/throughput.mjs".to_owned()].into()
    );
    assert!(matches!(
        missing.gap(),
        Some(ReadinessGap::ExecutionChecks {
            measurement: true,
            boundaries: false,
            ..
        })
    ));
}

#[test]
fn an_unbound_measurement_cannot_select_a_file_without_current_authority() {
    for case in [
        "read-only",
        "standard",
        "stale",
        "permission",
        "actor",
        "unchanged",
        "digest",
        "capture",
    ] {
        let (mut plan, mut facts) = unbound_measurement();
        match case {
            "read-only" => plan.developer.read_only = true,
            "standard" => plan.strategy = Strategy::Standard,
            "stale" => facts.processes[0].input_digest = bytes_digest(b"stale"),
            "permission" => facts.authorized.clear(),
            "actor" => review(&mut plan, &mut facts, Role::Reviewer),
            "unchanged" => plan.changed_paths.clear(),
            "digest" => facts
                .sources
                .get_mut("bench/throughput.mjs")
                .unwrap()
                .push(' '),
            _ => facts.current_views.clear(),
        }
        assert!(missing_evidence(&plan, &facts).gap().is_none(), "{case}");
    }
}

#[test]
fn a_scoped_directory_can_identify_the_same_closed_measurement() {
    let (plan, facts, request) = script_inputs(SCRIPT, METRICS, &["bench"]);
    let reference = select(&plan, &facts, &request, None).unwrap();
    assert_eq!(reference.process_id, "p1");
    assert!(!reference.new_process_started);
}

#[test]
fn directory_reuse_checks_every_file_and_current_access() {
    let (plan, facts, request) = script_inputs(SCRIPT, METRICS, &["bench"]);
    for changed in ["bench/order.mjs", "bench/new.mjs"] {
        let mut edited = plan.clone();
        edited.readable.insert(changed.into());
        edited
            .snapshot
            .manifest
            .files
            .insert(changed.into(), FileVersion::new(b"updated", false));
        assert!(select(&edited, &facts, &request, None).is_none());
    }
    let mut restricted = plan;
    restricted.readable.remove("bench/order.mjs");
    assert!(select(&restricted, &facts, &request, None).is_none());
}

#[test]
fn no_workspace_root_or_similar_name_can_nominate_a_script() {
    for inputs in [&["."], &["ben"], &["bench/orders"]] {
        let (_, _, mut request) = script_sample(SCRIPT, METRICS);
        request["input_paths"] = json!(inputs);
        assert!(!named_measurement(&request));
    }
}

#[test]
fn a_read_only_collector_can_reference_a_closed_script_measurement() {
    let (plan, facts, request) = script_sample(SCRIPT, METRICS);
    let sample = select(&plan, &facts, &request, None).expect("the original process is reusable");
    assert_eq!(sample.process_id, "p1");
    assert_eq!(
        sample.validation_snapshot_digest,
        facts.processes[0].input_digest
    );
    assert!(sample.reused_measurement && !sample.new_process_started);
}

#[test]
fn a_developer_receipt_requires_the_same_interpreter_flags() {
    let (plan, facts, mut request) = script_sample(SCRIPT, METRICS);
    request["argv"] = json!(["--no-warnings", "throughput.mjs"]);
    assert!(collected_script(&plan, &facts, &request, &facts.processes[0].input_paths).is_none());
}

#[test]
fn script_reuse_never_gives_the_collector_a_named_assertion() {
    let (plan, facts, request) = script_sample(SCRIPT, METRICS);
    let sample = select(&plan, &facts, &request, None).unwrap();
    let catalog = AssertionCatalog::observe(&plan, &facts, true).available();
    assert_eq!(catalog.as_array().unwrap().len(), 1);
    assert_eq!(catalog[0]["process_id"], sample.process_id);
    assert_eq!(catalog[0]["tests"], json!([]));
    assert!(catalog[0]["assertion_refs"].is_null());
}

#[test]
fn a_reference_collector_can_see_timing_and_counts_without_the_output_stream() {
    let (plan, facts, _) = script_sample(SCRIPT, METRICS);
    let catalog = AssertionCatalog::for_collection(&plan, &facts, true);
    let sample = &catalog[0]["recorded_measurement"];
    assert_eq!(sample["process_elapsed_ms"], 23_125);
    assert_eq!(sample["metrics"], json!({"count":800, "latency":22.99}));
    assert!(catalog[0]["tests"].as_array().unwrap().is_empty());
    assert!(catalog[0]["receipt_only"].as_bool().unwrap());
}

#[test]
fn a_later_failure_or_independent_measurement_requirement_hides_the_old_sample() {
    let (mut plan, mut facts, _) = script_sample(SCRIPT, METRICS);
    plan.strategy = Strategy::Goal;
    let rows = AssertionCatalog::for_collection(&plan, &facts, true);
    assert!(
        rows.as_array()
            .unwrap()
            .iter()
            .all(|row| row.get("recorded_measurement").is_none())
    );
    plan.strategy = Strategy::Standard;
    let mut failed = facts.processes[0].clone();
    failed.operation_id = "later_op".into();
    failed.process_id = "later_pid".into();
    failed.sequence += 1;
    failed.exit_code = Some(1);
    facts.processes.push(failed);
    let rows = AssertionCatalog::for_collection(&plan, &facts, true);
    assert!(
        rows.as_array()
            .unwrap()
            .iter()
            .all(|row| row.get("recorded_measurement").is_none())
    );
}

#[test]
fn explicit_remeasurement_of_a_script_never_substitutes_an_old_process() {
    let (plan, facts, request) = script_sample(SCRIPT, METRICS);
    for id in ["p1", "other"] {
        assert!(select(&plan, &facts, &request, Some(id)).is_none());
    }
}

#[test]
fn repeatable_deliverables_do_not_request_another_measurement() {
    for text in [
        "\u{63d0}\u{4f9b}\u{53ef}\u{91cd}\u{590d}\u{7684}\u{81ea}\u{52a8}\u{5316}\u{6d4b}\u{8bd5}\u{ff0c}\u{8bc4}\u{4f30}\u{541e}\u{5410}\u{91cf}\u{3002}",
        "\u{7f16}\u{5199}\u{53ef}\u{91cd}\u{590d}\u{8fd0}\u{884c}\u{7684}\u{57fa}\u{51c6}\u{6d4b}\u{8bd5}\u{3002}",
        "\u{63d0}\u{4f9b}\u{53ef}\u{91cd}\u{590d}\u{6267}\u{884c}\u{7684}\u{6d4b}\u{8bd5}\u{548c}\u{6587}\u{6863}\u{3002}",
    ] {
        let (mut plan, facts, request) = script_sample(SCRIPT, METRICS);
        plan.original.insert("message".into(), text.into());
        plan.passages[0].text = text.into();
        plan.passages[0].end = text.chars().count();
        plan.criteria[0].requirement = text.into();
        plan.criteria[0].id = plan.passages[0].criterion_id();
        plan.validate().unwrap();
        let measurement = select(&plan, &facts, &request, None).expect("existing result");
        assert!(measurement.reused_measurement && !measurement.new_process_started);
    }
}

#[test]
fn identifier_uniqueness_does_not_request_a_fresh_benchmark() {
    for (text, reusable) in [
        (
            "\u{5ba2}\u{6237}\u{7f16}\u{53f7}\u{4e00}\u{7ecf}\u{6210}\u{529f}\u{4f7f}\u{7528}\u{4e0d}\u{53ef}\u{590d}\u{7528}\u{3002}\u{5b9e}\u{6d4b}\u{541e}\u{5410}\u{7387}\u{3002}",
            true,
        ),
        (
            "\u{6bcf}\u{4e2a}\u{6807}\u{8bc6}\u{7b26}\u{5206}\u{914d}\u{540e}\u{4e0d}\u{5f97}\u{590d}\u{7528}\u{ff0c}\u{8fd0}\u{884c}\u{57fa}\u{51c6}\u{3002}",
            true,
        ),
        (
            "\u{8bb0}\u{5f55} ID \u{4e0d}\u{80fd}\u{590d}\u{7528}\u{3002}",
            true,
        ),
        (
            "\u{5ba2}\u{6237}\u{7f16}\u{53f7}\u{4e0d}\u{53ef}\u{590d}\u{7528}\u{3002}\u{8bf7}\u{91cd}\u{65b0}\u{6d4b}\u{91cf}\u{6027}\u{80fd}\u{3002}",
            false,
        ),
        (
            "\u{6807}\u{8bc6}\u{7b26}\u{4e0d}\u{53ef}\u{590d}\u{7528}\u{ff0c}\u{57fa}\u{51c6}\u{7ed3}\u{679c}\u{4e5f}\u{4e0d}\u{80fd}\u{590d}\u{7528}\u{3002}",
            false,
        ),
        (
            "\u{672c}\u{6b21}\u{6d4b}\u{91cf}\u{4e0d}\u{53ef}\u{590d}\u{7528}\u{3002}",
            false,
        ),
        ("\u{4e0d}\u{5f97}\u{590d}\u{7528}\u{3002}", false),
        (
            "\u{5206}\u{914d} ID \u{4e0d}\u{53ef}\u{590d}\u{7528}\u{4e4b}\u{524d}\u{7684}\u{6d4b}\u{8bd5}\u{7ed3}\u{679c}\u{3002}",
            false,
        ),
        (
            "\u{57fa}\u{51c6}\u{8fdb}\u{7a0b}\u{53f7}\u{4e0d}\u{53ef}\u{590d}\u{7528}\u{3002}",
            false,
        ),
    ] {
        let (mut plan, facts, request) = script_sample(SCRIPT, METRICS);
        plan.original.insert("message".into(), text.into());
        plan.passages[0].text = text.into();
        plan.passages[0].end = text.chars().count();
        plan.criteria[0].requirement = text.into();
        plan.criteria[0].id = plan.passages[0].criterion_id();
        plan.validate().unwrap();
        assert_eq!(
            select(&plan, &facts, &request, None).is_some(),
            reusable,
            "{text}"
        );
    }
}

#[test]
fn original_fresh_execution_instructions_override_a_matching_measurement() {
    for text in [
        "\u{53ef}\u{91cd}\u{590d}\u{7684}\u{81ea}\u{52a8}\u{5316}\u{6d4b}\u{8bd5}\u{ff0c}\u{53e6}\u{5916}\u{8bf7}\u{91cd}\u{65b0}\u{6d4b}\u{91cf}\u{541e}\u{5410}\u{91cf}\u{3002}",
        "\u{5148}\u{505a}\u{53ef}\u{91cd}\u{590d}\u{7684}\u{6d4b}\u{8bd5}\u{ff0c}\u{518d}\u{8fd0}\u{884c}\u{57fa}\u{51c6}\u{6d4b}\u{8bd5}\u{4e09}\u{6b21}\u{3002}",
        "\u{8bf7}\u{91cd}\u{590d}\u{8fd0}\u{884c}\u{81ea}\u{52a8}\u{5316}\u{6d4b}\u{8bd5}\u{3002}",
        "\u{4ea4}\u{4ed8}\u{53ef}\u{91cd}\u{590d}\u{7684}\u{81ea}\u{52a8}\u{5316}\u{6d4b}\u{8bd5}\u{ff0c}\u{7981}\u{6b62}\u{590d}\u{7528}\u{57fa}\u{51c6}\u{7ed3}\u{679c}\u{3002}",
        "\u{53ef}\u{91cd}\u{590d}\u{8fd0}\u{884c}\u{7684}\u{6d4b}\u{8bd5}\u{9700}\u{8981}\u{72ec}\u{7acb}\u{590d}\u{6838}\u{8005}\u{81ea}\u{884c}\u{6267}\u{884c}\u{3002}",
        "\u{63d0}\u{4f9b}\u{53ef}\u{91cd}\u{590d}\u{7684}\u{6d4b}\u{8bd5}\u{ff0c}\u{57fa}\u{51c6}\u{6d4b}\u{4e09}\u{6b21}\u{3002}",
        "Rerun this benchmark after measuring it.",
        "Repeat the performance tests.",
        "Each reviewer must run this script independently.",
        "Measure the benchmark three times.",
        "\u{8bf7}\u{91cd}\u{65b0}\u{6267}\u{884c}\u{57fa}\u{51c6}\u{6d4b}\u{8bd5}\u{3002}",
        "\u{91cd}\u{590d}\u{6027}\u{80fd}\u{6d4b}\u{8bd5}\u{5e76}\u{6bd4}\u{8f83}\u{7ed3}\u{679c}\u{3002}",
        "\u{4efb}\u{4f55}\u{590d}\u{6838}\u{90fd}\u{5fc5}\u{987b}\u{81ea}\u{884c}\u{6267}\u{884c}\u{3002}",
        "\u{6bcf}\u{8f6e}\u{6838}\u{5bf9}\u{90fd}\u{8981}\u{81ea}\u{5df1}\u{8fd0}\u{884c}\u{811a}\u{672c}\u{3002}",
        "\u{4e0d}\u{8981}\u{590d}\u{7528}\u{4e4b}\u{524d}\u{7684}\u{6d4b}\u{91cf}\u{7ed3}\u{679c}\u{3002}",
    ] {
        let (mut plan, facts, request) = script_sample(SCRIPT, METRICS);
        plan.original.insert("message".into(), text.into());
        plan.passages[0].text = text.into();
        plan.passages[0].end = text.chars().count();
        plan.criteria[0].requirement = text.into();
        plan.criteria[0].id = plan.passages[0].criterion_id();
        plan.validate().unwrap();
        assert!(select(&plan, &facts, &request, None).is_none(), "{text}");
    }
}

#[test]
fn clock_calls_do_not_turn_a_literal_report_into_a_measurement() {
    let source = SCRIPT.replace(
        "completed, latency: Number(duration.toFixed(3))",
        "800, latency: 22.99",
    );
    let (plan, facts, request) = script_sample(&source, METRICS);
    assert!(select(&plan, &facts, &request, None).is_none());
}

#[test]
fn script_collection_requires_independent_read_only_access_to_the_developers_process() {
    let (plan, facts, request) = script_sample(SCRIPT, METRICS);
    let mut changed = plan.clone();
    changed.observer.read_only = false;
    assert!(select(&changed, &facts, &request, None).is_none());
    changed = plan.clone();
    changed.observer.invocation_id = plan.developer.invocation_id.clone();
    assert!(select(&changed, &facts, &request, None).is_none());
    changed = plan.clone();
    changed.readable.remove("bench/order.mjs");
    assert!(select(&changed, &facts, &request, None).is_none());
    let mut missing = facts.clone();
    missing.reusable.clear();
    assert!(select(&plan, &missing, &request, None).is_none());
    missing = facts.clone();
    missing.authorized.clear();
    assert!(select(&plan, &missing, &request, None).is_none());
}

#[test]
fn a_script_cannot_replace_a_goal_or_a_final_review() {
    let (mut plan, facts, request) = script_sample(SCRIPT, METRICS);
    plan.strategy = Strategy::Goal;
    assert!(select(&plan, &facts, &request, None).is_none());
    plan.strategy = Strategy::Standard;
    plan.observer.role = Role::FinalReviewer;
    assert!(select(&plan, &facts, &request, None).is_none());
}

#[test]
fn new_failed_or_unconfirmed_measurements_keep_the_older_result_out_of_use() {
    let (plan, facts, request) = script_sample(SCRIPT, METRICS);
    for exit in [Some(1), None] {
        let mut latest = facts.clone();
        let mut newer = latest.processes[0].clone();
        newer.actor = plan.observer.clone();
        newer.sequence += 1;
        newer.process_id = "p2".into();
        newer.operation_id = "op2".into();
        newer.exit_code = exit;
        newer.completed = exit.is_some();
        latest.processes.push(newer);
        assert!(select(&plan, &latest, &request, None).is_none());
    }
}

#[test]
fn a_script_requires_the_same_scope_closed_files_policy_and_deadline() {
    let (plan, facts, request) = script_sample(SCRIPT, METRICS);
    let mut stale = plan.clone();
    stale.scope.generation += 1;
    assert!(select(&stale, &facts, &request, None).is_none());
    stale = plan.clone();
    stale.scope.permission_revision += 1;
    assert!(select(&stale, &facts, &request, None).is_none());
    stale = plan.clone();
    stale.snapshot.policy_digest = bytes_digest(b"changed");
    assert!(select(&stale, &facts, &request, None).is_none());
    stale = plan.clone();
    stale
        .snapshot
        .manifest
        .files
        .insert("bench/order.mjs".into(), FileVersion::new(b"edited", false));
    assert!(select(&stale, &facts, &request, None).is_none());
    let mut different = request.clone();
    different["cwd"] = json!("other");
    assert!(select(&plan, &facts, &different, None).is_none());
    different = request.clone();
    different["timeout_seconds"] = json!(23);
    assert!(select(&plan, &facts, &different, None).is_none());
}

#[test]
fn a_special_name_or_json_report_alone_is_not_a_measurement() {
    for source in [
        "console.log('{\"count\":800,\"latency\":22.99}');".into(),
        SCRIPT.replace("performance.now()", "0"),
        SCRIPT.replace("JSON.stringify", "String"),
        format!("import 'node:test';\n{SCRIPT}"),
        format!("{SCRIPT}\nfunction test_save() {{}}"),
        format!("/*{SCRIPT}*/"),
        SCRIPT.replace("Number(duration.toFixed(3))", "Number(started)"),
        SCRIPT.replace("from 'node:perf_hooks'", "from './untrusted.mjs'"),
        SCRIPT.replace("console.log", "if (false) console.log"),
    ] {
        let (plan, facts, request) = script_sample(&source, METRICS);
        assert!(select(&plan, &facts, &request, None).is_none(), "{source}");
    }
}

#[test]
fn only_an_intact_single_measurement_record_can_be_referenced() {
    for stdout in [
        "{}",
        "{\"a\":1,\"a\":2,\"b\":3}",
        "{\"a\":3",
        "2\n",
        "ok\n{}\n",
        "{\"a\":\"b\"}",
    ] {
        let (plan, facts, request) = script_sample(SCRIPT, stdout);
        assert!(select(&plan, &facts, &request, None).is_none(), "{stdout}");
    }
    let (plan, mut facts, request) = script_sample(SCRIPT, METRICS);
    if let ExecutionOutput::Command { complete, .. } = &mut facts.processes[0].output {
        *complete = false;
    }
    assert!(select(&plan, &facts, &request, None).is_none());
    if let ExecutionOutput::Command {
        complete, stdout, ..
    } = &mut facts.processes[0].output
    {
        *complete = true;
        *stdout = "{\"x\":3,\"y\":4}".into();
    }
    assert!(select(&plan, &facts, &request, None).is_none());
}

fn measured() -> (Plan, Facts, Value) {
    let (mut plan, mut facts, report) = execution();
    let source=STANDARD.replace("test_save","benchmark_throughput")
        .replace("assert.equal('a'.length, 1);","const start=performance.now(); let x=0; for(let i=0;i<1000;i++) x+=i; assert.equal(x,499500); assert.ok(performance.now()>=start);");
    let path = "throughput.test.mjs";
    plan.snapshot
        .manifest
        .files
        .insert(path.into(), FileVersion::new(source.as_bytes(), false));
    plan.readable.insert(path.into());
    facts.sources.insert(path.into(), source);
    let record = &mut facts.processes[0];
    record.arguments =
        json!({"program":"node","argv":["--test",path],"input_paths":[path],"timeout_seconds":100});
    record.command_digest = digest(&record.arguments);
    record.input_paths = vec![path.into()];
    record.input_digest = plan
        .snapshot
        .manifest
        .project(&record.input_paths)
        .unwrap()
        .digest();
    let stdout = "ok 1 - benchmark_throughput\n";
    record.output = ExecutionOutput::Command {
        stdout: stdout.into(),
        stdout_digest: bytes_digest(stdout.as_bytes()),
        stderr: String::new(),
        stderr_digest: bytes_digest(b""),
        complete: true,
        launch_refs: Default::default(),
    };
    facts
        .action_digests
        .insert(record.operation_id.clone(), record.action_digest());
    (plan, facts, report)
}

#[test]
fn a_named_suite_is_not_reusable_when_it_also_contains_unmeasured_tests() {
    let (mut plan, mut facts, _) = measured();
    let file = "throughput.test.mjs";
    let body = facts.sources.get_mut(file).unwrap();
    body.push_str("\ntest('functional',()=>assert.ok(true));\n");
    plan.snapshot
        .manifest
        .files
        .insert(file.into(), FileVersion::new(body.as_bytes(), false));
    let record = &mut facts.processes[0];
    record.input_digest = plan
        .snapshot
        .manifest
        .project(&record.input_paths)
        .unwrap()
        .digest();
    facts
        .action_digests
        .insert(record.operation_id.clone(), record.action_digest());
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn reordering_a_closed_script_input_set_can_reference_the_same_run() {
    let (plan, facts, mut requested) = script_sample(SCRIPT, METRICS);
    let record = &facts.processes[0];
    let mut inputs = record.input_paths.clone();
    inputs.reverse();
    requested["input_paths"] = json!(inputs);
    let sample = collected_script(&plan, &facts, &requested, &inputs).expect("same closed inputs");
    assert_eq!(sample.process_id, record.process_id);
    assert_eq!(sample.validation_snapshot_digest, record.input_digest);
    assert!(sample.reused_measurement && !sample.new_process_started);
}

#[test]
fn reordered_roots_do_not_allow_ambiguous_declarations_or_another_execution_contract() {
    let (plan, facts, mut requested) = script_sample(SCRIPT, METRICS);
    let original = &facts.processes[0].input_paths;
    let mut inputs = original.clone();
    inputs.reverse();
    requested["input_paths"] = json!(inputs);
    assert!(collected_script(&plan, &facts, &requested, original).is_none());
    for (key, value) in [
        ("argv", json!(["throughput.mjs", "extra"])),
        ("cwd", json!(".")),
        ("timeout_seconds", json!(23)),
        ("extra", json!("ignored")),
    ] {
        let mut altered = requested.clone();
        altered[key] = value;
        assert!(
            collected_script(&plan, &facts, &altered, &inputs).is_none(),
            "{key}"
        );
    }
    let mut goal = plan.clone();
    goal.strategy = Strategy::Goal;
    assert!(collected_script(&goal, &facts, &requested, &inputs).is_none());
    let mut stale = plan.clone();
    stale.scope.permission_revision += 1;
    assert!(collected_script(&stale, &facts, &requested, &inputs).is_none());
    for roots in [
        vec!["bench".to_owned()],
        vec![inputs[0].clone(), inputs[1].clone(), inputs[0].clone()],
    ] {
        requested["input_paths"] = json!(roots);
        assert!(collected_script(&plan, &facts, &requested, &roots).is_none());
    }
}

#[test]
fn a_newer_failed_run_with_the_same_reordered_files_also_supersedes_a_sample() {
    let (plan, mut facts, requested) = script_sample(SCRIPT, METRICS);
    let mut next = facts.processes[0].clone();
    next.input_paths.reverse();
    next.arguments["input_paths"] = json!(next.input_paths);
    next.command_digest = digest(&next.arguments);
    next.sequence += 1;
    next.process_id = "p2".into();
    next.operation_id = "op2".into();
    next.exit_code = Some(3);
    facts.processes.push(next);
    assert!(collected_script(&plan, &facts, &requested, &facts.processes[0].input_paths).is_none());
}

#[test]
fn reuse_retains_the_original_process_for_a_stricter_timeout() {
    let (plan, facts, _) = measured();
    let mut request = facts.processes[0].arguments.clone();
    request["timeout_seconds"] = json!(3);
    let reused = select(&plan, &facts, &request, None).unwrap();
    assert_eq!(reused.process_id, "p1");
    assert!(reused.reused_measurement);
    assert!(!reused.new_process_started);
}

#[test]
fn elapsed_time_must_fit_both_deadlines_strictly() {
    let (plan, facts, _) = measured();
    let mut request = facts.processes[0].arguments.clone();
    request["timeout_seconds"] = json!(2);
    assert!(select(&plan, &facts, &request, None).is_none());
}

#[test]
fn changing_a_tool_limit_does_not_change_the_original_request_digest() {
    let (plan, mut facts, _) = measured();
    facts.processes[0].arguments["timeout_seconds"] = json!(120);
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn remeasurement_only_accepts_the_latest_process_id() {
    let (plan, facts, _) = measured();
    let request = &facts.processes[0].arguments;
    assert!(select(&plan, &facts, request, Some("p1")).is_none());
    assert!(select(&plan, &facts, request, Some("earlier")).is_some());
}

#[test]
fn independent_review_never_reuses_a_developer_benchmark_as_a_new_measurement() {
    let (mut plan, mut facts, _) = measured();
    review(&mut plan, &mut facts, Role::Reviewer);
    facts.reusable.insert("p1".into());
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn a_newer_failure_cancels_earlier_benchmark_reuse() {
    let (plan, mut facts, _) = measured();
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
    let (plan, mut facts, _) = measured();
    let request = facts.processes[0].arguments.clone();
    for number in 2..=33 {
        let mut record = facts.processes[0].clone();
        record.sequence = number;
        record.operation_id = format!("op{number}");
        record.process_id = format!("p{number}");
        record.arguments["argv"][1] = json!("test_other");
        facts.processes.push(record);
    }
    assert!(select(&plan, &facts, &request, None).is_none());
    facts.processes.pop();
    assert!(select(&plan, &facts, &request, None).is_some());
}

#[test]
fn shared_capture_configuration_cannot_substitute_for_the_closed_view() {
    let (plan, mut facts, _) = measured();
    facts
        .current_views
        .insert("op1".into(), bytes_digest(b"new closed capture"));
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn changing_the_test_invalidates_the_benchmark() {
    let (mut plan, facts, _) = measured();
    plan.snapshot.manifest.files.insert(
        "throughput.test.mjs".into(),
        FileVersion::new(b"revised", false),
    );
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}

#[test]
fn mixed_quick_and_slow_tests_are_not_benchmarks() {
    let (plan, mut facts, _) = measured();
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
    let (mut plan, facts, _) = measured();
    plan.snapshot.environment_digest = bytes_digest(b"new toolchain");
    assert!(select(&plan, &facts, &facts.processes[0].arguments, None).is_none());
}
