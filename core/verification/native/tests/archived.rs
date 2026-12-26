//! Input-only checks against an explicitly exported, local, offline archive.
//! Never print archive contents or make a replay usable as a fresh verdict.
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use time::{OffsetDateTime, format_description::well_known::Rfc3339};
use zeekagent_verification::{
    Actor, ExecutionOutput, Facts, FileVersion, Manifest, Plan, ProcessReceipt, Role, RunScope,
    Snapshot, Strategy, bytes_digest, digest, replay_coverage, reuse_measurement,
};

fn text(v: &Value) -> String {
    v.as_str().expect("required archive field").into()
}
fn list(v: &Value) -> &Vec<Value> {
    v.as_array().expect("expected an archive array")
}

fn manifest(archive: &Value, id: &str) -> Manifest {
    let stored = &archive["files"][id];
    let mut manifest = Manifest::default();
    for file in list(&stored["files"]) {
        let name = text(&file["path"]);
        let hash = text(&file["digest"]);
        let bytes = text(&archive["originals"][&hash]);
        let version = FileVersion::new(bytes.as_bytes(), file["executable"].as_bool().unwrap());
        assert!(version.digest == hash && file["byte_length"] == version.byte_length);
        let mut path = name.as_str();
        while let Some((parent, _)) = path.rsplit_once('/') {
            manifest.directories.insert(parent.into());
            path = parent;
        }
        assert!(manifest.files.insert(name, version).is_none());
    }
    manifest
}

fn stream(data: &Value, p: &Value, name: &str) -> (String, String, BTreeSet<String>) {
    let art = &data["artifacts"][text(&p[format!("{name}_artifact_id")])];
    let meta = &art["meta"];
    let origin = &meta["origin"];
    let payload = text(&art["content"]);
    assert!(
        origin["stream"] == name
            && origin["process_id"] == p["id"]
            && origin["run_id"] == data["run_id"]
    );
    assert!(origin["complete"] == true && meta["byte_length"] == payload.len());
    assert!(bytes_digest(payload.as_bytes()) == meta["digest"]);
    let proofs = origin["unittest_launch_refs"]
        .as_array()
        .into_iter()
        .flatten()
        .map(text)
        .collect();
    (payload, text(&meta["digest"]), proofs)
}

fn reviewer(id: &str) -> Actor {
    Actor {
        actor_id: id.into(),
        invocation_id: id.into(),
        role: Role::Reviewer,
        read_only: true,
    }
}

fn records(data: &Value) -> (RunScope, Actor, Vec<ProcessReceipt>) {
    let processes = list(&data["processes"]);
    let ops = list(&data["operations"]);
    let operation = |p: &Value| ops.iter().find(|v| v["id"] == p["operation_id"]).unwrap();
    let first = &processes[0];
    let control = &data["development"];
    assert!(control["session_id"] == data["session_id"]);
    let scope = RunScope {
        workspace_id: digest(&operation(first)["target"]["root_path"]),
        session_id: text(&data["session_id"]),
        working_copy_id: text(&first["execution_context"]["working_copy_id"]),
        run_id: text(&data["run_id"]),
        generation: data["generation"].as_u64().unwrap(),
        development_id: Some(text(&control["id"])),
        permission_revision: 0,
        policy_revision: control["verification_policy"]["revision"].as_u64().unwrap(),
    };
    let primary = text(&first["invocation_id"]);
    let developer = Actor {
        actor_id: primary.clone(),
        invocation_id: primary,
        role: Role::Developer,
        read_only: false,
    };
    let mut result = Vec::new();
    for (index, p) in processes.iter().enumerate() {
        let op = operation(p);
        let normalized = &op["normalized_action"];
        assert!(digest(&op["target"]["root_path"]) == scope.workspace_id);
        assert!(op["run_id"] == p["run_id"] && op["generation"] == p["generation"]);
        assert!(p["run_id"] == data["run_id"] && p["generation"] == data["generation"]);
        assert!(p["execution_context"]["working_copy_id"] == scope.working_copy_id);
        assert!(
            p["invocation_id"] == op["invocation_id"] && op["action_digest"] == p["command_digest"]
        );
        assert!(
            op["result"]["process_id"] == p["id"] && op["result"]["exit_code"] == p["exit_code"]
        );
        assert!(
            normalized["tool"] == "run_validation"
                && normalized["execution_scope"] == "readonly_snapshot"
        );
        let before = text(&normalized["before_snapshot_id"]);
        let after = text(&normalized["after_snapshot_id"]);
        assert!(before == after);
        let closed = manifest(data, &before);
        assert!(closed.digest() == data["files"][&before]["digest"]);
        assert!(closed.digest() == normalized["snapshot_digest"]);
        assert!(
            closed
                .files
                .keys()
                .eq(list(&normalized["closed_input_paths"])
                    .iter()
                    .map(|v| v.as_str().unwrap())
                    .collect::<BTreeSet<_>>()
                    .into_iter()
                    .map(String::from)
                    .collect::<Vec<_>>()
                    .iter())
        );
        let (stderr, stderr_digest, launch_refs) = stream(data, p, "stderr");
        let (stdout, stdout_digest, _) = stream(data, p, "stdout");
        let actor = if p["invocation_id"] == developer.invocation_id {
            developer.clone()
        } else {
            assert!(
                list(&data["reviewers"])
                    .iter()
                    .any(|r| r["id"] == p["invocation_id"])
            );
            reviewer(&text(&p["invocation_id"]))
        };
        let start = OffsetDateTime::parse(&text(&p["started_at"]), &Rfc3339).unwrap();
        let end = OffsetDateTime::parse(&text(&p["finished_at"]), &Rfc3339).unwrap();
        result.push(ProcessReceipt {
            scope: scope.clone(),
            actor,
            process_id: text(&p["id"]),
            operation_id: text(&op["id"]),
            sequence: index as u64 + 1,
            command_digest: text(&p["command_digest"]),
            arguments: normalized["arguments"].clone(),
            before_snapshot_id: before,
            after_snapshot_id: after,
            input_paths: list(&normalized["arguments"]["input_paths"])
                .iter()
                .map(text)
                .collect(),
            input_digest: text(&normalized["snapshot_digest"]),
            capture_digest: text(&normalized["capture_config_digest"]),
            policy_digest: text(&normalized["verification_capture_config_digest"]),
            environment_digest: text(&normalized["environment_digest"]),
            elapsed_ms: Some((end - start).whole_milliseconds().try_into().unwrap()),
            completed: p["status"] == "exited" && p["termination_reason"] == "completed",
            exit_code: p["exit_code"].as_i64().and_then(|n| n.try_into().ok()),
            reconciled: false,
            output: ExecutionOutput::Command {
                stderr,
                stderr_digest,
                stdout,
                stdout_digest,
                complete: true,
                launch_refs,
            },
        });
    }
    (scope, developer, result)
}

#[test]
#[ignore = "Read-only local lifetime. Requires an explicitly exported historical fixture."]
fn original_meeting_room() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../.dev/rust");
    let archive = root.join("verification-1220c.json");
    let bytes = std::fs::read(&archive).unwrap();
    let input = bytes_digest(&bytes);
    let data: Value = serde_json::from_slice(&bytes).unwrap();
    let proofs: Value = serde_json::from_slice(
        &std::fs::read(root.join("verification-1220c-manifests.json")).unwrap(),
    )
    .unwrap();
    let registered = data["files"].as_object().unwrap();
    assert_eq!(registered.len(), 19);
    assert_eq!(proofs.as_object().unwrap().len(), registered.len());
    for (key, meta) in registered {
        let proof = &proofs[key];
        assert!(
            proof["manifest_verified"] == true
                && proof["verified_byte_length"]
                    .as_u64()
                    .is_some_and(|n| n > 0)
        );
        assert!(proof["digest"] == meta["digest"]);
        let mut projection = manifest(&data, key);
        projection.directories = list(&proof["closed_manifest"]["directories"])
            .iter()
            .map(text)
            .collect();
        assert!(digest(&proof["closed_manifest"]) == proof["closed_digest"]);
        assert!(projection.digest() == proof["closed_digest"]);
    }
    let check: Value = serde_json::from_slice(
        &std::fs::read(root.join("verification-1220c-intent.json")).unwrap(),
    )
    .unwrap();
    assert!(data["run_id"] == check["run_id"]);
    assert!(
        data["verification_status"] != "passed" && data["development"]["completed_at"].is_null()
    );
    let last = &list(&data["phases"]).last().unwrap()["details"]["reports"]["acceptance"]["report"];
    let original = list(&last["acceptance_items"]);
    assert_eq!(
        (
            original.iter().filter(|r| r["status"] == "passed").count(),
            original.len()
        ),
        (11, 19)
    );
    let check = &check["checks"][0];
    let (scope, developer, processes) = records(&data);
    let mut totals = Vec::new();
    let mut no_launch = Vec::new();
    let mut previous: Option<Manifest> = None;
    let mut last_review = None;
    for r in list(&data["reviewers"]) {
        let invocation = text(&r["id"]);
        assert!(
            r["status"] == "succeeded"
                && r["run_id"] == scope.run_id
                && r["generation"] == scope.generation
        );
        let saved = list(&data["phases"])
            .iter()
            .flat_map(|p| p["details"]["reports"].as_object().unwrap().values())
            .find(|row| row["invocation_id"] == invocation)
            .unwrap();
        let snapshot_id = text(&saved["snapshot"]["snapshot_id"]);
        let frozen = manifest(&data, &snapshot_id);
        assert!(data["files"][&snapshot_id]["digest"] == saved["snapshot"]["digest"]);
        assert_eq!(frozen.files.len(), 4);
        // Reconstruct the repair interval from the two reviewed manifests.
        // The report itself is never a source of file names or prior digests.
        let reviewed = OffsetDateTime::parse(&text(&r["created_at"]), &Rfc3339).unwrap();
        assert!(last_review.is_none_or(|time| time <= reviewed));
        last_review = Some(reviewed);
        let previous_versions: BTreeMap<_, _> = previous
            .iter()
            .flat_map(|manifest| &manifest.files)
            .filter(|(path, version)| frozen.files.get(*path) != Some(*version))
            .map(|(path, version)| (path.clone(), version.digest.clone()))
            .collect();
        previous = Some(frozen.clone());
        let readable = frozen.files.keys().cloned().collect::<BTreeSet<_>>();
        let snapshot = Snapshot {
            snapshot_id,
            manifest: frozen.clone(),
            capture_digest: text(&saved["snapshot"]["capture_config_digest"]),
            environment_digest: processes[0].environment_digest.clone(),
            policy_digest: text(&saved["snapshot"]["capture_config_digest"]),
        };
        let entry = frozen
            .files
            .keys()
            .filter(|k| k.ends_with(".py") && !k.rsplit('/').next().unwrap().starts_with("test_"))
            .cloned()
            .collect::<Vec<_>>();
        assert_eq!(entry.len(), 1);
        let mut plan = Plan {
            scope: scope.clone(),
            developer: developer.clone(),
            observer: reviewer(&invocation),
            owner: invocation.clone(),
            strategy: Strategy::Standard,
            requires_independent: true,
            requires_process: check["requires_process"].as_bool().unwrap(),
            isolated: true,
            automatic: true,
            max_repairs: 0,
            snapshot,
            readable,
            changed_paths: previous_versions.keys().cloned().collect(),
            previous_versions,
            original: BTreeMap::new(),
            passages: Vec::new(),
            criteria: serde_json::from_value(check["outcome_requirements"].clone()).unwrap(),
            coverage: serde_json::from_value(check["coverage_requirements"].clone()).unwrap(),
            cli_entry: entry.into_iter().next(),
            post_recovery_write: BTreeSet::new(),
        };
        let mut facts = Facts {
            processes: processes.clone(),
            ..Default::default()
        };
        for (path, file) in &frozen.files {
            facts
                .sources
                .insert(path.clone(), text(&data["originals"][&file.digest]));
        }
        for process in &processes {
            facts.authorized.insert(process.operation_id.clone());
            facts.reusable.insert(process.process_id.clone());
            facts
                .action_digests
                .insert(process.operation_id.clone(), process.action_digest());
            facts
                .current_views
                .insert(process.operation_id.clone(), process.capture_digest.clone());
        }
        let report = &r["structured_result"];
        let coverage = replay_coverage(&plan, &facts, report.clone()).unwrap();
        totals.push((coverage.passed(), coverage.items.len()));
        for (index, row) in coverage.items.iter().enumerate() {
            if report["acceptance_items"][index]["status"] == "passed" && !row.issues.is_empty() {
                eprintln!(
                    "Review {}, row {}, blockers {:?}",
                    totals.len(),
                    index + 1,
                    row.issues
                );
            }
        }
        if !plan.previous_versions.is_empty() {
            let mut incorrect = plan.clone();
            for before in incorrect.previous_versions.values_mut() {
                *before = bytes_digest(b"a different previous test version");
            }
            let denied = replay_coverage(&incorrect, &facts, report.clone()).unwrap();
            assert!(denied.passed() < coverage.passed());
        }
        let mut absent = facts.clone();
        for record in &mut absent.processes {
            if let ExecutionOutput::Command { launch_refs, .. } = &mut record.output {
                launch_refs.clear();
            }
        }
        no_launch.push(
            replay_coverage(&plan, &absent, report.clone())
                .unwrap()
                .passed(),
        );
        plan.snapshot.environment_digest = bytes_digest(b"different execution environment");
        let outdated = replay_coverage(&plan, &facts, report.clone()).unwrap();
        assert!(outdated.items.iter().all(|row| row.process_ids.is_empty()
            || row.status != zeekagent_verification::Status::Passed));
    }
    assert_eq!(totals, [(17, 17), (16, 17), (17, 19)]);
    assert_eq!(no_launch[0], 11);
    assert!(bytes_digest(&std::fs::read(archive).unwrap()) == input);
}

#[test]
#[ignore = "Requires an explicitly exported historical fixture."]
fn original_benchmarks() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../.dev/rust");
    let data: Value =
        serde_json::from_slice(&std::fs::read(root.join("verification-1220c.json")).unwrap())
            .unwrap();
    let (scope, developer, processes) = records(&data);
    let selected = processes
        .iter()
        .filter(|p| {
            p.arguments["argv"].as_array().is_some_and(|args| {
                args.iter()
                    .any(|s| s.as_str().is_some_and(|s| s.contains("bench")))
            })
        })
        .collect::<Vec<_>>();
    assert_eq!(selected.len(), 2);
    assert!(selected[0].input_digest == selected[1].input_digest);
    assert!(selected[0].arguments["timeout_seconds"] != selected[1].arguments["timeout_seconds"]);
    for process in &selected {
        let process = *process;
        let closed = manifest(&data, &process.before_snapshot_id);
        let mut facts = Facts::default();
        for (path, file) in &closed.files {
            facts
                .sources
                .insert(path.clone(), text(&data["originals"][&file.digest]));
        }
        facts.authorized.insert(process.operation_id.clone());
        facts
            .current_views
            .insert(process.operation_id.clone(), process.capture_digest.clone());
        facts
            .action_digests
            .insert(process.operation_id.clone(), process.action_digest());
        facts.processes.push(process.clone());
        let mut plan = Plan {
            scope: scope.clone(),
            developer: developer.clone(),
            observer: developer.clone(),
            owner: developer.actor_id.clone(),
            strategy: Strategy::Standard,
            requires_independent: true,
            requires_process: true,
            isolated: true,
            automatic: true,
            max_repairs: 0,
            readable: closed.files.keys().cloned().collect(),
            changed_paths: Default::default(),
            previous_versions: Default::default(),
            original: Default::default(),
            passages: Vec::new(),
            criteria: Vec::new(),
            coverage: Vec::new(),
            cli_entry: None,
            post_recovery_write: Default::default(),
            snapshot: Snapshot {
                snapshot_id: process.before_snapshot_id.clone(),
                manifest: closed,
                capture_digest: process.policy_digest.clone(),
                policy_digest: process.policy_digest.clone(),
                environment_digest: process.environment_digest.clone(),
            },
        };
        let selected = reuse_measurement(
            &plan,
            &facts,
            &process.arguments,
            &process.input_paths,
            &process.environment_digest,
            None,
        )
        .expect("The original measurement must resolve.");
        assert!(
            selected.reused_measurement
                && !selected.new_process_started
                && selected.process_id == process.process_id
        );
        let other = processes
            .iter()
            .find(|item| {
                item.process_id != process.process_id
                    && item.input_digest == process.input_digest
                    && item.arguments["argv"] == process.arguments["argv"]
            })
            .unwrap();
        let rechecked = reuse_measurement(
            &plan,
            &facts,
            &other.arguments,
            &process.input_paths,
            &process.environment_digest,
            None,
        );
        assert!(rechecked.is_some_and(|selected| selected.process_id == process.process_id));
        let mut request = process.arguments.clone();
        let elapsed = process.elapsed_ms.unwrap();
        request["timeout_seconds"] = Value::from(elapsed / 1000);
        assert!(
            reuse_measurement(
                &plan,
                &facts,
                &request,
                &process.input_paths,
                &process.environment_digest,
                None
            )
            .is_none()
        );
        request["timeout_seconds"] = Value::from(elapsed / 1000 + 1);
        assert!(
            reuse_measurement(
                &plan,
                &facts,
                &request,
                &process.input_paths,
                &process.environment_digest,
                None
            )
            .is_some()
        );
        plan.observer = reviewer("independent");
        assert!(
            reuse_measurement(
                &plan,
                &facts,
                &request,
                &process.input_paths,
                &process.environment_digest,
                None
            )
            .is_none()
        );
    }
}
