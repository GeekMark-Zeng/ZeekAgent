use serde_json::{Value, json};
use zeekagent_verification::*;

#[path = "verifier/benchmark.rs"]
mod benchmark;
#[path = "verifier/browser_claims.rs"]
mod browser_claims;
#[path = "verifier/command.rs"]
mod command;
#[path = "verifier/finalization.rs"]
mod finalization;
#[path = "verifier/node.rs"]
mod node;
#[path = "verifier/operations.rs"]
mod operations;
#[path = "verifier/readiness.rs"]
mod readiness;
#[path = "verifier/reads.rs"]
mod reads;
#[path = "verifier/references.rs"]
mod references;
#[path = "verifier/review_submissions.rs"]
mod review_submissions;
#[path = "verifier/source_policy.rs"]
mod source_policy;
#[path = "verifier/web_contract.rs"]
mod web_contract;

const README: &str = "README.md";
const TEXT: &str = "\u{feff}Header\r\nBookings are final.\r\nReview before closing.\u{2028}Footer.";
const ENTRY: &str = "order.mjs";
const TEST: &str = "order.test.mjs";
const METHOD: &str = "test_save";
const STANDARD: &str = r#"import test from 'node:test';
import assert from 'node:assert/strict';
test('test_save', () => {
    assert.equal('a'.length, 1);
});
"#;

fn persona(role: Role) -> Actor {
    let name = match role {
        Role::Developer => "worker",
        Role::Reviewer => "independent",
        Role::FinalReviewer => "closing",
    };
    Actor {
        actor_id: name.into(),
        invocation_id: format!("invocation_{name}"),
        role,
        read_only: true,
    }
}

fn source() -> (Plan, Facts, Value) {
    let inquiry = "Do bookings require a review?";
    let scope = RunScope {
        workspace_id: "project".into(),
        session_id: "conversation".into(),
        working_copy_id: "copy".into(),
        run_id: "run".into(),
        generation: 1,
        development_id: Some("development".into()),
        permission_revision: 1,
        policy_revision: 1,
    };
    let developer = persona(Role::Developer);
    let file = FileVersion::new(TEXT.as_bytes(), false);
    let snapshot = Snapshot {
        snapshot_id: "snapshot".into(),
        manifest: Manifest {
            files: [(README.into(), file.clone())].into(),
            ..Default::default()
        },
        capture_digest: bytes_digest(b"configuration"),
        policy_digest: bytes_digest(b"policy"),
        environment_digest: bytes_digest(b"runtime"),
    };
    let passage = Passage {
        input_id: "message".into(),
        start: 0,
        end: inquiry.chars().count(),
        text: inquiry.into(),
        work_item_id: Some("work".into()),
        owner: "project".into(),
        requires_execution: false,
    };
    let plan = Plan {
        scope: scope.clone(),
        developer: developer.clone(),
        observer: developer.clone(),
        owner: "project".into(),
        strategy: Strategy::Standard,
        requires_independent: false,
        requires_process: false,
        isolated: true,
        automatic: true,
        max_repairs: 2,
        readable: [README.into()].into(),
        changed_paths: Default::default(),
        previous_versions: Default::default(),
        original: [(passage.input_id.clone(), inquiry.into())].into(),
        passages: vec![passage],
        criteria: vec![],
        coverage: vec![],
        cli_entry: None,
        post_recovery_write: Default::default(),
        snapshot: snapshot.clone(),
    };
    let facts = Facts {
        authorized: ["read-1".into(), "read-2".into()].into(),
        reads: ["Bookings are final.", "Review before closing."]
            .iter()
            .enumerate()
            .map(|(i, line)| ReadReceipt {
                operation_id: format!("read-{}", i + 1),
                scope: scope.clone(),
                actor: developer.clone(),
                snapshot_id: snapshot.snapshot_id.clone(),
                capture_digest: snapshot.capture_digest.clone(),
                path: README.into(),
                digest: file.digest.clone(),
                start_line: i + 2,
                text: (*line).into(),
                paired_success: true,
            })
            .collect(),
        sources: [(README.into(), TEXT.into())].into(),
        ..Default::default()
    };
    let candidate = json!({"finding":"Review is required before closing.",
        "citations":[{"path":README,"quote":"are final.\nReview before closing"}]});
    (plan, facts, candidate)
}

fn execution() -> (Plan, Facts, Value) {
    let (mut plan, mut facts, _) = source();
    plan.developer.read_only = false;
    plan.observer = plan.developer.clone();
    plan.requires_process = true;
    plan.passages[0].requires_execution = true;
    let requirement = "The save action must be observed.";
    plan.passages[0].text = requirement.into();
    plan.passages[0].end = requirement.chars().count();
    plan.original.insert("message".into(), requirement.into());
    let id = plan.passages[0].criterion_id();
    plan.criteria = vec![Criterion {
        id: id.clone(),
        requirement: requirement.into(),
        kind: Kind::Behavior,
        viewport: Viewport::Any,
        persistent: false,
    }];
    plan.cli_entry = Some(ENTRY.into());
    let inputs = vec![ENTRY.to_owned(), TEST.to_owned()];
    plan.readable.extend(inputs.clone());
    for (path, content) in [(ENTRY, "console.log(1);\n"), (TEST, STANDARD)] {
        plan.snapshot
            .manifest
            .files
            .insert(path.into(), FileVersion::new(content.as_bytes(), false));
        facts.sources.insert(path.into(), content.into());
    }
    let stdout = "ok 1 - test_save\n";
    let args = json!({"program":"node","argv":["--test",TEST],
                  "input_paths":inputs,"timeout_seconds":100});
    let receipt = ProcessReceipt {
        scope: plan.scope.clone(),
        actor: plan.observer.clone(),
        operation_id: "op1".into(),
        process_id: "p1".into(),
        sequence: 1,
        command_digest: digest(&args),
        arguments: args,
        before_snapshot_id: "prior".into(),
        after_snapshot_id: "prior".into(),
        input_digest: plan.snapshot.manifest.project(&inputs).unwrap().digest(),
        input_paths: inputs.clone(),
        capture_digest: plan.snapshot.capture_digest.clone(),
        policy_digest: plan.snapshot.policy_digest.clone(),
        environment_digest: plan.snapshot.environment_digest.clone(),
        completed: true,
        exit_code: Some(0),
        elapsed_ms: Some(2000),
        reconciled: false,
        output: ExecutionOutput::Command {
            stdout: stdout.into(),
            stdout_digest: bytes_digest(stdout.as_bytes()),
            stderr: String::new(),
            stderr_digest: bytes_digest(b""),
            complete: true,
            launch_refs: Default::default(),
        },
    };
    facts.authorized.insert(receipt.operation_id.clone());
    facts
        .action_digests
        .insert(receipt.operation_id.clone(), receipt.action_digest());
    facts.processes.push(receipt);
    let candidate = json!({
      "status":"passed","summary":"The operation completed.","findings":[],"dependency_paths":inputs,
      "affected_paths":[],"process_ids":["p1"],"acceptance_items":[
       {"criterion_id":id, "requirement":requirement,"evidence":"Save was checked.","status":"passed",
        "process_ids":["p1"],"dependency_paths":inputs,"evidence_kind":"execution",
        "scenario":{"given":"An empty DB","when":"Saved once","then":"One item","observed":"One item",
                    "oracle":"Expected cardinality is one.","assertions":[
                    {"process_id":"p1","test_name":METHOD,"test_path":TEST}
        ]}}
      ]
    });
    (plan, facts, candidate)
}

fn review(plan: &mut Plan, facts: &mut Facts, role: Role) {
    plan.observer = persona(role);
    for record in &mut facts.reads {
        record.actor = plan.observer.clone();
    }
}

#[path = "verifier/distinct.rs"]
mod distinct;
#[path = "verifier/regression.rs"]
mod regression;
#[path = "verifier/removals.rs"]
mod removals;
