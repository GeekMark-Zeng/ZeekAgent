use super::*;

fn suite(names: &[&str]) -> (Plan, Facts) {
    let (mut plan, mut facts, _) = execution();
    let path = "input.test.mjs";
    plan.requires_independent = true;
    plan.cli_entry = None;
    plan.coverage = ["input_types", "accepted_transition", "failure_recovery"]
        .into_iter()
        .map(|id| Coverage {
            id: id.into(),
            requirement: format!("Check {id}"),
            browser_required: false,
            inspection_allowed: false,
        })
        .collect();
    let mut code =
        "import {test} from 'node:test';\nimport assert from 'node:assert/strict';\n".to_owned();
    let mut stdout = String::new();
    for (i, name) in names.iter().enumerate() {
        code.push_str(&format!(
            "test('{name}', () => assert.equal({i} + 1, {}));\n",
            i + 1
        ));
        stdout.push_str(&format!("\u{2714} {name} (1ms)\n"));
    }
    plan.changed_paths = [path.to_owned()].into();
    plan.readable.insert(path.to_owned());
    plan.snapshot
        .manifest
        .files
        .insert(path.into(), FileVersion::new(code.as_bytes(), false));
    facts.sources.insert(path.to_owned(), code);
    let process = &mut facts.processes[0];
    process.input_paths = vec![path.to_owned()];
    process.input_digest = plan
        .snapshot
        .manifest
        .project(&process.input_paths)
        .unwrap()
        .digest();
    process.arguments = json!({"program":"node","argv":["--test",path],"input_paths":[path]});
    process.command_digest = digest(&process.arguments);
    process.output = ExecutionOutput::Command {
        stdout_digest: bytes_digest(stdout.as_bytes()),
        stdout,
        stderr: String::new(),
        stderr_digest: bytes_digest(b""),
        complete: true,
        launch_refs: Default::default(),
    };
    facts
        .action_digests
        .insert(process.operation_id.clone(), process.action_digest());
    assert!(plan.validate().is_ok());
    (plan, facts)
}

#[test]
fn a_goal_cli_needs_real_launches_for_named_semantic_boundary_checks() {
    let (mut plan, facts, _) = execution();
    plan.strategy = Strategy::Goal;
    plan.requires_independent = true;
    plan.changed_paths.insert(TEST.to_owned());
    plan.criteria[0].kind = Kind::DataSemantics;
    plan.validate().unwrap();
    assert!(missing_evidence(&plan, &facts).gap().is_some());
}

#[test]
fn two_cli_test_names_suppress_the_reminder_only_with_bound_child_launches() {
    let (mut plan, mut facts, _) = execution();
    plan.strategy = Strategy::Goal;
    plan.requires_independent = true;
    plan.changed_paths.insert(TEST.into());
    plan.criteria[0].kind = Kind::DataSemantics;
    let suite = r#"import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {resolve} from 'node:path';
const cli = resolve('order.mjs');
test('accept', () => assert.equal(spawnSync(process.execPath,[cli,'1']).status,0));
test('reject', () => assert.equal(spawnSync(process.execPath,[cli,'0']).status,1));
"#;
    plan.snapshot
        .manifest
        .files
        .insert(TEST.into(), FileVersion::new(suite.as_bytes(), false));
    facts.sources.insert(TEST.into(), suite.into());
    let stdout = "ok 1 - accept\nok 2 - reject\n";
    for count in [0, 1, 2] {
        let process = &mut facts.processes[0];
        process.input_digest = plan
            .snapshot
            .manifest
            .project(&process.input_paths)
            .unwrap()
            .digest();
        process.output = ExecutionOutput::Command {
            launch_refs: super::command::node_refs(process, stdout, TEST, ENTRY, count),
            stdout_digest: bytes_digest(stdout.as_bytes()),
            stdout: stdout.into(),
            stderr: String::new(),
            stderr_digest: bytes_digest(b""),
            complete: true,
        };
        facts
            .action_digests
            .insert(process.operation_id.clone(), process.action_digest());
        let missing = missing_evidence(&plan, &facts);
        assert_eq!(
            missing.cli_boundaries.contains(TEST),
            count < 2,
            "{count} launch references"
        );
    }
}

#[test]
fn rerunning_one_named_check_cannot_supply_three_distinct_witnesses() {
    let (plan, mut facts) = suite(&["several behaviors in one test"]);
    for id in ["p2", "p3"] {
        let mut repeat = facts.processes[0].clone();
        repeat.operation_id = format!("op-{id}");
        repeat.process_id = id.into();
        repeat.sequence += facts.processes.len() as u64;
        facts.authorized.insert(repeat.operation_id.clone());
        facts
            .action_digests
            .insert(repeat.operation_id.clone(), repeat.action_digest());
        facts.processes.push(repeat);
    }
    assert_eq!(missing_evidence(&plan, &facts).distinct_checks.len(), 1);
}

#[test]
fn a_transition_reminder_must_preserve_a_simultaneous_shortage_of_distinct_checks() {
    let (plan, facts) = suite(&["reject"]);
    let needed = missing_evidence(&plan, &facts);
    assert!(!needed.transition.is_empty());
    assert!(!needed.distinct_checks.is_empty());
    assert_eq!(
        needed.gap(),
        Some(ReadinessGap::DistinctChecks {
            transition: true,
            cli_retries: false
        })
    );
}

#[test]
fn three_current_names_do_not_require_another_pass_over_a_complete_suite() {
    let (plan, facts) = suite(&["reject", "save", "recover"]);
    assert!(missing_evidence(&plan, &facts).distinct_checks.is_empty());
}

#[test]
fn inspectable_dimensions_do_not_always_need_extra_execution() {
    let (mut plan, facts) = suite(&["reject", "recover"]);
    plan.coverage[1].inspection_allowed = true;
    assert!(missing_evidence(&plan, &facts).distinct_checks.is_empty());
}

#[test]
fn revoked_or_stale_proofs_never_request_changes_to_an_inaccessible_test() {
    let (plan, mut facts) = suite(&["reject"]);
    facts.authorized.clear();
    assert!(missing_evidence(&plan, &facts).distinct_checks.is_empty());
}

fn custom_suite(runner: &[&str]) -> (Plan, Facts) {
    let (mut plan, mut facts) = suite(&[]);
    let path = "input.test.mjs";
    let source = concat!(
        "import assert from 'node:assert/strict';\n",
        "const run = (name, f) => { f(); console.log('PASS '+name); };\n",
        "run('reject', () => assert.throws(() => JSON.parse('bad')));\n"
    );
    plan.snapshot
        .manifest
        .files
        .insert(path.into(), FileVersion::new(source.as_bytes(), false));
    facts.sources.insert(path.into(), source.into());
    let receipt = &mut facts.processes[0];
    receipt.arguments["argv"] = json!(runner);
    receipt.command_digest = digest(&receipt.arguments);
    receipt.input_digest = plan
        .snapshot
        .manifest
        .project(&receipt.input_paths)
        .unwrap()
        .digest();
    let ExecutionOutput::Command {
        stdout,
        stdout_digest,
        ..
    } = &mut receipt.output
    else {
        unreachable!();
    };
    *stdout = "PASS reject\n".into();
    *stdout_digest = bytes_digest(stdout.as_bytes());
    facts
        .action_digests
        .insert(receipt.operation_id.clone(), receipt.action_digest());
    (plan, facts)
}

#[test]
fn a_successful_unindexed_node_suite_is_a_readiness_gap_and_never_a_witness() {
    for args in [vec!["./input.test.mjs"], vec!["--test", "input.test.mjs"]] {
        let (plan, facts) = custom_suite(&args);
        let catalog = AssertionCatalog::observe(&plan, &facts, true).available();
        assert_eq!(catalog[0]["receipt_only"], true);
        assert!(catalog[0]["reason"].as_str().unwrap().contains("node:test"));
        assert_eq!(
            missing_evidence(&plan, &facts).distinct_checks,
            ["input.test.mjs".to_owned()].into(),
            "{args:?}"
        );
    }
}

#[test]
fn a_direct_script_requires_a_current_authorized_test_to_request_review_preparation() {
    for reason in [
        "stale",
        "hidden",
        "unknown",
        "withdrawn",
        "modified",
        "unchanged",
        "foreign",
        "other",
    ] {
        let (mut plan, mut facts) = custom_suite(&["input.test.mjs"]);
        match reason {
            "stale" => plan.snapshot.environment_digest = bytes_digest(b"changed"),
            "hidden" => {
                plan.readable.remove("input.test.mjs");
            }
            "unknown" => facts.processes[0].completed = false,
            "withdrawn" => facts.authorized.clear(),
            "modified" => {
                facts
                    .sources
                    .insert("input.test.mjs".into(), "different".into());
            }
            "unchanged" => plan.changed_paths.clear(),
            "foreign" => facts.processes[0].scope.generation += 1,
            "other" => (plan, facts) = custom_suite(&["benchmark.mjs"]),
            _ => unreachable!(),
        }
        assert!(missing_evidence(&plan, &facts).gap().is_none(), "{reason}");
    }
}
