//! Only the original assignment and independently recorded process observations
//! can disambiguate scripts in a multi-module Python delivery.
use serde_json::json;
use zeekagent_verification::*;

const REQUEST: &str = "Build a Python CLI and verify that saved items survive a restart.";
const TEST: &str = "store/test_orders.py";
const ENTRY: &str = "store/checkout.py";
const METHOD: &str = "test_orders.Orders.test_save";
const ORDERS: &str = r#"import unittest, sys, subprocess
from pathlib import Path
ROOT = Path(__file__).resolve().parent
class Orders(unittest.TestCase):
    def test_save(self):
        self.path = 'orders.db'
        cmd = [sys.executable, '-B', str(ROOT / 'checkout.py'), '--db', self.path]
        result = subprocess.run(cmd + ['save', 'book'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
"#;

fn project(instruction: &str, test: &str) -> (Plan, Facts) {
    let mut policy = Requirements::for_turn("message", instruction, "shop", true).unwrap();
    let mut facts = Facts::default();
    let mut manifest = Manifest {
        directories: ["store".into()].into(),
        ..Default::default()
    };
    for (key, body) in [
        (ENTRY, "import ledger\nledger.main()\n"),
        ("store/ledger.py", "def main(): print('done')\n"),
        ("store/benchmark.py", "print('measured')\n"),
        ("store/README.md", "Use the inventory command.\n"),
        (TEST, test),
    ] {
        manifest
            .files
            .insert(key.into(), FileVersion::new(body.as_bytes(), false));
        facts.sources.insert(key.into(), body.into());
    }
    let changed = manifest.files.keys().cloned().collect();
    policy.select_entry(&changed);
    let developer = Actor {
        actor_id: "author".into(),
        invocation_id: "build".into(),
        role: Role::Developer,
        read_only: false,
    };
    let plan = Plan {
        scope: RunScope {
            workspace_id: "shop".into(),
            session_id: "conversation".into(),
            working_copy_id: "copy".into(),
            run_id: "run".into(),
            generation: 1,
            development_id: Some("development".into()),
            permission_revision: 1,
            policy_revision: 1,
        },
        developer: developer.clone(),
        observer: developer,
        owner: policy.owner,
        strategy: Strategy::Standard,
        requires_process: policy.requires_process,
        requires_independent: policy.requires_independent,
        isolated: true,
        automatic: true,
        max_repairs: 2,
        readable: manifest.files.keys().cloned().collect(),
        changed_paths: changed,
        previous_versions: Default::default(),
        original: policy.original,
        passages: policy.passages,
        criteria: policy.criteria,
        coverage: policy.coverage,
        cli_entry: policy.cli_entry,
        post_recovery_write: Default::default(),
        snapshot: Snapshot {
            snapshot_id: "snapshot".into(),
            manifest,
            capture_digest: bytes_digest(b"settings"),
            policy_digest: bytes_digest(b"policy"),
            environment_digest: bytes_digest(b"runtime"),
        },
    };
    plan.validate().unwrap();
    (plan, facts)
}

fn record(plan: &Plan, facts: &mut Facts, method: &str, launches: &[&str]) {
    record_inputs(plan, facts, method, launches, vec!["store".to_owned()]);
}

fn record_inputs(
    plan: &Plan,
    facts: &mut Facts,
    method: &str,
    launches: &[&str],
    input_paths: Vec<String>,
) {
    let sequence = facts.processes.len() as u64 + 1;
    let process_id = format!("process{sequence}");
    let operation_id = format!("operation{sequence}");
    let args = json!({"program":"python","argv":["-B","-m","unittest","-v"],
        "cwd":"store","input_paths":input_paths,"timeout_seconds":30});
    let command_digest = digest(&args);
    let name = method.rsplit('.').next().unwrap();
    let stderr = format!("{name} ({method}) ... ok\n\nRan 1 test in 1.0s\n\nOK\n");
    let position = stderr.find(" ... ok").unwrap();
    let intervals = launches
        .iter()
        .map(|key| ((*key).to_owned(), position, position + 1))
        .collect::<Vec<_>>();
    let launch_refs = LaunchBinding {
        run_id: &plan.scope.run_id,
        generation: plan.scope.generation,
        invocation_id: &plan.observer.invocation_id,
        process_id: &process_id,
        operation_id: &operation_id,
        command_digest: &command_digest,
    }
    .references(stderr.as_bytes(), &intervals);
    let receipt = ProcessReceipt {
        scope: plan.scope.clone(),
        actor: plan.observer.clone(),
        operation_id,
        process_id,
        sequence,
        command_digest,
        arguments: args,
        before_snapshot_id: "closed".into(),
        after_snapshot_id: "closed".into(),
        input_digest: plan
            .snapshot
            .manifest
            .project(&input_paths)
            .unwrap()
            .digest(),
        input_paths,
        capture_digest: plan.snapshot.capture_digest.clone(),
        policy_digest: plan.snapshot.policy_digest.clone(),
        environment_digest: plan.snapshot.environment_digest.clone(),
        completed: true,
        exit_code: Some(0),
        elapsed_ms: Some(1000),
        reconciled: false,
        output: ExecutionOutput::Command {
            stderr_digest: bytes_digest(stderr.as_bytes()),
            stderr,
            stdout: String::new(),
            stdout_digest: bytes_digest(b""),
            complete: true,
            launch_refs,
        },
    };
    facts.authorized.insert(receipt.operation_id.clone());
    facts
        .action_digests
        .insert(receipt.operation_id.clone(), receipt.action_digest());
    facts.processes.push(receipt);
}

#[test]
fn a_verified_launch_disambiguates_a_nested_python_delivery() {
    let (plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    let proof = TestIndex::observe(
        &facts.processes[0],
        &plan.snapshot.manifest,
        &facts,
        Some(ENTRY),
    );
    assert_eq!(proof.get(TEST, METHOD).unwrap().launches, 1);
    assert_eq!(plan.cli_entry, None);
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn authentic_repeated_calls_to_one_entry_are_unambiguous() {
    let task = "\u{5b9e}\u{73b0} Python \u{547d}\u{4ee4}\u{884c}\u{5de5}\u{5177}\u{3002}";
    let (plan, mut facts) = project(task, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn a_recorded_helper_with_a_bound_interpreter_can_identify_an_arbitrarily_named_product() {
    let test = ORDERS.replace("def test_save(self):", "def invoke(self):")
        .replace("self.assertEqual(result.returncode, 0)",
                 "return result\n    def test_save(self):\n        self.assertEqual(self.invoke().returncode, 0)")
        .replace("checkout.py", "ledger.py");
    let (plan, mut facts) = project(REQUEST, &test);
    record(&plan, &mut facts, METHOD, &["store/ledger.py"]);
    assert_eq!(
        plan.observed_cli_entry(&facts).as_deref(),
        Some("store/ledger.py")
    );
}

#[test]
fn only_an_original_executable_cli_assignment_allows_observation() {
    for task in [
        "Implement a library.",
        "Build a library with no Python CLI.",
        "Do not include a CLI.",
        "Documentation for a CLI.",
        "Build the CLI and a web UI.",
        "Build a Python CLI and create a GUI.",
        "Build the CLI named elsewhere.py for inventory.",
        "Build a CLI using tools/old.py.",
        "Build a CLI invoked by python -m other.",
        "Build a CLI. A second entry is named foo.py.",
        "Read specs/cli/README.md.",
        "\u{5b9e}\u{73b0}\u{6807}\u{51c6}\u{8f93}\u{5165}\u{3002}",
    ] {
        let (mut plan, mut facts) = project(task, ORDERS);
        plan.cli_entry = None;
        record(&plan, &mut facts, METHOD, &[ENTRY]);
        assert!(plan.observed_cli_entry(&facts).is_none(), "{task}");
    }
}

#[test]
fn a_module_invocation_requires_launch_evidence_without_any_new_program_file() {
    for task in [
        "Test the CLI. Invoke it with python -m shop. Check state after restart.",
        "Run py -m shop and verify state after a restart.",
    ] {
        let (mut plan, _) = project(task, ORDERS);
        plan.changed_paths.clear();
        assert!(plan.requires_cli_launch(), "{task}");
    }
}

#[test]
fn a_witnessed_existing_entry_can_be_bound_when_only_tests_changed() {
    let (mut plan, mut facts) = project("Test the existing Python CLI after restart.", ORDERS);
    plan.changed_paths = [TEST.to_owned()].into();
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn an_unmodified_documentation_site_does_not_change_the_explicit_cli_test() {
    let (mut plan, mut facts) = project("Test the existing Python CLI after restart.", ORDERS);
    plan.changed_paths = [TEST.to_owned(), "store/benchmark.py".to_owned()].into();
    let manual = "index.html";
    plan.readable.insert(manual.into());
    plan.snapshot
        .manifest
        .files
        .insert(manual.into(), FileVersion::new(b"Manual", false));
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn a_hidden_existing_entry_cannot_be_nominated_by_a_test_receipt() {
    let (mut plan, mut facts) = project("Test the existing Python CLI after restart.", ORDERS);
    plan.changed_paths.clear();
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    plan.readable.remove(ENTRY);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn explicit_python_module_commands_take_precedence_over_observed_scripts() {
    for command in [
        "py -m other",
        "python.exe -m other",
        "python -u -m other",
        "py.exe -3.12 -B -m other.app",
        r#""C:\Program Files\Python\python.exe" -I -m other"#,
        "python3.12 -X utf8 -m other",
        "py -3 -W ignore -Bm other",
    ] {
        let task = format!("Build a CLI invoked by {command}.");
        let (plan, mut facts) = project(&task, ORDERS);
        record(&plan, &mut facts, METHOD, &[ENTRY]);
        assert!(!plan.permits_cli_inference(), "{command}");
        assert!(plan.observed_cli_entry(&facts).is_none(), "{command}");
    }
}

#[test]
fn the_requested_test_runner_is_not_the_application_entry() {
    for runner in ["python -B", "py.exe -3.12", "python.exe -u -B"] {
        let task = format!("Build a Python CLI without a GUI. Run {runner} -m unittest -v.");
        let (plan, mut facts) = project(&task, ORDERS);
        assert!(plan.permits_cli_inference());
        record(&plan, &mut facts, METHOD, &[ENTRY]);
        assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
    }
}

#[test]
fn a_second_interface_cannot_be_certified_by_a_python_launch() {
    let (plan, mut facts) = project("Implement both a CLI and a UI for the shop.", ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_different_developer_identity_cannot_observe_the_same_assignment() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    plan.observer.actor_id = "different".into();
    plan.observer.invocation_id = "other".into();
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn an_inline_runner_cannot_reuse_the_name_of_a_real_test() {
    let (plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    let run = &mut facts.processes[0];
    run.arguments["argv"] = json!(["-B", "-c", "import unittest; unittest.main(verbosity=2)"]);
    facts
        .action_digests
        .insert(run.operation_id.clone(), run.action_digest());
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn unresolved_effects_exclude_inference_even_with_a_previous_receipt() {
    let (plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    facts.unresolved_failures.insert("unsettled".into());
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_recorded_launch_cannot_override_a_frozen_or_conventional_assignment() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    plan.cli_entry = Some("store/ledger.py".into());
    assert!(plan.observed_cli_entry(&facts).is_none());
    plan.cli_entry = None;
    plan.changed_paths.insert("store/__main__.py".into());
    assert!(plan.observed_cli_entry(&facts).is_none());
    plan.changed_paths.insert("other/__main__.py".into());
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn changed_ui_files_exclude_cli_disambiguation() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    plan.changed_paths.insert("store/page.TSX".into());
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_verified_entry_outside_the_change_set_cannot_be_selected() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    plan.changed_paths.remove(ENTRY);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn two_reachable_entries_in_one_test_cannot_elect_the_first() {
    let source = format!(
        "{ORDERS}        result = subprocess.run([sys.executable, str(ROOT / 'ledger.py')])\n        self.assertEqual(result.returncode, 0)\n"
    );
    let (plan, mut facts) = project(REQUEST, &source);
    record(&plan, &mut facts, METHOD, &[ENTRY, "store/ledger.py"]);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_second_successful_receipt_can_make_a_previous_assignment_ambiguous() {
    let source = format!(
        "{ORDERS}    def test_load(self):\n        result = subprocess.run([sys.executable, str(ROOT / 'ledger.py')])\n        self.assertEqual(result.returncode, 0)\n"
    );
    for from_review in [false, true] {
        let (mut plan, mut facts) = project(REQUEST, &source);
        record(&plan, &mut facts, METHOD, &[ENTRY]);
        if from_review {
            plan.observer = reviewer();
        }
        record(
            &plan,
            &mut facts,
            "test_orders.Orders.test_load",
            &["store/ledger.py"],
        );
        if from_review {
            facts.reusable.insert(facts.processes[1].process_id.clone());
            plan.observer = plan.developer.clone();
        }
        assert!(plan.observed_cli_entry(&facts).is_none());
    }
}

#[test]
fn unexplained_children_cannot_be_ignored() {
    let (plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY, "scratch/unknown.py"]);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_dedicated_measurement_cannot_be_the_only_entry_witness() {
    let source = ORDERS.replace("test_save", "test_throughput");
    let (plan, mut facts) = project(REQUEST, &source);
    record(
        &plan,
        &mut facts,
        "test_orders.Orders.test_throughput",
        &[ENTRY],
    );
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn temporary_or_benchmark_entries_do_not_become_the_product() {
    for shadow in [
        "tmp_orders.py",
        "scratch.py",
        "benchmark.py",
        "test_sample.py",
        "__init__.py",
    ] {
        let source = ORDERS.replace("checkout.py", shadow);
        let (mut plan, mut facts) = project(REQUEST, &source);
        let path = format!("store/{shadow}");
        let content = "print(123)\n";
        plan.snapshot
            .manifest
            .files
            .insert(path.clone(), FileVersion::new(content.as_bytes(), false));
        facts.sources.insert(path.clone(), content.into());
        plan.readable.insert(path.clone());
        plan.changed_paths.insert(path.clone());
        record(&plan, &mut facts, METHOD, &[&path]);
        assert!(plan.observed_cli_entry(&facts).is_none(), "{shadow}");
    }
}

#[test]
fn an_observed_child_must_be_reachable_from_the_named_method_with_an_assertion() {
    for source in [
        ORDERS.replace("checkout.py", "ledger.py"),
        ORDERS.replace("result = subprocess", "return\n        result = subprocess"),
        ORDERS.replace(
            "self.assertEqual(result.returncode, 0)",
            "print(result.returncode)",
        ),
        ORDERS.replace("test_save", "test_read"),
    ] {
        let (plan, mut facts) = project(REQUEST, &source);
        record(&plan, &mut facts, METHOD, &[ENTRY]);
        assert!(plan.observed_cli_entry(&facts).is_none());
    }
}

#[test]
fn an_unobserved_launch_in_the_test_source_is_insufficient() {
    let (plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[]);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn revoked_access_to_either_the_receipt_or_its_inputs_excludes_it() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    let mut revoked = facts.clone();
    revoked.authorized.clear();
    assert!(plan.observed_cli_entry(&revoked).is_none());
    plan.readable.remove(ENTRY);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_different_generation_cannot_supply_an_entry() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    plan.scope.generation += 1;
    assert!(plan.observed_cli_entry(&facts).is_none());
}

fn reviewer() -> Actor {
    Actor {
        actor_id: "checker".into(),
        invocation_id: "inspect".into(),
        role: Role::Reviewer,
        read_only: true,
    }
}

#[test]
fn evidence_owned_by_another_actor_requires_explicit_reuse() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    plan.observer = reviewer();
    assert!(plan.observed_cli_entry(&facts).is_none());
    facts.reusable.insert(facts.processes[0].process_id.clone());
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn a_reusable_review_cannot_nominate_the_entry_on_its_own() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    plan.observer = reviewer();
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    facts.reusable.insert(facts.processes[0].process_id.clone());
    plan.observer = plan.developer.clone();
    assert!(plan.observed_cli_entry(&facts).is_none());
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn failed_truncated_or_reconciled_runs_do_not_supply_a_verified_entry() {
    let (plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    for variant in 0..4 {
        let mut changed = facts.clone();
        let receipt = &mut changed.processes[0];
        match variant {
            0 => receipt.exit_code = Some(1),
            1 => receipt.completed = false,
            2 => receipt.reconciled = true,
            _ => {
                let ExecutionOutput::Command { complete, .. } = &mut receipt.output else {
                    unreachable!()
                };
                *complete = false;
            }
        }
        assert!(plan.observed_cli_entry(&changed).is_none());
    }
}

#[test]
fn a_later_failed_repetition_invalidates_earlier_launches() {
    let (plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    record(&plan, &mut facts, METHOD, &[]);
    facts.processes[1].exit_code = Some(1);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

fn removed_input() -> (Plan, Facts) {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    let old = "store/archived.py";
    let source = "flags = False\n";
    let version = FileVersion::new(source.as_bytes(), false);
    plan.snapshot
        .manifest
        .files
        .insert(old.into(), version.clone());
    plan.readable.insert(old.into());
    facts.sources.insert(old.into(), source.into());
    plan.observer = reviewer();
    let inputs = [old, ENTRY, TEST].into_iter().map(String::from).collect();
    record_inputs(&plan, &mut facts, METHOD, &[ENTRY], inputs);
    facts.reusable.insert(facts.processes[0].process_id.clone());
    plan.observer = plan.developer.clone();
    plan.previous_versions.insert(old.into(), version.digest);
    plan.changed_paths.insert(old.into());
    plan.snapshot.manifest.files.remove(old);
    plan.readable.remove(old);
    facts.sources.remove(old);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    (plan, facts)
}

#[test]
fn an_explicitly_removed_input_is_retired_only_by_a_new_matching_developer_launch() {
    let (plan, facts) = removed_input();
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn an_unexplained_missing_file_still_blocks_a_new_nomination() {
    let (mut plan, facts) = removed_input();
    plan.previous_versions.clear();
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_missing_input_does_not_excuse_an_unauthorized_receipt() {
    let (plan, mut facts) = removed_input();
    facts.authorized.remove(&facts.processes[0].operation_id);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_deleted_file_does_not_turn_an_older_launch_into_a_refresh() {
    let (plan, mut facts) = removed_input();
    facts.processes[0].sequence = 3;
    assert!(plan.observed_cli_entry(&facts).is_none());
}

fn earlier_reviewer() -> (Plan, Facts) {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    plan.observer = reviewer();
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    facts.reusable.insert(facts.processes[0].process_id.clone());
    plan.observer = plan.developer.clone();
    let path = "store/ledger.py";
    let update = "def main(): print('saved')\n";
    plan.snapshot
        .manifest
        .files
        .insert(path.into(), FileVersion::new(update.as_bytes(), false));
    facts.sources.insert(path.into(), update.into());
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    (plan, facts)
}

#[test]
fn an_inconsistent_current_input_list_is_not_an_earlier_version() {
    let (plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    let prior = &mut facts.processes[0];
    prior.arguments["input_paths"] = json!(["store/ledger.py"]);
    facts
        .action_digests
        .insert(prior.operation_id.clone(), prior.action_digest());
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_superseded_review_does_not_prevent_the_first_developer_launch_after_repair() {
    let (plan, facts) = earlier_reviewer();
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn the_prior_reviewer_must_still_be_authorized_before_excluding_outdated_inputs() {
    let (plan, mut facts) = earlier_reviewer();
    facts.reusable.clear();
    assert!(plan.observed_cli_entry(&facts).is_none());
}

fn refreshed_suite() -> (Plan, Facts) {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    let path = "store/README.md";
    let body = "Revised instructions.\n";
    plan.snapshot
        .manifest
        .files
        .insert(path.into(), FileVersion::new(body.as_bytes(), false));
    facts.sources.insert(path.into(), body.into());
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    (plan, facts)
}

#[test]
fn rerunning_the_same_suite_after_documentation_edits_binds_the_current_entry() {
    let (plan, facts) = refreshed_suite();
    assert_eq!(plan.observed_cli_entry(&facts).as_deref(), Some(ENTRY));
}

#[test]
fn an_older_receipt_cannot_substitute_for_an_unauthorized_rerun() {
    let (plan, mut facts) = refreshed_suite();
    facts.authorized.remove(&facts.processes[1].operation_id);
    assert!(plan.observed_cli_entry(&facts).is_none());
}

#[test]
fn a_different_entry_version_invalidates_the_closed_inputs() {
    let (mut plan, mut facts) = project(REQUEST, ORDERS);
    record(&plan, &mut facts, METHOD, &[ENTRY]);
    plan.snapshot
        .manifest
        .files
        .insert(ENTRY.into(), FileVersion::new(b"print(2)\n", false));
    assert!(plan.observed_cli_entry(&facts).is_none());
}
