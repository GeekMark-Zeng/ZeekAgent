use super::*;

fn launches(body: &str, builder: &str, observed: u8) -> Option<u8> {
    let (mut plan, mut facts, _) = execution();
    let source = format!(
        "import unittest, sys, subprocess\nclass Run(unittest.TestCase):\n{builder}    def test_save(self):\n        {}\n",
        body.replace('\n', "\n        ")
    );
    plan.snapshot
        .manifest
        .files
        .insert(TEST.into(), FileVersion::new(source.as_bytes(), false));
    facts.sources.insert(TEST.into(), source);
    let process = &mut facts.processes[0];
    let manifest = plan
        .snapshot
        .manifest
        .project(&process.input_paths)
        .unwrap();
    process.input_digest = manifest.digest();
    let ExecutionOutput::Command { stderr_digest, .. } = &process.output else {
        unreachable!()
    };
    let mark = launch_reference(process, stderr_digest, METHOD, ENTRY, observed);
    if let ExecutionOutput::Command { launch_refs, .. } = &mut process.output {
        launch_refs.insert(mark);
    }
    TestIndex::observe(&facts.processes[0], &manifest, &facts, Some(ENTRY))
        .get(TEST, METHOD)
        .map(|m| m.launches)
}

const INVOKE: &str = "subprocess.run([sys.executable, 'order.py'])";
const ASSERT: &str = "self.assertEqual(1, 1)";
const RELAUNCH: &str =
    "subprocess.run(self.build('one'))\nsubprocess.run(self.build('two'))\nself.assertEqual(1, 1)";

#[test]
fn duplicate_and_skipped_aliases_invalidate_the_same_test() {
    let logs = "test_save (test_benchmark.Run) ... ok\ntest_save (test_benchmark.Run.test_save) ... skipped 'later'\n";
    assert!(passing_unittests(logs).is_empty());
}

#[test]
fn description_continuation_preserves_the_native_observation_window() {
    let logs = "test_save (test_benchmark.Run)\r\nShort description ... ok\r\n";
    let interval = passing_unittests(logs)[METHOD];
    assert_eq!(&logs[interval.0..interval.1], " ... ");
}

#[test]
fn repeat_launch_is_limited_by_actual_native_observations() {
    let body = format!("{INVOKE}\n{INVOKE}\n{ASSERT}");
    assert_eq!(launches(&body, "", 1), Some(1));
}

#[test]
fn repeat_launch_is_limited_by_statically_reachable_calls() {
    let body = format!("{INVOKE}\n{ASSERT}\nreturn\n{INVOKE}");
    assert_eq!(launches(&body, "", 2), Some(1));
}

#[test]
fn a_verified_builder_can_append_named_options_and_the_positional_tail() {
    let builder = "    def build(self, *args, **options):\n        cmd = [sys.executable, 'order.py']\n        for k, v in options.items():\n            cmd += [k, v]\n        return cmd + list(args)\n";
    assert_eq!(launches(RELAUNCH, builder, 2), Some(2));
}

#[test]
fn reflective_access_invalidates_a_builder() {
    let builder = "    def build(self, *args):\n        cmd = [sys.executable, 'order.py']\n        vars()['cmd'].clear()\n        return cmd\n";
    assert_eq!(launches(RELAUNCH, builder, 2), Some(0));
}

#[test]
fn a_fixed_local_command_may_append_an_argument_list() {
    let body = format!(
        "cmd = [sys.executable, 'order.py']\ncmd += ['one']\nsubprocess.run(cmd)\n{ASSERT}"
    );
    assert_eq!(launches(&body, "", 1), Some(1));
}

#[test]
fn rebinding_a_command_invalidates_the_prefix() {
    let body = format!(
        "cmd = [sys.executable, 'order.py']\ncmd[1] = 'other.py'\nsubprocess.run(cmd)\n{ASSERT}"
    );
    assert_eq!(launches(&body, "", 1), Some(0));
}

#[test]
fn a_missing_synchronous_assertion_cannot_be_restart_proof() {
    assert_eq!(launches(INVOKE, "", 1).unwrap_or_default(), 0);
}

#[test]
fn untrusted_receipts_cannot_treat_a_noop_test_as_an_assertion() {
    assert!(launches("pass", "", 0).is_none());
}

#[test]
fn a_shadowed_receiver_does_not_prove_the_real_entry() {
    let builder = "    def build(self, *args):\n        return [sys.executable, 'order.py']\n";
    let body = format!("self = alternate\n{RELAUNCH}");
    assert_eq!(launches(&body, builder, 2).unwrap_or_default(), 0);
}

#[test]
fn native_observations_only_count_within_one_complete_method_interval() {
    let (_, facts, _) = execution();
    let record = &facts.processes[0];
    let ExecutionOutput::Command {
        stderr,
        stderr_digest,
        ..
    } = &record.output
    else {
        unreachable!()
    };
    let binder = LaunchBinding {
        run_id: &record.scope.run_id,
        generation: record.scope.generation,
        operation_id: &record.operation_id,
        invocation_id: &record.actor.invocation_id,
        process_id: &record.process_id,
        command_digest: &record.command_digest,
    };
    let (left, right) = passing_unittests(stderr)[METHOD];
    let refs = binder.references(
        stderr.as_bytes(),
        &[
            (ENTRY.into(), left, right),
            (ENTRY.into(), left - 1, right),
            (ENTRY.into(), left, right + 1),
            ("../outside.py".into(), left, right),
        ],
    );
    assert_eq!(
        refs,
        [launch_reference(record, stderr_digest, METHOD, ENTRY, 1)].into()
    );
}

#[test]
fn evidence_cannot_attribute_a_same_name_package_to_a_test_module() {
    let (plan, facts, _) = execution();
    let mut capture = plan.snapshot.manifest.clone();
    capture.files.insert(
        "test_benchmark/__init__.py".into(),
        FileVersion::new(STANDARD.as_bytes(), false),
    );
    let mut record = facts.processes[0].clone();
    record.input_paths = vec![".".into()];
    record.arguments["input_paths"] = json!(["."]);
    record.input_digest = capture.digest();
    record.command_digest = digest(&record.arguments);
    let actual = TestIndex::observe(&record, &capture, &facts, Some(ENTRY));
    assert!(actual.get(TEST, METHOD).is_none());
}
