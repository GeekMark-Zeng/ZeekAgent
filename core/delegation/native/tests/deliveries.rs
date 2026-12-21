use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_delegation::{
    Error, TaskContract,
    deliveries::{Check, CheckStatus, DeliveryStatus, File, Files, Image, Pipeline},
    digest,
};

fn pipeline() -> Pipeline {
    let module = |name: &str| {
        json!({"id":name,"files":[format!("{name}.txt")],
        "owner_key":if name=="app"{"developer"}else{"main"},
        "objective":"Deliver API.","acceptance_criteria":["Tested."],"parallel_notes":"Review per file."})
    };
    let mut app = module("app");
    app["depends_on"] = json!(["service"]);
    app["dependency_notes"] = json!("Requires API outputs.");
    let scope = |name: &str| {
        json!({"id":name,"level":"module","module_ids":[name],
       "requirement_ids":["feature"],"check":{"name":name,"stage":"review","instructions":"Read the actual file."}})
    };
    let mut svc = scope("service");
    svc["input_paths"] = json!(["tests.txt"]);
    let graph = serde_json::from_value(json!({"design_summary":"Separate deliveries.",
        "requirements":{"feature":"Validated endpoints."},
        "modules":[module("service"),app,module("independent")],
        "scopes":[svc,scope("app"),scope("independent")]}))
    .unwrap();
    let mut state = Pipeline::configure(graph, json!({"snapshot_id":"base"}), Some(1)).unwrap();
    state.bind("assigned", &contract()).unwrap();
    state
}
fn contract() -> TaskContract {
    serde_json::from_value(
        json!({"purpose":"implementation","title":"Create app","task":"Use service.",
       "owner_key":"developer","writable_paths":["app.txt"],"acceptance_criteria":["App works."]}),
    )
    .unwrap()
}
fn files() -> Files {
    ["app", "service", "tests", "independent"]
        .into_iter()
        .map(|name| {
            (
                format!("{name}.txt"),
                File {
                    digest: digest(&json!(name)),
                    byte_length: name.len() as u64,
                    executable: false,
                },
            )
        })
        .collect()
}
fn deliver(state: &mut Pipeline, id: &str, key: &str) {
    let mut inputs = files();
    inputs.retain(|p, _| state.delivery_inputs(id).unwrap().contains(p));
    let task = (id == "app").then_some("assigned");
    state
        .publish(
            id,
            "Result",
            Image::new("capture", "settings", inputs, task),
            key,
            task.unwrap_or("main"),
            task.map(|_| 1),
        )
        .unwrap();
}
fn checked(state: &mut Pipeline, id: &str, status: CheckStatus) {
    let scope = state.plan.scope(id).unwrap();
    let mut inputs = files();
    inputs.retain(|p, _| state.plan.paths(scope).unwrap().contains(p));
    state.checks.insert(
        id.into(),
        Check {
            scope_id: id.into(),
            fingerprint: digest(&json!([id, state.revision])),
            snapshot: Image::new("capture", "settings", inputs, None),
            module_versions: state.scope_versions(scope).unwrap().unwrap(),
            status,
            task_id: None,
            observed_task_revision: 0,
            run_id: "run".into(),
            report: None,
            receipts: vec![json!({"issued":true})],
            attempts: 1,
            recovery_context_digest: None,
            retained_process_ids: vec![],
            policy_blocked: false,
        },
    );
}
fn integrated() -> Pipeline {
    let mut state = pipeline();
    for id in ["service", "app", "independent"] {
        deliver(&mut state, id, id);
        checked(&mut state, id, CheckStatus::Passed);
        state.accept(id, 1).unwrap();
    }
    assert!(state.complete().unwrap());
    state
}

#[test]
fn the_file_owner_cannot_be_replaced_or_acquire_unrelated_paths() {
    let mut state = pipeline();
    assert_eq!(state.bind("different", &contract()), Err(Error::Conflict));
    let mut expanded = contract();
    expanded.writable_paths.push("independent.txt".into());
    assert_eq!(state.bind("assigned", &expanded), Err(Error::Permission));
}

#[test]
fn an_assignment_requires_a_checked_and_accepted_version_of_each_real_input() {
    let mut state = pipeline();
    deliver(&mut state, "service", "service");
    assert!(state.owner_inputs("developer").unwrap().is_none());
    assert_eq!(state.accept("service", 1), Err(Error::State));
    checked(&mut state, "service", CheckStatus::Passed);
    assert_eq!(state.accept("service", 2), Err(Error::Stale));
    state.accept("service", 1).unwrap();
    assert_eq!(
        state.owner_inputs("developer").unwrap(),
        Some(BTreeMap::from([("service".into(), 1)]))
    );
}

#[test]
fn mutating_only_a_test_invalidates_the_module_and_all_consumers_but_not_peers() {
    let mut state = integrated();
    let mut revised = files();
    revised.remove("tests.txt");
    assert!(state.reconcile(&revised).unwrap());
    assert!(!state.complete().unwrap());
    for key in ["service", "app"] {
        assert_eq!(state.deliveries[key].status, DeliveryStatus::Stale);
        assert_eq!(state.checks[key].status, CheckStatus::Stale);
    }
    assert_eq!(
        state.deliveries["independent"].status,
        DeliveryStatus::Accepted
    );
    assert_eq!(state.checks["independent"].status, CheckStatus::Passed);
    assert!(!state.reconcile(&revised).unwrap());
}

#[test]
fn replacing_a_delivery_keeps_the_prior_version_immutable_and_supersedes_its_dependencies() {
    let mut state = integrated();
    deliver(&mut state, "service", "next");
    deliver(&mut state, "service", "service");
    assert_eq!(state.publication_receipts["service"].version, 1);
    assert_eq!(state.deliveries["service"].version, 2);
    assert_eq!(state.deliveries["app"].status, DeliveryStatus::Stale);
    assert_eq!(state.accept("service", 1), Err(Error::Stale));
}

#[test]
fn a_failed_check_can_only_start_a_repair_by_its_own_affected_owner_within_policy() {
    let mut state = integrated();
    checked(&mut state, "app", CheckStatus::Failed);
    let repair = |s: &mut Pipeline, id: &str| {
        s.repair(
            "request",
            "batch",
            &[id.into()],
            "Correct the affected field.",
        )
    };
    assert_eq!(repair(&mut state, "independent"), Err(Error::Dependency));
    assert_eq!(
        repair(&mut state, "app").unwrap(),
        BTreeSet::from(["assigned".to_owned()])
    );
    assert_eq!(state.deliveries["app"].status, DeliveryStatus::Stale);
    assert_eq!(repair(&mut state, "app"), Err(Error::Limit));
}
