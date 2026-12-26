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

fn retry_plan() -> (Plan, Facts) {
    let (mut plan, facts, _) = execution();
    let rule = "Handle idempotent retries using the same key.";
    plan.original.insert("message".into(), rule.into());
    plan.passages[0].text = rule.into();
    plan.passages[0].end = rule.len();
    plan.criteria[0].id = plan.passages[0].criterion_id();
    plan.criteria[0].requirement = rule.into();
    plan.requires_independent = true;
    plan.changed_paths.insert(TEST.into());
    plan.validate().unwrap();
    (plan, facts)
}

fn documented_after_test() -> (Plan, Facts) {
    let (mut plan, mut facts) = retry_plan();
    let mut earlier = plan.snapshot.manifest.clone();
    earlier.files.remove(README).unwrap();
    plan.changed_paths.insert(README.into());
    let row = &mut facts.processes[0];
    row.input_paths = vec![".".into()];
    row.arguments["input_paths"] = json!(row.input_paths);
    row.command_digest = digest(&row.arguments);
    row.input_digest = earlier.project(&row.input_paths).unwrap().digest();
    facts
        .action_digests
        .insert(row.operation_id.clone(), row.action_digest());
    (plan, facts)
}

#[test]
fn adding_documentation_after_the_suite_does_not_hide_missing_cli_retries() {
    let (plan, facts) = documented_after_test();
    assert_eq!(
        missing_evidence(&plan, &facts).gap(),
        Some(ReadinessGap::CliRetries)
    );
}

#[test]
fn a_stale_suite_cannot_prompt_for_retries_after_other_changes_or_revocation() {
    for reason in ["code", "hidden", "authority", "prior", "digest", "failure"] {
        let (mut plan, mut facts) = documented_after_test();
        match reason {
            "code" => {
                plan.snapshot
                    .manifest
                    .files
                    .insert(ENTRY.into(), FileVersion::new(b"print(2)", false));
            }
            "hidden" => {
                plan.readable.remove(README);
            }
            "authority" => facts.authorized.clear(),
            "prior" => {
                plan.previous_versions
                    .insert(README.into(), bytes_digest(b"old"));
            }
            "digest" => {
                if let ExecutionOutput::Command { stderr, .. } = &mut facts.processes[0].output {
                    stderr.push(' ');
                }
            }
            "failure" => {
                let mut later = facts.processes[0].clone();
                later.sequence += 1;
                later.operation_id = "next".into();
                later.process_id = "other".into();
                later.exit_code = Some(1);
                facts.processes.push(later);
            }
            _ => unreachable!(),
        }
        assert_eq!(missing_evidence(&plan, &facts).gap(), None, "{reason}");
    }
}

fn multi_module_retries() -> (Plan, Facts) {
    let (mut plan, mut facts) = retry_plan();
    let text = "Build a CLI with idempotent retries using the same key.";
    plan.cli_entry = None;
    plan.original.insert("message".into(), text.into());
    plan.passages[0].text = text.into();
    plan.passages[0].end = text.len();
    plan.criteria[0].id = plan.passages[0].criterion_id();
    plan.criteria[0].requirement = text.into();
    let file = "library.py";
    plan.changed_paths
        .extend([ENTRY.to_owned(), file.to_owned()]);
    plan.readable.insert(file.to_owned());
    plan.snapshot
        .manifest
        .files
        .insert(file.to_owned(), FileVersion::new(b"value = 3", false));
    facts
        .sources
        .insert(file.to_owned(), "value = 3".to_owned());
    (plan, facts)
}

#[test]
fn an_explicit_multi_module_cli_missing_all_launches_gets_a_reminder_without_naming_an_entry() {
    let (plan, facts) = multi_module_retries();
    assert_eq!(
        missing_evidence(&plan, &facts).gap(),
        Some(ReadinessGap::CliRetries)
    );
    assert!(plan.readiness_entry().is_none());
}

#[test]
fn a_hidden_candidate_does_not_trigger_a_discovery_reminder() {
    let (mut plan, facts) = multi_module_retries();
    plan.readable.remove("library.py");
    assert_eq!(missing_evidence(&plan, &facts).gap(), None);
}

#[test]
fn retry_and_recovery_gaps_share_one_notice() {
    let (mut plan, facts) = retry_plan();
    assert_eq!(
        missing_evidence(&plan, &facts).gap(),
        Some(ReadinessGap::CliRetries)
    );
    plan.coverage.push(Coverage {
        id: "failure_recovery".into(),
        requirement: "Check recovery after a rejected update.".into(),
        inspection_allowed: false,
        browser_required: false,
    });
    let missing = missing_evidence(&plan, &facts);
    assert_eq!(missing.gap(), Some(ReadinessGap::Both));
    assert_eq!(missing.transition, [TEST.to_owned()].into());
    assert_eq!(missing.cli_retries, missing.transition);
}

#[test]
fn retry_reminders_require_a_current_changed_test_run_with_authority_and_a_bound_entry() {
    for reason in [
        "unrelated",
        "no_entry",
        "hidden_entry",
        "missing_entry",
        "unchanged",
        "read_only",
        "independent",
        "manual",
        "no_repairs",
        "not_required",
        "revoked",
        "stale",
        "incomplete",
        "unknown",
        "unresolved",
        "unexecuted",
        "foreign",
        "modified",
        "reconciled",
    ] {
        let (mut plan, mut facts) = retry_plan();
        match reason {
            "unrelated" => plan.criteria.clear(),
            "no_entry" => plan.cli_entry = None,
            "hidden_entry" => {
                plan.readable.remove(ENTRY);
            }
            "missing_entry" => plan.cli_entry = Some("missing.py".into()),
            "unchanged" => plan.changed_paths = [ENTRY.into()].into(),
            "read_only" => {
                plan.developer.read_only = true;
                plan.observer = plan.developer.clone();
            }
            "independent" => review(&mut plan, &mut facts, Role::Reviewer),
            "manual" => plan.automatic = false,
            "no_repairs" => plan.max_repairs = 0,
            "not_required" => plan.requires_independent = false,
            "revoked" => facts.authorized.clear(),
            "stale" => plan.snapshot.environment_digest = bytes_digest(b"changed"),
            "incomplete" => {
                if let ExecutionOutput::Command { complete, .. } = &mut facts.processes[0].output {
                    *complete = false;
                }
            }
            "unknown" => facts.processes[0].completed = false,
            "unresolved" => {
                facts.unresolved_failures.insert("unknown".into());
            }
            "unexecuted" => facts.processes.clear(),
            "foreign" => facts.processes[0].scope.generation += 1,
            "modified" => {
                facts.sources.insert(TEST.into(), "stale".into());
            }
            "reconciled" => facts.processes[0].reconciled = true,
            _ => unreachable!(),
        }
        assert_eq!(missing_evidence(&plan, &facts).gap(), None, "{reason}");
    }
}
