use serde_json::json;
use std::collections::BTreeSet;
use zeekagent_delegation::{Error, ModulePlan};

#[test]
fn the_published_module_example_covers_both_owners_and_their_integration() {
    let plan: ModulePlan = serde_json::from_str(include_str!(
        "../../../../resources/workflows/module-pipeline.json"
    ))
    .unwrap();
    plan.validate().unwrap();
    assert!(plan.prerequisites(&["view".into()]).unwrap().is_empty());
    assert_eq!(plan.scopes.iter().filter(|scope| scope.required()).count(), 3);
}

fn design() -> ModulePlan {
    let module = |name: &str| {
        json!({"id":name,"owner_key":name,"files":[format!("{name}.py")],
        "objective":"Supply API contract.","parallel_notes":"May prepare independently.",
        "acceptance_criteria":["API behaves as specified."]})
    };
    let link = |id: &str, a: &str, b: &str| json!({"id":id,"source":a,"target":b,"kind":"call","contract":"Typed API"});
    serde_json::from_value(json!({"design_summary":"Example",
       "requirements":{"criterion":"Use typed inputs."},
       "modules":[module("core"),module("service"),module("unrelated")],
       "relationships":[link("forward","core","service"),link("back","service","core")],
       "scopes":[{"id":"service_test","level":"module","module_ids":["service"],
          "input_paths":["core.py","tests.py"],"check":{"stage":"test","name":"service_test","instructions":"Run tests."}},
          {"id":"integration","level":"group","module_ids":["core","service"],"requirement_ids":["criterion"],
           "relationship_ids":["forward","back"],"check":{"name":"joint","stage":"test","instructions":"Check integration."}}]
    })).unwrap()
}

#[test]
fn interaction_cycles_are_not_build_cycles() {
    let plan = design();
    plan.validate().unwrap();
    assert_eq!(
        plan.prerequisites(&["service".into()]).unwrap(),
        BTreeSet::from(["core".into()])
    );
    assert!(plan.prerequisites(&["core".into()]).unwrap().is_empty());
}

#[test]
fn hidden_local_dependencies_cannot_wait_on_each_other() {
    let mut plan = design();
    plan.modules[0].depends_on.push("service".into());
    plan.modules[0].dependency_notes = "Needs the output.".into();
    assert_eq!(plan.validate(), Err(Error::Dependency))
}

#[test]
fn optional_or_missing_coverage_is_never_a_gate_pass() {
    let mut plan = design();
    assert_eq!(
        plan.coverage().modules,
        BTreeSet::from(["unrelated".into()])
    );
    plan.scopes[1].check["required"] = json!(false);
    let gaps = plan.coverage();
    assert_eq!(gaps.requirements.len(), 1);
    assert_eq!(gaps.relationships.len(), 2);
    assert!(!gaps.empty())
}

#[test]
fn relationship_checks_include_both_ends() {
    let mut plan = design();
    plan.scopes[1].module_ids[1] = "unrelated".into();
    assert_eq!(plan.validate(), Err(Error::Dependency))
}

#[test]
fn neighboring_paths_are_distinct_but_windows_aliases_and_nested_files_conflict() {
    let mut plan = design();
    for candidate in [
        "Core.py",
        "CORE.PY/nested.txt",
        "../outside",
        ".zeek/config.yaml",
        "config/*.py",
    ] {
        plan.modules[1].files[0] = candidate.into();
        assert!(plan.validate().is_err(), "{candidate}");
    }
    plan.modules[1].files[0] = "core.py.old".into();
    plan.validate().unwrap()
}

#[test]
fn plan_revisions_cannot_drop_requirements_or_steal_an_owner() {
    let original = design();
    let mut changed = original.clone();
    changed.modules[0].owner_key = "service".into();
    assert!(changed.extends(&original).is_err());
    let mut changed = original.clone();
    changed.scopes[0].check["required"] = json!(false);
    assert_eq!(changed.extends(&original), Err(Error::Permission));
    let mut added = original.clone();
    added
        .requirements
        .insert("more".into(), "Another requirement.".into());
    added.extends(&original).unwrap();
    assert!(!added.coverage().empty())
}

#[test]
fn only_checks_and_modules_that_depend_on_an_edit_are_invalidated() {
    let plan = design();
    assert_eq!(
        plan.affected(&BTreeSet::from(["core".into()])).unwrap(),
        BTreeSet::from(["core".into(), "service".into()])
    );
    assert_eq!(
        plan.paths(&plan.scopes[0]).unwrap(),
        BTreeSet::from(["core.py".into(), "service.py".into(), "tests.py".into()])
    )
}
