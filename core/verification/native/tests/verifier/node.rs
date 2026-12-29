use super::*;

const SUITE: &str = r#"import { test } from 'node:test';
import assert from 'node:assert/strict';
test('saved', () => assert.equal(2+2,4));
"#;

fn passing(path: &str, source: &str, argv: Value, stdout: &str) -> bool {
    let (_, mut facts, _) = execution();
    let mut manifest = Manifest::default();
    manifest
        .files
        .insert(path.to_owned(), FileVersion::new(source.as_bytes(), false));
    facts.sources.insert(path.into(), source.into());
    let record = &mut facts.processes[0];
    record.arguments = json!({"program":"node","argv":argv,"cwd":"store","input_paths":[path]});
    record.command_digest = digest(&record.arguments);
    record.input_paths = vec![path.into()];
    record.input_digest = manifest.digest();
    record.output = ExecutionOutput::Command {
        stderr: String::new(),
        stderr_digest: bytes_digest(b""),
        stdout: stdout.into(),
        stdout_digest: bytes_digest(stdout.as_bytes()),
        complete: true,
        launch_refs: Default::default(),
    };
    TestIndex::observe(&facts.processes[0], &manifest, &facts, None)
        .get(path, "saved")
        .is_some()
}

#[test]
fn node_runner_resolves_its_explicit_test_relative_to_the_selected_cwd() {
    for path in ["test.mjs", "checks.js", "scripts/saved.cjs"] {
        assert!(passing(
            &format!("store/{path}"),
            SUITE,
            json!(["--test", path]),
            "\u{2714} saved (12.1ms)\n"
        ));
    }
    assert!(!passing(
        "other/test.mjs",
        SUITE,
        json!(["--test", "test.mjs"]),
        "ok 1 - saved\n"
    ));
}

#[test]
fn node_default_discovery_accepts_regular_test_names_in_its_worktree() {
    for file in ["test.mjs", "example.test.js", "test/checks.cjs"] {
        assert!(passing(
            &format!("store/{file}"),
            SUITE,
            json!(["--test"]),
            "ok 1 - saved\n"
        ));
    }
    assert!(!passing(
        "store/examples.mjs",
        SUITE,
        json!(["--test"]),
        "ok 1 - saved\n"
    ));
}

#[test]
fn only_a_unique_registered_test_can_claim_the_printed_name() {
    for source in [
        SUITE.replace("node:test", "./mock.mjs"),
        SUITE.replace("test('saved'", "//test('saved'"),
        format!("{SUITE}\ntest('saved',()=>{{}});"),
        SUITE.replace("test('saved'", "test.skip('saved'"),
        SUITE.replace("() =>", "{skip:true}, () =>"),
        SUITE.replace("test('saved'", "if (false) test('saved'"),
    ] {
        assert!(
            !passing(
                "store/orders.test.mjs",
                &source,
                json!(["--test"]),
                "ok 1 - saved\n"
            ),
            "{source}"
        );
    }
}

#[test]
fn a_skipped_name_cannot_be_used_again_as_a_passing_result() {
    assert!(!passing(
        "store/test.mjs",
        SUITE,
        json!(["--test", "test.mjs"]),
        "ok 1 - saved # SKIP intentional\nok 2 - saved\n"
    ));
}

#[test]
fn named_node_cli_needs_its_own_launch_even_when_a_helper_is_the_only_file_changed() {
    let mut requirements = Requirements::for_turn(
        "user",
        "Test the Node CLI named store.mjs after restart.",
        "app",
        true,
    )
    .unwrap();
    requirements.select_entry(&["shared.mjs".into()].into());
    assert_eq!(requirements.cli_entry.as_deref(), Some("store.mjs"));
}

const BOUND: &str = r#"import {test} from 'node:test';
import {spawnSync} from 'node:child_process';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
const cli=resolve('jobs.mjs');
function send(op) { return spawnSync(process.execPath,[cli,op]); }
test('restart',()=>{
  const first=send('save');
  const second=send('open');
  assert.equal(first.status,0);
  assert.equal(second.status,0);
});
"#;

fn launches(source: &str, quantity: usize) -> u8 {
    let (_, mut facts, _) = execution();
    let mut manifest = Manifest::default();
    let (test, entry) = ("src/test.mjs", "src/jobs.mjs");
    for (name, data) in [(test, source), (entry, "console.log(1);")] {
        manifest
            .files
            .insert(name.into(), FileVersion::new(data.as_bytes(), false));
        facts.sources.insert(name.into(), data.into());
    }
    let record = &mut facts.processes[0];
    record.arguments =
        json!({"program":"node","argv":["--test","test.mjs"],"cwd":"src","input_paths":["src"]});
    record.command_digest = digest(&record.arguments);
    record.input_paths = vec!["src".into()];
    record.input_digest = manifest.digest();
    let stdout = "ok 1 - restart\n";
    let binding = LaunchBinding {
        run_id: &record.scope.run_id,
        generation: record.scope.generation,
        invocation_id: &record.actor.invocation_id,
        process_id: &record.process_id,
        operation_id: &record.operation_id,
        command_digest: &record.command_digest,
    };
    record.output = ExecutionOutput::Command {
        stdout: stdout.into(),
        stdout_digest: bytes_digest(stdout.as_bytes()),
        stderr: String::new(),
        stderr_digest: bytes_digest(b""),
        complete: true,
        launch_refs: binding.node_references(
            stdout.as_bytes(),
            &vec![(test.into(), entry.into()); quantity],
        ),
    };
    TestIndex::observe(&facts.processes[0], &manifest, &facts, Some(entry))
        .get(test, "restart")
        .map_or(0, |v| v.launches)
}

#[test]
fn a_nested_promise_parameter_cannot_rebind_the_module_path_resolver() {
    let source =
        format!("{BOUND}\nfunction future(){{return new Promise((resolve,reject)=>resolve(1));}}");
    assert_eq!(launches(&source, 2), 2);
}

#[test]
fn a_local_runner_parameter_cannot_inherit_the_imported_process_capability() {
    let source = BOUND.replace("send(op)", "send(op,spawnSync)");
    assert_eq!(launches(&source, 2), 0);
}

#[test]
fn two_source_invocations_still_require_two_os_observations() {
    assert_eq!(launches(BOUND, 0), 0);
    assert_eq!(launches(BOUND, 1), 1);
    assert_eq!(launches(BOUND, 2), 2);
}

const FACTORY: &str = r#"import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const entry = fileURLToPath(new URL('./jobs.mjs', import.meta.url));
function fixture(t) {
  const file = 'scratch.db';
  t.after(() => {});
  const raw = (...args) => {
    const p = spawnSync(process.execPath, [entry, ...args], {encoding:'utf8'});
    assert.equal(p.status, 0);
    return JSON.parse(p.stdout);
  };
  return {file, raw, send: data => raw(file, JSON.stringify(data))};
}
test('restart', t => {
  const {send: run} = fixture(t);
  const first = run('save');
  assert.deepEqual(run('save'), first);
});
"#;

#[test]
fn immutable_helpers_destructured_from_a_fixture_require_matching_completed_launches() {
    for suite in [
        FACTORY.to_owned(),
        FACTORY
            .replace("send: run", "send")
            .replace("run('save')", "send('save')"),
        FACTORY
            .replace("send: run", "raw")
            .replace("run('save')", "raw('save')"),
    ] {
        for n in 0..=2 {
            assert_eq!(launches(&suite, n), n as u8, "{suite}");
        }
    }
}

#[test]
fn fixture_creation_and_unused_members_are_not_launches() {
    let unused = FACTORY.replace("run('save')", "true");
    assert_eq!(launches(&unused, 2), 0);
    assert_eq!(
        launches(
            &FACTORY.replace("const first = run('save');", "const first = true;"),
            2
        ),
        1
    );
}

#[test]
fn a_closer_pattern_or_iteration_binding_hides_a_fixture_member() {
    for block in [
        "{ const {run = () => true} = {};",
        "for (const run of [() => true]) {",
    ] {
        let suite = FACTORY
            .replace("const first =", &format!("{block} const first ="))
            .replace("first);", "first); }");
        assert_eq!(launches(&suite, 2), 0, "{suite}");
    }
}

#[test]
fn untrusted_or_ambiguous_factory_members_cannot_claim_a_restart() {
    for source in [
        FACTORY.replace("const raw", "let raw"),
        FACTORY.replace("const {send", "let {send"),
        FACTORY.replace("fixture(t) {", "fixture(t, spawnSync) {"),
        FACTORY.replace("send: data =>", "send: (data, raw) =>"),
        FACTORY.replace(
            "function fixture(t) {",
            "function fixture(t) { if (t) return {};",
        ),
        FACTORY.replace("return {file, raw,", "return {file, raw, ...other,"),
        FACTORY.replace("return {file, raw,", "return {file, raw, send: fake,"),
        FACTORY.replace("send: data", "[key]: data"),
        FACTORY.replace("data))};", "data)), ...other};"),
        FACTORY.replace(
            "const {send: run}",
            "const fixture = () => ({}); const {send: run}",
        ),
        FACTORY
            .replace(
                "const {send: run} = fixture(t);",
                "const {send: run} = fixture(t); { const run = () => true;",
            )
            .replace("first);", "first); }"),
        FACTORY.replace("./jobs.mjs", "./unrelated.mjs"),
        FACTORY.replace("encoding:'utf8'", "shell:true"),
        FACTORY.replace("spawnSync}", "other as spawnSync}"),
    ] {
        assert_eq!(launches(&source, 2), 0, "{source}");
    }
}

fn direct_launcher() -> String {
    FACTORY
        .replace(
            "return {file, raw, send: data => raw(file, JSON.stringify(data))};",
            "return data => raw(file, JSON.stringify(data));",
        )
        .replace(
            "const {send: run} = fixture(t);",
            "const run = fixture(t), input = 0;",
        )
}

#[test]
fn a_called_closure_returned_by_a_local_fixture_matches_only_its_verified_processes() {
    let source = direct_launcher();
    for observed in 0..=2 {
        assert_eq!(launches(&source, observed), observed as u8);
    }
}

#[test]
fn unreachable_or_shadowed_returned_launchers_do_not_prove_a_restart() {
    let source = direct_launcher();
    for invalid in [
        source.replace("const run =", "let run ="),
        source.replace("function fixture", "async function fixture"),
        source.replace(
            "return data =>",
            "if (!t) return () => false; return data =>",
        ),
        source.replace("return data =>", "return (data, raw) =>"),
        source.replace("run('save')", "false"),
        source
            .replace("const first =", "{ const run = () => true; const first =")
            .replace("first);", "first); }"),
        source.replace("fixture(t) {", "fixture(t, spawnSync) {"),
        source.replace("const run = fixture(t)", "const run = fixture?.(t)"),
    ] {
        assert_eq!(launches(&invalid, 2), 0, "{invalid}");
    }
}

const ASYNC_CLI: &str = r#"import test from 'node:test';
import assert from 'node:assert/strict';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {fileURLToPath} from 'node:url';
async function send(op) {
    const {stdout} = await promisify(execFile)(process.execPath,
        [fileURLToPath(new URL('./jobs.mjs',import.meta.url)), op]);
    assert.match(stdout, /done/);
    return stdout;
}
test('restart', async () => {
    const first = await send('save');
    const second = await send('reopen');
    assert.equal(second, first);
});
"#;

#[test]
fn a_promisified_exec_file_can_prove_a_restart_only_up_to_the_observed_count() {
    for count in 0..=2 {
        assert_eq!(launches(ASYNC_CLI, count), count as u8);
    }
}

#[test]
fn a_module_constant_can_bind_the_imported_async_process_launcher() {
    let suite = ASYNC_CLI.replace("promisify(execFile)(", "run(").replace(
        "async function send",
        "const run=promisify(execFile);\nasync function send",
    );
    assert_eq!(launches(&suite, 2), 2);
    assert_eq!(launches(&suite.replace("send(op)", "send(op, run)"), 2), 0);
}

#[test]
fn an_untrusted_promise_wrapper_or_another_target_cannot_claim_launch_receipts() {
    for source in [
        ASYNC_CLI.replace("'node:util'", "'./other.mjs'"),
        ASYNC_CLI.replace("'node:child_process'", "'./runner.mjs'"),
        ASYNC_CLI.replace("send(op)", "send(op, promisify)"),
        ASYNC_CLI.replace("send(op)", "send(op, execFile)"),
        ASYNC_CLI.replace("execFile", "exec"),
        ASYNC_CLI.replace("./jobs.mjs", "./other.mjs"),
        ASYNC_CLI.replace(", op]);", ", op], {shell:true});"),
    ] {
        assert_eq!(launches(&source, 2), 0, "{source}");
    }
}
