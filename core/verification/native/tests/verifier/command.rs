use super::*;

pub(super) fn node_refs(
    process: &ProcessReceipt,
    stdout: &str,
    test: &str,
    entry: &str,
    count: usize,
) -> std::collections::BTreeSet<String> {
    LaunchBinding {
        run_id: &process.scope.run_id,
        generation: process.scope.generation,
        operation_id: &process.operation_id,
        invocation_id: &process.actor.invocation_id,
        process_id: &process.process_id,
        command_digest: &process.command_digest,
    }
    .node_references(stdout.as_bytes(), &vec![(test.into(), entry.into()); count])
}

fn launches(body: &str, builder: &str, observed: usize) -> Option<u8> {
    let (mut plan, mut facts, _) = execution();
    let source = format!(
        "import test from 'node:test';\nimport assert from 'node:assert/strict';\n\
        import {{spawnSync}} from 'node:child_process';\nimport {{resolve}} from 'node:path';\n\
        const file = resolve('order.mjs');\n{builder}\ntest('test_save', () => {{\n{body}\n}});\n"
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
    let ExecutionOutput::Command { stdout, .. } = &process.output else {
        unreachable!()
    };
    let marks = node_refs(process, stdout, TEST, ENTRY, observed);
    if let ExecutionOutput::Command { launch_refs, .. } = &mut process.output {
        *launch_refs = marks;
    }
    TestIndex::observe(&facts.processes[0], &manifest, &facts, Some(ENTRY))
        .get(TEST, METHOD)
        .map(|m| m.launches)
}

const INVOKE: &str = "spawnSync(process.execPath,[file]);";
const ASSERT: &str = "assert.equal(1, 1);";
const RELAUNCH: &str = "build('one'); build('two'); assert.equal(1, 1);";

const PACKAGE: &str = r#"import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {join} from 'node:path';
const CLI = join(import.meta.dirname,'..','index.mjs');
function cli(...args) {
    return spawnSync(process.execPath, [CLI, ...args]);
}
function invoke(...args) {
    return cli('--db', 'local.db', ...args);
}
test('Cases.test_reopen', () => {
    assert.equal(invoke('save').status, 0);
    assert.equal(invoke('read').stdout.toString().trim(), 'saved');
});
"#;

const STORE: &str = r#"import {readFileSync,writeFileSync} from 'node:fs';
const path = process.argv[3];
if (process.argv[4]==='save') writeFileSync(path,'saved');
else console.log(readFileSync(path,'utf8'));
"#;

fn package_evidence(source: &str, requirement: &str) -> (Plan, Facts, Value) {
    let (mut plan, mut facts, mut report) = execution();
    plan.original.insert("message".into(), requirement.into());
    plan.passages[0].text = requirement.into();
    plan.passages[0].end = requirement.len();
    plan.criteria[0].requirement = requirement.into();
    plan.criteria[0].id = plan.passages[0].criterion_id();
    plan.criteria[0].persistent = true;
    let entry = "pkg/index.mjs";
    let test = "pkg/tests/cli.test.mjs";
    let method = "Cases.test_reopen";
    plan.cli_entry = Some(entry.into());
    plan.snapshot.manifest.directories = ["pkg".into(), "pkg/tests".into()].into();
    let process = &mut facts.processes[0];
    process.input_paths.clear();
    for (path, content) in [
        (entry, "import './store.mjs';\n"),
        ("pkg/store.mjs", STORE),
        (test, source),
    ] {
        process.input_paths.push(path.into());
        plan.readable.insert(path.into());
        plan.snapshot
            .manifest
            .files
            .insert(path.into(), FileVersion::new(content.as_bytes(), false));
        facts.sources.insert(path.into(), content.into());
    }
    process.arguments["argv"] = json!(["--test", test]);
    record_package_test(&plan, process, method);
    facts
        .action_digests
        .insert(process.operation_id.clone(), process.action_digest());
    report["dependency_paths"] = json!(process.input_paths);
    let item = &mut report["acceptance_items"][0];
    item["dependency_paths"] = json!(process.input_paths);
    item["criterion_id"] = json!(plan.criteria[0].id);
    item["requirement"] = json!(requirement);
    item["scenario"]["assertions"][0]["test_path"] = json!(test);
    item["scenario"]["assertions"][0]["test_name"] = json!(method);
    (plan, facts, report)
}

fn record_package_test(plan: &Plan, process: &mut ProcessReceipt, method: &str) {
    let entry = plan.cli_entry.as_deref().unwrap();
    process.arguments["input_paths"] = json!(process.input_paths);
    process.command_digest = digest(&process.arguments);
    process.input_digest = plan
        .snapshot
        .manifest
        .project(&process.input_paths)
        .unwrap()
        .digest();
    let stdout = format!("ok 1 - {method}\n");
    let path = process.arguments["argv"][1].as_str().unwrap();
    process.output = ExecutionOutput::Command {
        launch_refs: node_refs(process, &stdout, path, entry, 2),
        stderr: String::new(),
        stderr_digest: bytes_digest(b""),
        stdout_digest: bytes_digest(stdout.as_bytes()),
        stdout,
        complete: true,
    };
}

fn folder_receipt() -> (Plan, Facts, Value) {
    let (plan, mut facts, mut report) =
        package_evidence(PACKAGE, "The saved record survives a CLI restart.");
    let process = &mut facts.processes[0];
    process.input_paths = vec!["pkg".into()];
    record_package_test(&plan, process, "Cases.test_reopen");
    facts
        .action_digests
        .insert(process.operation_id.clone(), process.action_digest());
    report["dependency_paths"] = json!(["pkg"]);
    report["acceptance_items"][0]["dependency_paths"] = json!(["pkg"]);
    (plan, facts, report)
}

#[test]
fn directory_dependency_binds_only_the_files_in_the_actual_frozen_input() {
    let (plan, facts, proposal) = folder_receipt();
    let result = assess(&plan, &facts, proposal.clone()).unwrap();
    assert_eq!(result.status, Status::Passed, "{:?}", result.reasons());
    let expected = json!(["pkg/index.mjs", "pkg/store.mjs", "pkg/tests/cli.test.mjs"]);
    assert_eq!(result.original_report["dependency_paths"], expected);
    assert_eq!(
        result.original_report["acceptance_items"][0]["dependency_paths"],
        expected
    );
    let exact = assess_explicit(&plan, &facts, result.original_report.clone()).unwrap();
    assert_eq!(exact.version, result.version);
    assert_ne!(
        assess_explicit(&plan, &facts, proposal).unwrap().status,
        Status::Passed
    );
}

#[test]
fn a_frozen_top_level_directory_can_index_explicit_file_dependencies() {
    let (plan, facts, mut proposal) = folder_receipt();
    let files = json!(["pkg/index.mjs", "pkg/store.mjs", "pkg/tests/cli.test.mjs"]);
    proposal["acceptance_items"][0]["dependency_paths"] = files.clone();
    let mut exact = proposal.clone();
    exact["dependency_paths"] = files;
    let expected = assess_explicit(&plan, &facts, exact).unwrap();
    assert_eq!(expected.status, Status::Passed);
    let result = assess(&plan, &facts, proposal).unwrap();
    assert_eq!(result.version, expected.version);
}

#[test]
fn a_frozen_top_level_directory_never_enlarges_the_items_declared_scope() {
    let (plan, facts, mut proposal) = folder_receipt();
    let tests = json!(["pkg/tests/cli.test.mjs"]);
    proposal["acceptance_items"][0]["dependency_paths"] = tests.clone();
    let result = assess(&plan, &facts, proposal).unwrap();
    assert!(result.reasons().contains(&Issue::Launch));
    assert_eq!(
        result.original_report["acceptance_items"][0]["dependency_paths"],
        tests
    );
}

#[test]
fn an_unavailable_directory_receipt_cannot_supply_an_aggregate_file_index() {
    let (plan, mut facts, mut proposal) = folder_receipt();
    proposal["acceptance_items"][0]["dependency_paths"] =
        json!(["pkg/index.mjs", "pkg/tests/cli.test.mjs"]);
    facts.authorized.clear();
    assert_eq!(assess(&plan, &facts, proposal).unwrap_err(), Error::Report);
}

#[test]
fn directory_dependency_cannot_hide_a_revoked_or_changed_leaf() {
    let (mut plan, facts, proposal) = folder_receipt();
    plan.readable.remove("pkg/store.mjs");
    assert_ne!(
        assess(&plan, &facts, proposal.clone()).unwrap().status,
        Status::Passed
    );
    plan.readable.insert("pkg/store.mjs".into());
    plan.snapshot
        .manifest
        .files
        .insert("pkg/store.mjs".into(), FileVersion::new(b"changed", false));
    assert_ne!(
        assess(&plan, &facts, proposal).unwrap().status,
        Status::Passed
    );
}

#[test]
fn directory_dependency_does_not_infer_a_parent_from_individual_file_receipts() {
    let (plan, mut facts, proposal) = folder_receipt();
    let process = &mut facts.processes[0];
    process.input_paths = vec!["pkg/index.mjs".into(), "pkg/tests/cli.test.mjs".into()];
    record_package_test(&plan, process, "Cases.test_reopen");
    facts
        .action_digests
        .insert(process.operation_id.clone(), process.action_digest());
    assert_ne!(
        assess(&plan, &facts, proposal).unwrap().status,
        Status::Passed
    );
}

fn package_restart(source: &str, adjust: impl FnOnce(&mut ProcessReceipt)) -> Assessment {
    let (plan, mut facts, report) =
        package_evidence(source, "The saved record survives a CLI restart.");
    adjust(&mut facts.processes[0]);
    assess(&plan, &facts, report).unwrap()
}

fn qualified_rerun(directory: &str, class: &str) -> (Plan, Facts, Value) {
    let body = PACKAGE.split_once("test('Cases").unwrap().1;
    let source = format!("{PACKAGE}\ntest('Other{body}");
    let (mut plan, mut facts, mut report) =
        package_evidence(&source, "Handle idempotent retries using the same key.");
    let path = format!("pkg/{directory}/cli.test.mjs");
    let name = format!("{class}.test_reopen");
    let mut second = facts.processes[0].clone();
    second.process_id = "p2".into();
    second.operation_id = "op2".into();
    second.sequence = 2;
    second.arguments["argv"] = json!(["--test", path]);
    if directory != "tests" {
        plan.snapshot
            .manifest
            .directories
            .insert(format!("pkg/{directory}"));
        plan.snapshot
            .manifest
            .files
            .insert(path.clone(), FileVersion::new(source.as_bytes(), false));
        facts.sources.insert(path.clone(), source);
        plan.readable.insert(path.clone());
        *second.input_paths.last_mut().unwrap() = path.clone();
        report["dependency_paths"]
            .as_array_mut()
            .unwrap()
            .push(json!(path));
    }
    record_package_test(&plan, &mut second, &name);
    facts.authorized.insert(second.operation_id.clone());
    facts
        .action_digests
        .insert(second.operation_id.clone(), second.action_digest());
    facts.processes.push(second);
    report["process_ids"] = json!(["p1", "p2"]);
    let dependencies = report["dependency_paths"].clone();
    let item = &mut report["acceptance_items"][0];
    item["dependency_paths"] = dependencies;
    item["process_ids"] = json!(["p1", "p2"]);
    item["scenario"]["assertions"]
        .as_array_mut()
        .unwrap()
        .push(json!({"process_id":"p2","test_path":path,"test_name":name}));
    (plan, facts, report)
}

#[test]
fn rerunning_one_discovered_method_by_module_cannot_cover_both_keyed_retries() {
    let (plan, facts, report) = qualified_rerun("tests", "Cases");
    let result = assess(&plan, &facts, report).unwrap();
    assert_eq!(result.items[0].assertions.len(), 1);
    assert!(result.reasons().contains(&Issue::Duplicate));
    assert!(result.reasons().contains(&Issue::Launch));
}

#[test]
fn readiness_requires_two_distinct_relaunched_methods_including_reusable_current_evidence() {
    for (directory, class, expected) in [
        ("tests", "Cases", Some(ReadinessGap::CliRetries)),
        ("tests", "Other", None),
        ("checks", "Cases", None),
    ] {
        let (mut plan, facts, _) = qualified_rerun(directory, class);
        plan.requires_independent = true;
        plan.changed_paths.insert("pkg/tests/cli.test.mjs".into());
        let missing = missing_evidence(&plan, &facts);
        assert_eq!(missing.gap(), expected, "{directory} {class}");
    }
}

#[test]
fn static_calls_and_one_observed_launch_do_not_replace_a_restart_receipt() {
    let (mut plan, mut facts, _) = qualified_rerun("tests", "Other");
    plan.requires_independent = true;
    let path = "pkg/tests/cli.test.mjs";
    plan.changed_paths.insert(path.into());
    let process = &mut facts.processes[1];
    let ExecutionOutput::Command { stdout, .. } = &process.output else {
        unreachable!()
    };
    let single = node_refs(process, stdout, path, "pkg/index.mjs", 1);
    if let ExecutionOutput::Command { launch_refs, .. } = &mut process.output {
        *launch_refs = single;
    }
    let missing = missing_evidence(&plan, &facts);
    assert_eq!(missing.gap(), Some(ReadinessGap::CliRetries));
    assert_eq!(missing.cli_retries, [path.to_string()].into());
}

#[test]
fn one_discovered_method_referenced_by_module_cannot_cover_two_dimensions() {
    let (mut plan, facts, mut report) = qualified_rerun("tests", "Cases");
    plan.criteria.clear();
    let mut items = vec![];
    for (i, key) in ["input_types", "entity_identity"].into_iter().enumerate() {
        plan.coverage.push(Coverage {
            id: key.into(),
            requirement: key.into(),
            browser_required: false,
            inspection_allowed: false,
        });
        let mut item = report["acceptance_items"][0].clone();
        item["coverage_id"] = json!(key);
        item["process_ids"] = json!([item["process_ids"][i]]);
        item["scenario"]["assertions"] = json!([item["scenario"]["assertions"][i]]);
        items.push(item);
    }
    report["acceptance_items"] = json!(items);
    let result = assess(&plan, &facts, report.clone()).unwrap();
    assert!(result.reasons().contains(&Issue::Duplicate));
    let archive = replay_coverage(&plan, &facts, report).unwrap();
    assert_eq!(archive.passed(), 1);
}

#[test]
fn separate_suites_and_files_with_the_same_method_still_count() {
    for (directory, class) in [("tests", "Other"), ("checks", "Cases")] {
        let (plan, facts, report) = qualified_rerun(directory, class);
        let result = assess(&plan, &facts, report).unwrap();
        assert_eq!(result.status, Status::Passed, "{:?}", result.reasons());
        assert_eq!(result.items[0].assertions.len(), 2);
    }
}

#[test]
fn qualified_test_launches_still_require_the_name_from_that_process() {
    let (plan, mut facts, report) = qualified_rerun("tests", "Other");
    let catalog = AssertionCatalog::observe(&plan, &facts, true).available();
    assert_eq!(catalog[0]["tests"], json!(["Cases.test_reopen"]));
    assert_eq!(catalog[1]["tests"], json!(["Other.test_reopen"]));
    let record = &mut facts.processes[1];
    let wrong = node_refs(
        record,
        "ok 1 - Cases.test_reopen\n",
        "pkg/tests/cli.test.mjs",
        "pkg/index.mjs",
        2,
    );
    if let ExecutionOutput::Command { launch_refs, .. } = &mut record.output {
        *launch_refs = wrong;
    }
    let result = assess(&plan, &facts, report).unwrap();
    assert_eq!(result.items[0].assertions.len(), 2);
    assert!(result.reasons().contains(&Issue::Launch));
}

#[test]
fn dotted_node_titles_do_not_have_unittest_discovery_aliases() {
    let (mut plan, mut facts, mut report) = execution();
    plan.criteria[0].kind = Kind::DataSemantics;
    plan.cli_entry = None;
    let path = "orders.test.js";
    let names = ["save.same.key.retry", "reject.same.key.retry"];
    let source = r#"const test = require('node:test');
const assert = require('node:assert/strict');
test('save.same.key.retry', () => assert.equal(new Set([1,1]).size, 1));
test('reject.same.key.retry', () => assert.notEqual('old', 'new'));
"#;
    plan.readable.insert(path.into());
    plan.snapshot
        .manifest
        .files
        .insert(path.into(), FileVersion::new(source.as_bytes(), false));
    facts.sources.insert(path.into(), source.into());
    let record = &mut facts.processes[0];
    record.arguments = json!({"program":"node","argv":["--test",path],"input_paths":[path]});
    record.command_digest = digest(&record.arguments);
    record.input_paths = vec![path.into()];
    record.input_digest = plan
        .snapshot
        .manifest
        .project(&record.input_paths)
        .unwrap()
        .digest();
    let stdout = format!("ok 1 - {}\nok 2 - {}\n", names[0], names[1]);
    record.output = ExecutionOutput::Command {
        stdout_digest: bytes_digest(stdout.as_bytes()),
        stdout,
        stderr: String::new(),
        stderr_digest: bytes_digest(b""),
        complete: true,
        launch_refs: Default::default(),
    };
    facts
        .action_digests
        .insert(record.operation_id.clone(), record.action_digest());
    report["dependency_paths"] = json!([path]);
    let item = &mut report["acceptance_items"][0];
    item["dependency_paths"] = json!([path]);
    item["scenario"]["assertions"] = json!(names.map(|name| json!({
        "process_id":"p1","test_path":path,"test_name":name
    })));
    let result = assess(&plan, &facts, report).unwrap();
    assert_eq!(result.status, Status::Passed, "{:?}", result.reasons());
    assert_eq!(result.items[0].assertions.len(), 2);
}

#[test]
fn package_cli_restart_binds_the_test_ancestor_and_launch_alias() {
    for source in [
        PACKAGE
            .replace("{spawnSync}", "{spawnSync as run}")
            .replace("return spawnSync(", "return run("),
        PACKAGE.to_owned(),
        PACKAGE
            .replace(
                "const CLI =",
                "const root = import.meta.dirname;\nconst CLI =",
            )
            .replace("join(import.meta.dirname,", "join(root,"),
        PACKAGE
            .replace(
                "join(import.meta.dirname,'..','index.mjs')",
                "fileURLToPath(new URL('../index.mjs', import.meta.url))",
            )
            .replace(
                "import {join} from 'node:path'",
                "import {fileURLToPath} from 'node:url'",
            ),
    ] {
        let result = package_restart(&source, |_| {});
        assert_eq!(
            result.status,
            Status::Passed,
            "{source}\n{:?}",
            result.reasons()
        );
    }
}

#[test]
fn package_cli_cannot_substitute_a_rebound_interpreter_or_helper() {
    for source in [
        PACKAGE.replace("process.execPath", "'node'"),
        PACKAGE.replace("const CLI =", "process.execPath='stub';\nconst CLI ="),
        PACKAGE.replace("process.execPath", "runtime.execPath"),
        PACKAGE.replace("function cli(...args)", "function cli(process, ...args)"),
        PACKAGE.replace("return cli(", "const cli = stub;\n    return cli("),
        PACKAGE.replace("function cli(...args)", "function cli(CLI, ...args)"),
        PACKAGE.replace("invoke('", "fake('"),
        format!("{PACKAGE}\ncli = stub;\n"),
        PACKAGE.replace("from 'node:child_process'", "from './runner.mjs'"),
        PACKAGE.replace("return cli(", "let {cli} = other;\n    return cli("),
        PACKAGE.replace("return cli(", "let {local: cli} = other;\n    return cli("),
        PACKAGE.replace("return cli(", "function cli() {{}}\n    return cli("),
    ] {
        let result = package_restart(&source, |_| {});
        assert!(result.reasons().contains(&Issue::Launch), "{source}");
    }
}

#[test]
fn package_cli_ancestor_must_stay_in_the_snapshot_and_select_the_bound_entry() {
    for source in [
        PACKAGE.replace("from 'node:path'", "from './path.mjs'"),
        PACKAGE.replace("const CLI", "join = stub;\nconst CLI"),
        PACKAGE.replace("'index.mjs'", "'store.mjs'"),
        PACKAGE.replace("'index.mjs'", "'../other/index.mjs'"),
        PACKAGE.replace("'..'", "'.'"),
        PACKAGE.replace("'..'", "true"),
        PACKAGE.replace("'..'", "'../../../pkg'"),
        PACKAGE.replace("'..'", "'../../..','pkg'"),
        PACKAGE.replace("'..'", "'..','..','..','pkg'"),
        PACKAGE.replace("'..'", "18446744073709551617"),
        PACKAGE.replace(
            "return spawnSync",
            "const CLI='stub';\n    return spawnSync",
        ),
    ] {
        let result = package_restart(&source, |_| {});
        assert!(result.reasons().contains(&Issue::Launch), "{source}");
    }
}

#[test]
fn package_cli_restart_needs_both_authenticated_launches() {
    let result = package_restart(PACKAGE, |record| {
        if let ExecutionOutput::Command { launch_refs, .. } = &mut record.output {
            launch_refs.clear();
        }
    });
    assert!(result.reasons().contains(&Issue::Launch));
}

#[test]
fn package_cli_restart_cannot_use_truncated_output() {
    let result = package_restart(PACKAGE, |record| {
        if let ExecutionOutput::Command { complete, .. } = &mut record.output {
            *complete = false;
        }
    });
    assert!(result.reasons().contains(&Issue::Receipt));
}

#[test]
fn package_cli_restart_cannot_use_a_changed_snapshot() {
    let result = package_restart(PACKAGE, |record| {
        record.after_snapshot_id = "changed".into()
    });
    assert!(result.reasons().contains(&Issue::Receipt));
}

#[test]
fn duplicate_and_skipped_aliases_invalidate_the_same_test() {
    let logs = "test_save (test_benchmark.Run) ... ok\ntest_save (test_benchmark.Run.test_save) ... skipped 'later'\n";
    assert!(passing_unittests(logs).is_empty());
}

#[test]
fn description_continuation_preserves_the_native_observation_window() {
    let logs = "test_save (test_benchmark.Run)\r\nShort description ... ok\r\n";
    let interval = passing_unittests(logs)["test_benchmark.Run.test_save"];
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
    let builder =
        "function build(...args){return spawnSync(process.execPath,[file,'--label',...args]);}";
    assert_eq!(launches(RELAUNCH, builder, 2), Some(2));
}

#[test]
fn reflective_access_invalidates_a_builder() {
    let builder = "function build(...args){return Reflect.get(globalThis,'spawnSync')(process.execPath,[file,...args]);}";
    assert_eq!(launches(RELAUNCH, builder, 2), Some(0));
}

#[test]
fn a_fixed_local_command_may_append_an_argument_list() {
    let body =
        format!("const args = ['one']; spawnSync(process.execPath,[file,...args]);\n{ASSERT}");
    assert_eq!(launches(&body, "", 1), Some(1));
}

#[test]
fn rebinding_a_command_invalidates_the_prefix() {
    let body = format!(
        "const args = [file]; args[0]='other.mjs'; spawnSync(process.execPath,args);\n{ASSERT}"
    );
    assert_eq!(launches(&body, "", 1), Some(0));
}

#[test]
fn a_missing_synchronous_assertion_cannot_be_restart_proof() {
    assert_eq!(launches(INVOKE, "", 1).unwrap_or_default(), 0);
}

#[test]
fn a_launch_after_the_last_check_cannot_extend_the_checked_restart() {
    let body = format!("{INVOKE}\n{ASSERT}\n{INVOKE}");
    assert_eq!(launches(&body, "", 2), Some(1));
}

#[test]
fn an_unreachable_check_cannot_establish_a_cli_launch() {
    let body = format!("{INVOKE}\nif(false){{{ASSERT}}}");
    assert_eq!(launches(&body, "", 1).unwrap_or_default(), 0);
}

#[test]
fn unreachable_branches_and_loops_cannot_add_a_named_check() {
    for control in [
        "if(false)",
        "if(0)",
        "if(!true)",
        "if(null)",
        "if('')",
        "if(1===2)",
        "if(true){} else",
        "while(false)",
        "for(;false;)",
        "for(let i=0;i<0;i++)",
        "for(const v of [])",
        "for(const key in {})",
        "for(const c of '')",
    ] {
        let body = format!("{control}{{{ASSERT}}}");
        assert_eq!(launches(&body, "", 0), None, "{control}");
    }
}

#[test]
fn returning_from_a_branch_cannot_credit_later_checks_or_other_children() {
    for exit in [
        "if(true)return;",
        "if(false){}else{return;}",
        "{return;}",
        "if(flag)return;",
        "if(flag){return;}else{return;}",
        "try{return;}finally{}",
        "for(const item of [1]){return;}",
    ] {
        let body = format!("{INVOKE}{ASSERT}{exit}{INVOKE}{ASSERT}");
        assert_eq!(launches(&body, "", 2), Some(1), "{exit}");
    }
}

#[test]
fn early_helper_returns_do_not_hide_later_checked_calls_in_the_caller() {
    let builder = format!("function build(){{if(skip)return;{INVOKE}{ASSERT}}}");
    let body = format!("build(); {INVOKE}{ASSERT}");
    assert_eq!(launches(&body, &builder, 2), Some(1));
}

#[test]
fn a_guaranteed_branch_checks_only_its_own_calls() {
    for control in [
        "if(true)",
        "if(!false)",
        "if(false){}else",
        "if (0) return; else",
        "if(ok){}else throw new Error();",
        "for (const input of [1])",
    ] {
        let body = format!("{control}{{{INVOKE}{ASSERT}}}");
        assert_eq!(launches(&body, "", 1), Some(1), "{control}");
    }
}

#[test]
fn nonempty_literal_test_cases_cover_restarts_only_when_the_iteration_completes() {
    let body = format!("for(const args of [[1],[],[3]]){{{INVOKE}{ASSERT}}}");
    assert_eq!(launches(&body, "", 2), Some(2));
    let guarded = format!("for(const args of [[1],[],[3]]){{{INVOKE}{ASSERT}if(done)break;}}");
    assert_eq!(launches(&guarded, "", 2), Some(1));
    let empty = format!("for(const args of []){{{INVOKE}{ASSERT}}}");
    assert_eq!(launches(&empty, "", 2), None);
}

#[test]
fn an_immediately_bound_collection_preserves_the_literal_iteration_count() {
    for (items, count) in [("[]", None), ("[1]", Some(1)), ("[1,2]", Some(2))] {
        let body = format!("const rows = {items}; for(const item of rows){{{INVOKE}{ASSERT}}}");
        assert_eq!(launches(&body, "", 2), count, "{items}");
    }
    let mutated =
        format!("const rows = [1]; rows.pop(); for(const item of rows){{{INVOKE}{ASSERT}}}");
    assert_eq!(launches(&mutated, "", 2), None);
    let truncated =
        format!("const rows=[1,2];for(const item of rows){{rows.pop();{INVOKE}{ASSERT}}}");
    assert_eq!(launches(&truncated, "", 2), Some(1));
}

#[test]
fn a_switch_that_can_leave_the_test_does_not_credit_later_children() {
    for (choice, count) in [
        ("switch(n){case 1: return; default: break;}", 1),
        (
            "switch(n){case 1: map(v=>{return v;}); break; default: break;}",
            2,
        ),
    ] {
        let body = format!("{INVOKE}{ASSERT}{choice}{INVOKE}{ASSERT}");
        assert_eq!(launches(&body, "", 2), Some(count), "{choice}");
    }
}

#[test]
fn a_locally_defined_process_object_cannot_replace_the_registered_runtime() {
    let body = format!("{INVOKE}\n{ASSERT}");
    assert_eq!(
        launches(&body, "const process={execPath:'node'};", 1),
        Some(0)
    );
}

#[test]
fn untrusted_receipts_cannot_treat_a_noop_test_as_an_assertion() {
    assert!(launches("void 0;", "", 0).is_none());
}

#[test]
fn a_shadowed_receiver_does_not_prove_the_real_entry() {
    let builder = "function build(...args){return spawnSync(process.execPath,[file,...args]);}";
    let body = format!("const build = alternate;\n{RELAUNCH}");
    assert_eq!(launches(&body, builder, 2).unwrap_or_default(), 0);
}

#[test]
fn native_observations_only_count_within_one_complete_method_interval() {
    let (_, facts, _) = execution();
    let record = &facts.processes[0];
    let stderr = "test_save (test_benchmark.Run) ... ok\n";
    let stderr_digest = bytes_digest(stderr.as_bytes());
    const LEGACY_METHOD: &str = "test_benchmark.Run.test_save";
    const ENTRY: &str = "order.py";
    let binder = LaunchBinding {
        run_id: &record.scope.run_id,
        generation: record.scope.generation,
        operation_id: &record.operation_id,
        invocation_id: &record.actor.invocation_id,
        process_id: &record.process_id,
        command_digest: &record.command_digest,
    };
    let (left, right) = passing_unittests(stderr)[LEGACY_METHOD];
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
        [launch_reference(
            record,
            &stderr_digest,
            LEGACY_METHOD,
            ENTRY,
            1
        )]
        .into()
    );
}

#[test]
fn evidence_cannot_attribute_a_same_name_package_to_a_test_module() {
    let shadows = module_shadows(["test_benchmark.py", "test_benchmark/__init__.py"].into_iter());
    assert!(shadows.contains("test_benchmark.py"));
}
