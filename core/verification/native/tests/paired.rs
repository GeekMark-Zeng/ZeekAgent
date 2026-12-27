//! Independently check the just-completed native worker journal. Nothing in
//! this module admits or schedules a live model, or rewrites the old verdict.
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{Value, json};
use zeekagent_verification::{
    Actor, BrowserProof, Criterion, ExecutionOutput, Facts, FileVersion, Kind, Manifest, Plan,
    ProcessReceipt, Role, RunScope, Snapshot, Status, Strategy, Viewport, bytes_digest, digest,
    replay_coverage,
};

fn text(v: &Value) -> String {
    v.as_str().unwrap().into()
}
fn list(v: &Value) -> &Vec<Value> {
    v.as_array().expect("expected a list")
}

fn materialized(root: &Path, meta: &Value) -> Manifest {
    let mut manifest = Manifest::default();
    for (key, digest) in meta["inputs"].as_object().unwrap() {
        assert!(!key.contains(['/', ':', '\\']) && !key.starts_with('.'));
        let file = root.join("input").join(key);
        let version = FileVersion::new(&fs::read(file).unwrap(), false);
        assert!(version.digest[7..] == *digest.as_str().unwrap());
        manifest.files.insert(key.clone(), version);
    }
    manifest
}

fn artifact_digests(folder: &Path, entries: &[Value]) -> BTreeMap<String, String> {
    let mut verified = BTreeMap::new();
    for data in entries {
        let reference = &data["checkpoint"]["artifact"];
        if reference.is_null() {
            continue;
        }
        let id = text(&reference["artifact_id"]);
        assert!(
            id.starts_with("artifact_")
                && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
        );
        let digest = bytes_digest(&fs::read(folder.join(&id)).unwrap());
        assert!(reference["digest"] == digest[7..]);
        assert!(verified.insert(id, digest).is_none());
    }
    verified
}

fn tide_inputs(sample: &str, pins: &Value, contract: &Value) -> Value {
    let archive: Value = serde_json::from_str(include_str!(
        "../../../../tests/evaluation/tide/fixtures/observations.json"
    ))
    .unwrap();
    let entries = list(&archive["runs"])
        .iter()
        .filter(|r| r["sample"] == sample)
        .collect::<Vec<_>>();
    assert_eq!(entries.len(), 1);
    let entry = entries[0];
    assert_eq!(entry["pair"], "P4");
    assert_eq!(entry["run"], contract[sample]["source_run_prefix"]);
    let mut items = entry["files"].clone();
    for value in items.as_object_mut().unwrap().values_mut() {
        *value = json!(value.as_str().unwrap().strip_prefix("sha256:").unwrap());
    }
    assert_eq!(
        entry["frozen_manifest_sha256"],
        pins["tide"][sample]["digest"]
    );
    assert_eq!(entry["frozen_manifest_sha256"], digest(&items)[7..]);
    items.as_object_mut().unwrap().retain(|key, _| {
        [".html", ".mjs", ".css", ".json"]
            .iter()
            .any(|ext| key.ends_with(ext))
            && !key.ends_with(".test.mjs")
    });
    items
}

// A reference program exercises the same journey and verifier, but cannot
// serve as a historical result. Check the original source identity here
// independently from the driver that built the worker's input directory.
fn source(meta: &Value, scenario: &Value, reference: bool) -> bool {
    let label = meta["sample"].as_str().unwrap();
    let sample = if reference {
        label.strip_prefix("reference-").unwrap()
    } else {
        label
    };
    let expected = match meta["viewport"].as_str().unwrap() {
        "desktop" => (1280, 800),
        "narrow" => (390, 844),
        _ => panic!("Unknown replay viewport"),
    };
    assert_eq!(
        (
            meta["width"].as_u64().unwrap(),
            meta["height"].as_u64().unwrap()
        ),
        expected
    );
    assert_eq!(scenario["engine"], "chromium");
    assert_eq!(scenario["entry_path"], "index.html");
    let pins: Value = serde_json::from_str(include_str!(
        "../../../../tests/compatibility/browser/seals.json"
    ))
    .unwrap();
    if sample == "lumen" {
        assert_eq!(scenario["entry_mode"], "file");
        if !reference {
            assert_eq!(meta["inputs"], pins["lumen"], "not a sealed Lumen delivery");
        }
        return true;
    }
    assert!(matches!(sample, "1679c7" | "f9402c"));
    assert_eq!(scenario["entry_mode"], "http");
    let contract: Value = serde_json::from_str(include_str!(
        "../../../../tests/evaluation/tide/fixtures/criteria.json"
    ))
    .unwrap();
    let criteria = list(&contract[sample]["original"])
        .iter()
        .filter(|r| r["viewport"] == meta["viewport"])
        .cloned()
        .collect::<Vec<_>>();
    assert_eq!(criteria.len(), 2);
    assert_eq!(meta["criteria"], Value::Array(criteria));
    let inputs = tide_inputs(sample, &pins, &contract);
    if !reference {
        assert_eq!(meta["inputs"], inputs);
    }
    false
}

#[test]
fn p4_browser_inputs_exclude_source_tests_and_launch_configuration() {
    let pins: Value = serde_json::from_str(include_str!(
        "../../../../tests/compatibility/browser/seals.json"
    ))
    .unwrap();
    let contract: Value = serde_json::from_str(include_str!(
        "../../../../tests/evaluation/tide/fixtures/criteria.json"
    ))
    .unwrap();
    for (sample, expected) in [
        (
            "1679c7",
            "c55423dfd747bf327c7abc55be8cdba7916c743fa45fb33f35e73a1d155b78a7",
        ),
        (
            "f9402c",
            "618e002f19453fb6bb0a3949c945a2cffbc62a857f7017b30d4802ac8317aa19",
        ),
    ] {
        let inputs = tide_inputs(sample, &pins, &contract);
        assert_eq!(&digest(&inputs)[7..], expected);
    }
}

#[test]
#[should_panic(expected = "not a sealed Lumen delivery")]
fn a_reference_board_cannot_count_as_an_archived_result() {
    let meta = json!({"sample":"lumen","viewport":"desktop","width":1280,"height":800,"inputs":{"index.html":"fixture"}});
    source(
        &meta,
        &json!({"engine":"chromium","entry_mode":"file","entry_path":"index.html"}),
        false,
    );
}

fn replay(root: &Path, meta: &Value, scenario: &Value, lumen: bool) -> usize {
    let folder = root.join("artifacts");
    let records = fs::read_to_string(folder.join("journal.jsonl"))
        .unwrap()
        .lines()
        .map(|s| serde_json::from_str::<Value>(s).unwrap())
        .collect::<Vec<_>>();
    let started = &records[0];
    assert_eq!(started["state"], "started");
    let finished = records.last().unwrap();
    assert_eq!(finished["state"], "finished");
    assert_eq!(finished["passed"], true);
    let id = text(&started["execution_id"]);
    assert!(records.iter().all(|record| record["execution_id"] == id));
    let observed = &finished["report"];
    let mut sequence = 0;
    let mut index = 0;
    let mut accepted = false;
    for row in &records[1..records.len() - 1] {
        assert_eq!(row["state"], "checkpoint");
        sequence += 1;
        let checkpoint = &row["checkpoint"];
        assert_eq!(checkpoint["browser_checkpoint"], sequence);
        match checkpoint["kind"].as_str().unwrap() {
            "ready" => assert_eq!(sequence, 1),
            "intent" => {
                assert!(!accepted);
                assert_eq!(checkpoint["index"], index);
                accepted = true;
            }
            "step" => {
                assert!(accepted);
                assert_eq!(checkpoint["index"], index);
                assert!(checkpoint["step"] == observed["steps"][index]);
                index += 1;
                accepted = false;
            }
            "artifact" => {}
            "done" => assert!(index == list(&observed["steps"]).len() && !accepted),
            _ => panic!("Unexpected takeover or unresolved step"),
        }
    }
    let manifest = materialized(root, meta);
    assert!(started["input_digest"] == manifest.digest());
    assert!(started["host"] == observed["host"]);
    let request = &started["scenario"];
    assert_eq!(scenario["entry_mode"], request["entry_mode"]);
    assert_eq!(scenario["entry_path"], request["entry_path"]);
    assert_eq!(scenario["input_paths"], request["input_paths"]);
    assert_eq!(
        list(&scenario["calls"]).len(),
        list(&request["calls"]).len()
    );
    for (original, issued) in list(&scenario["calls"]).iter().zip(list(&request["calls"])) {
        assert_eq!(original["tool"], issued["tool"]);
        assert!(original["arguments"] == issued["arguments"]);
    }
    let scope = RunScope {
        workspace_id: text(&started["workspace_id"]),
        session_id: text(&started["owner"]["session_id"]),
        working_copy_id: manifest.digest(),
        run_id: text(&started["owner"]["run_id"]),
        generation: started["owner"]["generation"].as_u64().unwrap(),
        development_id: None,
        permission_revision: started["permission_revision"].as_u64().unwrap(),
        policy_revision: 1,
    };
    let actor = Actor {
        actor_id: scope.run_id.clone(),
        invocation_id: id.clone(),
        role: Role::Developer,
        read_only: true,
    };
    let inputs = list(&request["input_paths"])
        .iter()
        .map(text)
        .collect::<Vec<_>>();
    let snapshot = Snapshot {
        snapshot_id: manifest.digest(),
        manifest: manifest.clone(),
        capture_digest: digest(&request["input_paths"]),
        policy_digest: digest(&observed["security"]),
        environment_digest: digest(&observed["host"]),
    };
    let receipt = ProcessReceipt {
        scope: scope.clone(),
        actor: actor.clone(),
        process_id: id.clone(),
        operation_id: text(&started["owner"]["operation_id"]),
        sequence: 1,
        command_digest: format!("sha256:{}", text(&started["action_fingerprint"])),
        arguments: request.clone(),
        before_snapshot_id: snapshot.snapshot_id.clone(),
        after_snapshot_id: snapshot.snapshot_id.clone(),
        input_paths: inputs.clone(),
        input_digest: manifest.digest(),
        capture_digest: snapshot.capture_digest.clone(),
        policy_digest: snapshot.policy_digest.clone(),
        environment_digest: snapshot.environment_digest.clone(),
        completed: true,
        reconciled: false,
        exit_code: Some(0),
        elapsed_ms: None,
        output: ExecutionOutput::Browser {
            report: observed.clone(),
            report_digest: digest(observed),
            artifact_digests: artifact_digests(&folder, &records),
        },
    };
    let proof =
        BrowserProof::observe(&receipt).expect("Missing or invalid original action receipt");
    let width = meta["width"].as_u64().unwrap();
    let viewport = if width <= 480 {
        Viewport::Narrow
    } else {
        Viewport::Desktop
    };
    let mut checks = 0;
    for step in list(&observed["steps"]) {
        if step["tool"] == "browser_check_viewport" {
            let geometry: Value = serde_json::from_str(step["text"].as_str().unwrap()).unwrap();
            assert_eq!(geometry["viewport_width"], width);
            assert_eq!(geometry["viewport_height"], meta["height"]);
            assert_eq!(geometry["horizontal_overflow"], false);
            checks += 1;
        }
    }
    assert_eq!(checks, 2);
    if lumen {
        let steps = list(&meta["steps"])
            .iter()
            .map(|n| n.as_u64().unwrap() as usize)
            .collect::<BTreeSet<_>>();
        let criterion = Criterion {
            id: format!("criterion:{}", &digest(&meta["steps"])[7..]),
            requirement: "Created dependencies and nine-day critical path persist on reload."
                .into(),
            kind: Kind::Behavior,
            viewport,
            persistent: true,
        };
        assert!(proof.meets(&criterion, &steps, false, false));
        assert_eq!(proof.reload_pairs(&steps).len(), 2);
        let selected=list(&observed["steps"]).iter().filter(|s|s["tool"]=="browser_select_option")
            .map(|s|serde_json::from_str::<Value>(s["text"].as_str().unwrap()).unwrap()["selected_values"][0].clone())
            .collect::<Vec<_>>();
        assert_eq!(selected.len(), 4);
        assert_eq!(selected[1], selected[2]);
        assert!(
            selected
                .iter()
                .all(|id| id.as_str().is_some_and(|s| !s.is_empty()))
        );
        assert_eq!(selected.iter().map(text).collect::<BTreeSet<_>>().len(), 3);
        return 1;
    }

    let mut proposed = meta["report"].clone();
    proposed["process_ids"] = json!([id]);
    for item in proposed["acceptance_items"].as_array_mut().unwrap() {
        item["process_ids"] = json!([id]);
        for reference in item["scenario"]["assertions"].as_array_mut().unwrap() {
            reference["process_id"] = json!(id);
        }
    }
    let criteria: Vec<Criterion> = serde_json::from_value(meta["criteria"].clone()).unwrap();
    let recovery = criteria.iter().find(|c| c.persistent).unwrap();
    let expected = list(&meta["pairs"])
        .iter()
        .map(|pair| {
            (
                pair[0].as_u64().unwrap() as usize,
                pair[1].as_u64().unwrap() as usize,
            )
        })
        .collect::<Vec<_>>();
    let evidence = expected
        .iter()
        .flat_map(|&(a, b)| [a, b])
        .collect::<BTreeSet<_>>();
    assert_eq!(proof.reload_pairs(&evidence), expected);
    assert!(proof.meets(recovery, &evidence, false, true));
    assert!(!proof.meets(
        recovery,
        &BTreeSet::from([expected[0].0, expected[0].1]),
        false,
        true
    ));
    let post_recovery_write = BTreeSet::from([recovery.id.clone()]);
    let plan = Plan {
        scope,
        developer: actor.clone(),
        observer: actor,
        owner: id.clone(),
        strategy: Strategy::Standard,
        requires_independent: false,
        requires_process: true,
        isolated: true,
        automatic: true,
        max_repairs: 0,
        snapshot,
        readable: inputs.into_iter().collect(),
        changed_paths: BTreeSet::new(),
        previous_versions: Default::default(),
        original: BTreeMap::new(),
        passages: Vec::new(),
        criteria,
        coverage: Vec::new(),
        cli_entry: None,
        post_recovery_write,
    };
    let mut facts = Facts {
        authorized: BTreeSet::from([receipt.operation_id.clone()]),
        action_digests: BTreeMap::from([(receipt.operation_id.clone(), receipt.action_digest())]),
        processes: vec![receipt],
        ..Default::default()
    };
    let review = replay_coverage(&plan, &facts, proposed.clone()).unwrap();
    assert_eq!(review.items.len(), 2);
    assert_eq!(review.passed(), 2);
    assert!(review.issues.is_empty());
    if let ExecutionOutput::Browser {
        report,
        report_digest,
        ..
    } = &mut facts.processes[0].output
    {
        let attempted = report["steps"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|row| row["tool"] == "browser_tap")
            .unwrap();
        attempted.as_object_mut().unwrap().remove("touch");
        *report_digest = digest(report);
    }
    let missing = replay_coverage(&plan, &facts, proposed).unwrap();
    assert!(missing.items.iter().all(|r| r.status != Status::Passed));
    review.passed()
}

#[test]
#[ignore = "Use node tests/compatibility/browser/replay.mjs to produce fresh worker receipts first."]
fn verify_original_observations() {
    let repo = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let base = repo.join(".dev/studio-client/tmp/verification-replay");
    let dir = PathBuf::from(std::env::var_os("ZEEK_ARCHIVE_REPLAY").unwrap());
    assert!(
        dir.is_absolute()
            && dir.canonicalize().unwrap().parent() == Some(base.canonicalize().unwrap().as_path())
    );
    let proposals: Vec<Value> =
        serde_json::from_slice(&fs::read(dir.join("proposals.json")).unwrap()).unwrap();
    let scenarios: Vec<Value> =
        serde_json::from_slice(&fs::read(dir.join("scenarios.json")).unwrap()).unwrap();
    assert_eq!(proposals.len(), scenarios.len());
    assert!(!proposals.is_empty());
    let reference = match std::env::var("ZEEK_REPLAY_SOURCE").as_deref() {
        Ok("reference") => true,
        Ok("sealed") => false,
        _ => panic!("Expected a sealed archive or an explicit reference replay"),
    };
    let lumen = source(&proposals[0], &scenarios[0], reference);
    let mut covered = BTreeSet::new();
    let mut count = 0;
    for (n, (meta, scenario)) in proposals.iter().zip(scenarios).enumerate() {
        assert!(covered.insert((text(&meta["sample"]), text(&meta["viewport"]))));
        assert_eq!(source(meta, &scenario, reference), lumen);
        count += replay(&dir.join(format!("sample-{n}")), meta, &scenario, lumen);
    }
    if lumen {
        assert_eq!((covered.len(), count), (2, 2));
    } else {
        assert_eq!((covered.len(), count), (4, 8));
    }
}
