//! Only the current scoped, bound and actually observed test bodies can inform
//! pre-review suggestions. They never carry a positive acceptance decision.
use super::*;

fn observed(body: &str) -> (Plan, Facts) {
    let (mut plan, mut facts, _) = execution();
    let mut original =
        Requirements::for_turn("request", "Verify the ledger update.", &plan.owner, true).unwrap();
    original.protect(Strategy::Standard, false).unwrap();
    plan.requires_independent = original.requires_independent;
    plan.coverage = original.coverage;
    plan.original = original.original;
    plan.passages = original.passages;
    plan.changed_paths.insert(TEST.into());
    let script = STANDARD.replace("self.assertEqual(len('a'), 1)", body);
    plan.snapshot
        .manifest
        .files
        .insert(TEST.into(), FileVersion::new(script.as_bytes(), false));
    facts.sources.insert(TEST.into(), script);
    let receipt = &mut facts.processes[0];
    receipt.input_digest = plan
        .snapshot
        .manifest
        .project(&receipt.input_paths)
        .unwrap()
        .digest();
    facts
        .action_digests
        .insert(receipt.operation_id.clone(), receipt.action_digest());
    plan.validate().unwrap();
    (plan, facts)
}

#[test]
fn an_observed_rejection_is_not_a_check_on_the_next_state() {
    for script in [
        "self.assertFalse(change(bad))",
        "self.assertFalse(change(bad))\n        self.assertFalse(change(worse))",
        "self.assertTrue(change(good))",
        "self.assertNotEqual(a, b)\n        self.assertEqual(a, before)",
        "self.assertIs(change(bad), False)\n        self.assertEqual(False, change(worse))",
        "assert not change(bad)\n        def later():\n            assert change(good)",
    ] {
        let (p, f) = observed(script);
        assert!(missing_transition(&p, &f).contains(TEST), "{script}");
    }
}

#[test]
fn a_check_after_a_rejection_in_the_executed_test_needs_no_hint() {
    for script in [
        "self.assertFalse(change(bad))\n        self.assertEqual(load(), before)",
        "with self.assertRaises(ValueError):\n            change(bad)\n        self.assertTrue(change(good))",
        "assert not change(bad)\n        assert load() == before",
        "self.assertIs(change(bad), False)\n        self.assertEqual(change(good), after)",
        "self.assertEqual(False, change(bad))\n        self.assertEqual(load(), before)",
    ] {
        let (p, f) = observed(script);
        assert!(missing_transition(&p, &f).is_empty(), "{script}");
    }
}

#[test]
fn executed_process_rejection_then_a_new_success_does_not_repeat_the_developer_turn() {
    for (reject, success) in [
        (
            "self.assertEqual(failed.returncode, 2)",
            "self.assertEqual(ok.returncode, 0, ok.stderr)",
        ),
        (
            "self.assertNotEqual(0, failed.returncode)",
            "self.assertEqual(0, ok.returncode)",
        ),
        ("assert failed.returncode != 0", "assert ok.returncode == 0"),
        ("assert 7 == failed.returncode", "assert 0 == ok.returncode"),
    ] {
        let script = format!(
            "failed = self.apply(bad)\n        {reject}\n        self.assertEqual(failed.stdout, '')\n        \
             self.assertIn('invalid', failed.stderr)\n        ok = self.apply(good)\n        {success}"
        );
        let (plan, facts) = observed(&script);
        assert!(missing_transition(&plan, &facts).is_empty(), "{script}");
    }
}

#[test]
fn error_output_or_a_previous_command_is_not_a_post_failure_observation() {
    let rejection = "failed = invoke(bad)\n        self.assertEqual(failed.returncode, 2)";
    for text in [
        format!("{rejection}\n        self.assertEqual(failed.stdout, '')\n        self.assertIn('error', failed.stderr)"),
        format!("ok = invoke(good)\n        {rejection}\n        self.assertEqual(ok.returncode, 0)"),
        format!("{rejection}\n        ok = failed\n        assert ok.returncode == 0"),
        format!("{rejection}\n        next = invoke(bad)\n        self.assertEqual(next.returncode, 3)"),
        format!("{rejection}\n        ok = invoke(good)\n        return\n        assert ok.returncode == 0"),
        format!("{rejection}\n        ok = invoke(good)\n        ok = failed\n        assert ok.returncode == 0"),
        format!("{rejection}\n        ok = invoke(good)\n        assert ok.returncode == False"),
        "if flag:\n            failed = invoke(bad)\n            assert failed.returncode == 2\n        \
         else:\n            ok = invoke(good)\n            assert ok.returncode == 0".to_owned(),
    ] {
        let (plan, facts) = observed(&text);
        assert!(missing_transition(&plan, &facts).contains(TEST), "{text}");
    }
}

#[test]
fn an_unexecuted_or_different_method_cannot_supply_the_followup() {
    let (p, mut f) = observed(concat!(
        "assert not change(bad)\n",
        "    def test_other(self):\n        self.assertTrue(load())\n",
        "    def test_unused(self):\n        assert not change(bad)\n        assert change(good)",
    ));
    let ExecutionOutput::Command {
        stderr,
        stderr_digest,
        ..
    } = &mut f.processes[0].output
    else {
        unreachable!()
    };
    stderr.push_str("test_other (test_benchmark.Run.test_other) ... ok\n");
    *stderr_digest = bytes_digest(stderr.as_bytes());
    assert!(missing_transition(&p, &f).contains(TEST));
}

#[test]
fn unusable_receipts_cannot_trigger_an_extra_turn() {
    for reason in [
        "revoked",
        "stale",
        "failed",
        "foreign",
        "modified",
        "missing",
        "hidden",
        "truncated",
        "later_failure",
    ] {
        let (mut p, mut f) = observed("self.assertFalse(change(bad))");
        let row = &mut f.processes[0];
        match reason {
            "revoked" => f.authorized.clear(),
            "stale" => p.snapshot.environment_digest = bytes_digest(b"new"),
            "failed" => row.exit_code = Some(1),
            "foreign" => row.scope.generation += 1,
            "modified" => {
                f.sources.insert(TEST.into(), "replaced".into());
            }
            "missing" => f.processes.clear(),
            "hidden" => {
                p.readable.remove(TEST);
            }
            "truncated" => {
                if let ExecutionOutput::Command { complete, .. } = &mut row.output {
                    *complete = false;
                }
            }
            "later_failure" => {
                let mut failure = row.clone();
                failure.sequence += 1;
                failure.operation_id = "next".into();
                failure.process_id = "other".into();
                failure.exit_code = Some(1);
                f.processes.push(failure);
            }
            _ => unreachable!(),
        }
        assert!(missing_transition(&p, &f).is_empty(), "{reason}");
    }
}

#[test]
fn manual_or_unrelated_reviews_never_reopen_implementation() {
    for reason in [
        "manual",
        "read_only",
        "independent",
        "no_test_change",
        "no_risk",
        "no_repairs",
    ] {
        let (mut p, mut f) = observed("self.assertFalse(change(bad))");
        match reason {
            "manual" => p.automatic = false,
            "read_only" => {
                p.developer.read_only = true;
                p.observer = p.developer.clone();
            }
            "independent" => review(&mut p, &mut f, Role::Reviewer),
            "no_test_change" => p.changed_paths.clear(),
            "no_risk" => p.coverage.clear(),
            "no_repairs" => p.max_repairs = 0,
            _ => unreachable!(),
        }
        assert!(missing_transition(&p, &f).is_empty(), "{reason}");
    }
}
