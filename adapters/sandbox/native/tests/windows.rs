#![cfg(windows)]

#[path = "windows/shells.rs"]
mod shells;

use std::fs;
use std::io;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::thread;
use std::time::{Duration, Instant, SystemTime};

use tempfile::TempDir;
use zeekagent_sandbox::{
    Access, CommandRequest, Error, Execution, PreparedCommand, Sandbox, StopToken, Termination,
    Toolchain, Workspace,
};
use zeekagent_security::{Authority, Binding, Decision, Denial, PermissionLevel};

fn broker() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../../resources/vendor/mxc/win32-x86_64/wxc-exec.exe")
        .canonicalize()
        .expect("The pinned Windows container must be in the checkout.")
}

fn sandbox() -> &'static Sandbox {
    static SANDBOX: OnceLock<Sandbox> = OnceLock::new();
    SANDBOX.get_or_init(|| {
        let installed = PathBuf::from(std::env::var_os("ProgramFiles").unwrap()).join("nodejs");
        Sandbox::probe(
            &broker(),
            [Toolchain {
                name: "node".into(),
                executable: installed.join("node.exe"),
                installation: Some(installed),
            }],
        )
        .expect("A working PSEC backend and the project's Node installation are required.")
    })
}

struct Fixture {
    _base: TempDir,
    workspace: Workspace,
    root: PathBuf,
    outside: PathBuf,
}

fn fixture() -> Fixture {
    let base = tempfile::tempdir().unwrap();
    let root = base.path().join("project with spaces");
    fs::create_dir(&root).unwrap();
    let outside = base.path().join("outside.txt");
    fs::write(&outside, "unchanged").unwrap();
    Fixture {
        workspace: sandbox().workspace("workspace", &root, &[]).unwrap(),
        _base: base,
        root,
        outside,
    }
}

fn authority() -> Authority {
    Authority {
        binding: Binding {
            workspace_id: "workspace".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: "op".into(),
            database_generation: 1,
            run_generation: 2,
            permission_revision: 3,
            lease_token: "lease".into(),
        },
        expires_at: SystemTime::now() + Duration::from_secs(60),
        automatic: PermissionLevel::WorkspaceFull,
        limits: Vec::new(),
    }
}

fn node(script: &str) -> CommandRequest {
    CommandRequest {
        program: "node".into(),
        arguments: vec!["-e".into(), script.into()],
        cwd: ".".into(),
        access: Access::WorkspaceWrite,
        timeout: Duration::from_secs(15),
        output_limit: 32768,
    }
}

fn allow(prepared: &PreparedCommand, live: &Authority) -> zeekagent_security::AuthorizedAction {
    let Decision::Allow(grant) = live.decide(prepared.action()) else {
        panic!("Expected automatic permission for a contained command.")
    };
    grant
}

fn run(workspace: &Workspace, request: CommandRequest) -> Execution {
    let command = workspace.prepare(request).unwrap();
    let live = authority();
    let grant = allow(&command, &live);
    command
        .run(grant, &StopToken::default(), |_| Ok(()), || Ok(live))
        .unwrap()
}

#[test]
fn mcp_interactive_pipe_preserves_request_order_inside_readonly_container() {
    let fixture = fixture();
    let mut request = node(
        r#"
        const fs=require('fs');
        const reader=require('readline').createInterface({input:process.stdin});
        reader.on('line', line => {
            let blocked=false;
            try { fs.writeFileSync('unexpected','no'); } catch { blocked=true; }
            process.stdout.write(JSON.stringify({line,blocked})+'\n');
        });
    "#,
    );
    request.access = Access::ReadOnly;
    let work = fixture.workspace.prepare_mcp(request, [41; 32]).unwrap();
    let auth = authority();
    let Decision::Ask(challenge) = auth.decide(work.action()) else {
        panic!("A dedicated approval is required")
    };
    let grant = challenge
        .approve_once(&auth.binding, work.action().fingerprint)
        .unwrap();
    let mut channel = work.open(grant, |_| Ok(()), || Ok(auth.clone())).unwrap();
    assert!(channel.send(b"one\ntwo".to_vec()).is_err());
    for line in ["first", "second"] {
        channel.send(line.as_bytes().to_vec()).unwrap();
        let deadline = Instant::now() + Duration::from_secs(5);
        let result = loop {
            if let Some(bytes) = channel.poll().unwrap() {
                break bytes;
            }
            assert!(
                Instant::now() < deadline,
                "No response from container stdin"
            );
            thread::sleep(Duration::from_millis(5));
        };
        let value: serde_json::Value = serde_json::from_slice(&result).unwrap();
        assert_eq!(value["line"], line);
        assert_eq!(value["blocked"], true);
    }
    assert!(!fixture.root.join("unexpected").exists());
}

#[test]
fn a_container_can_create_a_workspace_file() {
    let f = fixture();
    let result = run(
        &f.workspace,
        node("require('fs').writeFileSync('README.md', 'ok'); console.log('done');"),
    );
    assert!(
        result.receipt.success(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(fs::read_to_string(f.root.join("README.md")).unwrap(), "ok");
    assert_eq!(String::from_utf8(result.stdout).unwrap().trim(), "done");
}

#[test]
fn a_descendant_cannot_modify_an_external_file() {
    let f = fixture();
    let script = r#"
        const js = "try { require('fs').writeFileSync(process.argv[1], 'escaped'); process.exit(1) }" +
            "catch(e) { process.exit(e.code === 'EPERM' || e.code === 'EACCES' ? 0 : 2) }";
        const result = require('child_process').spawnSync(process.execPath, ['-e', js, process.argv[1]]);
        process.exit(result.status ?? 3);
    "#;
    let mut request = node(script);
    request
        .arguments
        .push(f.outside.to_str().unwrap().to_owned());
    let result = run(&f.workspace, request);
    assert!(
        result.receipt.success(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert!(result.receipt.owned_processes >= 3);
    assert_eq!(fs::read_to_string(&f.outside).unwrap(), "unchanged");
}

#[test]
fn a_contained_command_cannot_connect_to_a_host_listener() {
    let f = fixture();
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    listener.set_nonblocking(true).unwrap();
    let mut request = node(
        r#"
        const socket = require('net').connect(+process.argv[1], '127.0.0.1');
        socket.once('connect', () => process.exit(1));
        socket.once('error', () => process.exit(0));
        socket.setTimeout(2000, () => process.exit(0));
    "#,
    );
    request
        .arguments
        .push(listener.local_addr().unwrap().port().to_string());
    let result = run(&f.workspace, request);
    assert!(
        result.receipt.success(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(
        listener.accept().unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
}

#[test]
fn cancellation_stops_the_broker_and_nested_child_tree() {
    let f = fixture();
    let prepared = f
        .workspace
        .prepare(node(
            r#"
        const js = "require('fs').writeFileSync('ready', ''+process.pid);setInterval(()=>{}, 100);";
        require('child_process').spawn(process.execPath, ['-e', js], {stdio: 'inherit'});
        setInterval(()=>{}, 100);
    "#,
        ))
        .unwrap();
    let live = authority();
    let grant = allow(&prepared, &live);
    let token = StopToken::default();
    let child = token.clone();
    let worker = thread::spawn(move || prepared.run(grant, &child, |_| Ok(()), || Ok(live)));
    let deadline = Instant::now() + Duration::from_secs(10);
    while Instant::now() < deadline && !worker.is_finished() && !f.root.join("ready").exists() {
        thread::sleep(Duration::from_millis(10));
    }
    token.cancel();
    let result = worker.join().unwrap().unwrap();
    assert!(
        f.root.join("ready").exists(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(result.receipt.termination, Termination::Cancelled);
    assert!(result.receipt.owned_processes >= 3);
}

#[test]
fn a_lost_completion_cannot_be_recovered_from_a_pid_or_file_alone() {
    let f = fixture();
    let prepared = f
        .workspace
        .prepare(node("require('fs').writeFileSync('changed', 'ok')"))
        .unwrap();
    let live = authority();
    let grant = allow(&prepared, &live);
    let mut durable = None;
    let result = prepared
        .run(
            grant,
            &StopToken::default(),
            |record| {
                assert!(!f.root.join("changed").exists());
                durable = Some(serde_json::to_vec(record).unwrap());
                Ok(())
            },
            || Ok(live),
        )
        .unwrap();
    assert!(result.receipt.success());
    assert!(f.root.join("changed").exists());
    let record: zeekagent_sandbox::LaunchRecord =
        serde_json::from_slice(&durable.unwrap()).unwrap();
    assert!(matches!(record.reconcile(None), Err(Error::Unknown(_))));
    assert!(record.reconcile(Some(&result.receipt)).unwrap().success());
}

#[test]
fn a_grant_bound_to_another_command_cannot_register_a_launch() {
    let f = fixture();
    let live = authority();
    let original = f.workspace.prepare(node("console.log('first')")).unwrap();
    let replacement = f.workspace.prepare(node("console.log('other')")).unwrap();
    let grant = allow(&original, &live);
    let mut registered = false;
    let result = replacement.run(
        grant,
        &StopToken::default(),
        |_| {
            registered = true;
            Ok(())
        },
        || Ok(live),
    );
    assert!(matches!(result, Err(Error::Denied(Denial::Changed))));
    assert!(
        !registered,
        "A mismatched action must not appear in the durable journal."
    );
}

#[test]
fn node_eval_does_not_inherit_a_parent_projects_package_or_its_files() {
    let f = fixture();
    let manifest = f.root.parent().unwrap().join("package.json");
    fs::write(&manifest, r#"{"name":"external-project","type":"module"}"#).unwrap();
    let mut request = node(
        r#"
        const fs = require('node:fs');
        for (const external of ['../package.json', '../outside.txt']) {
            try { fs.readFileSync(external); process.exit(42); }
            catch (e) { if (!['EPERM','EACCES','ENOENT'].includes(e.code)) throw e; }
        }
        console.log('local only');
    "#,
    );
    request.access = Access::ReadOnly;
    let result = run(&f.workspace, request);
    assert!(
        result.receipt.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(String::from_utf8_lossy(&result.stdout).trim(), "local only");
    assert!(!f.root.join("package.json").exists());
}

#[test]
fn a_node_test_child_uses_a_disposable_temp_folder_without_extra_read_access() {
    let f = fixture();
    let script = r#"
        import test from 'node:test';
        import fs from 'node:fs';
        import os from 'node:os';
        import path from 'node:path';
        import assert from 'node:assert/strict';
        test('private temporary folder', () => {
            const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'node-run-'));
            fs.writeFileSync(path.join(dir, 'inside.txt'), 'yes');
            assert.throws(() => fs.readFileSync('../outside.txt'));
            fs.writeFileSync('temp-path', dir);
        });
    "#;
    fs::write(f.root.join("temporary.test.mjs"), script).unwrap();
    let mut request = node("");
    request.arguments = vec!["--test".into(), "temporary.test.mjs".into()];
    let result = run(&f.workspace, request);
    assert!(
        result.receipt.success(),
        "{} {}",
        String::from_utf8_lossy(&result.stderr),
        String::from_utf8_lossy(&result.stdout)
    );
    let dir = PathBuf::from(fs::read_to_string(f.root.join("temp-path")).unwrap());
    assert!(dir.is_absolute());
    assert!(!dir.exists());
}

#[test]
fn withdrawing_permission_after_registration_keeps_the_process_suspended() {
    let f = fixture();
    let prepared = f
        .workspace
        .prepare(node("require('fs').writeFileSync('should-not-exist', '')"))
        .unwrap();
    let mut live = authority();
    let grant = allow(&prepared, &live);
    let result = prepared.run(
        grant,
        &StopToken::default(),
        |_| Ok(()),
        || {
            live.binding.permission_revision += 1;
            Ok(live)
        },
    );
    assert!(matches!(result, Err(Error::Denied(Denial::Changed))));
    assert!(!f.root.join("should-not-exist").exists());
}

#[test]
fn registration_failure_cannot_execute_the_command() {
    let f = fixture();
    let prepared = f
        .workspace
        .prepare(node("require('fs').writeFileSync('should-not-exist', '')"))
        .unwrap();
    let live = authority();
    let grant = allow(&prepared, &live);
    let result = prepared.run(
        grant,
        &StopToken::default(),
        |_| Err(io::Error::other("Storage is unavailable.")),
        || Ok(live),
    );
    assert!(matches!(result, Err(Error::Preparation(_))));
    assert!(!f.root.join("should-not-exist").exists());
}

#[test]
fn a_directory_substituted_after_admission_does_not_receive_the_command() {
    let f = fixture();
    fs::create_dir(f.root.join("destination")).unwrap();
    let mut request = node("require('fs').writeFileSync('unexpected', '')");
    request.cwd = "destination".into();
    let prepared = f.workspace.prepare(request).unwrap();
    let live = authority();
    let grant = allow(&prepared, &live);
    fs::rename(f.root.join("destination"), f.root.join("previous")).unwrap();
    fs::create_dir(f.root.join("destination")).unwrap();
    let result = prepared.run(
        grant,
        &StopToken::default(),
        |_| panic!("Unexpected registration"),
        || Ok(live),
    );
    assert!(matches!(result, Err(Error::Denied(Denial::Changed))));
    assert!(!f.root.join("destination/unexpected").exists());
}

#[test]
fn lexical_traversal_and_device_paths_are_not_eligible_for_execution() {
    let f = fixture();
    for target in [
        "..",
        "../other",
        r"C:target",
        r"C:\",
        r"\\host\share",
        r"\\?\C:\",
        "NUL",
        "a:b",
        "dot.",
    ] {
        let mut request = node("");
        request.cwd = target.into();
        assert!(
            matches!(f.workspace.prepare(request), Err(Error::Invalid(_))),
            "{target}"
        );
    }
}

#[test]
fn a_readonly_validation_can_read_inputs_but_cannot_mutate_them() {
    let f = fixture();
    fs::write(f.root.join("data.txt"), "sample").unwrap();
    let mut request = node(
        r#"
        const fs = require("fs");
        if (fs.readFileSync("data.txt", "utf8") !== "sample") process.exit(1);
        fs.writeFileSync(require("path").join(process.env.TEMP, "private.txt"), "ok");
        try { fs.writeFileSync("data.txt", "changed"); process.exit(2); }
        catch (err) { if (!["EPERM", "EACCES"].includes(err.code)) throw err; }
    "#,
    );
    request.access = Access::ReadOnly;
    let mut live = authority();
    live.automatic = PermissionLevel::WorkspaceReadonly;
    let prepared = f.workspace.prepare(request).unwrap();
    let grant = allow(&prepared, &live);
    let result = prepared
        .run(grant, &StopToken::default(), |_| Ok(()), || Ok(live))
        .unwrap();
    assert!(
        result.receipt.success(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(
        fs::read_to_string(f.root.join("data.txt")).unwrap(),
        "sample"
    );
}

#[test]
fn a_contained_command_cannot_change_the_workspace_configuration() {
    let scene = fixture();
    let root = scene.root.join(".zeek");
    fs::create_dir(&root).unwrap();
    fs::write(root.join("config.yaml"), b"settings: {}").unwrap();
    let program = r#"const fs=require('fs');
        try{fs.writeFileSync('.zeek/config.yaml','wrong')}
        catch(e){if(['EPERM','EACCES'].includes(e.code))process.exit(31);throw e;}"#;
    let result = run(&scene.workspace, node(program));
    assert_eq!(result.receipt.exit_code, 31);
    assert_eq!(fs::read(root.join("config.yaml")).unwrap(), b"settings: {}");
}

#[test]
fn workspace_permissions_do_not_allow_commands_to_write_git_metadata() {
    let f = fixture();
    fs::create_dir(f.root.join(".git")).unwrap();
    fs::write(f.root.join(".git/config"), "original").unwrap();
    let result = run(
        &f.workspace,
        node(
            r#"
        try { require('fs').writeFileSync('.git/config','changed'); process.exit(1); }
        catch (err) { if (!['EPERM','EACCES'].includes(err.code)) throw err; }
    "#,
        ),
    );
    assert!(
        result.receipt.success(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(
        fs::read_to_string(f.root.join(".git/config")).unwrap(),
        "original"
    );
}

#[test]
fn stdout_and_stderr_share_one_byte_limit() {
    let f = fixture();
    let mut request =
        node("process.stderr.write('0123456789'); process.stdout.write('a'.repeat(50000));");
    request.output_limit = 20;
    let result = run(&f.workspace, request);
    assert_eq!(result.receipt.termination, Termination::OutputLimit);
    assert_eq!(result.stdout.len() + result.stderr.len(), 20);
}

#[test]
fn an_overdue_command_cannot_be_reported_as_successful() {
    let f = fixture();
    let mut request = node("setInterval(()=>{}, 200)");
    request.timeout = Duration::from_millis(400);
    let result = run(&f.workspace, request);
    assert_eq!(result.receipt.termination, Termination::Timeout);
    assert!(!result.receipt.success());
}

#[test]
fn launch_arguments_survive_quoting_without_an_intermediate_shell() {
    let f = fixture();
    let mut request = node("console.log(JSON.stringify(process.argv.slice(1)))");
    let values = [
        "",
        "with space",
        "\"double quote\"",
        r"backslash \",
        "work-\u{263a}",
    ];
    request.arguments.extend(values.map(str::to_owned));
    let result = run(&f.workspace, request);
    assert!(
        result.receipt.success(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(
        serde_json::from_slice::<Vec<String>>(&result.stdout).unwrap(),
        values
    );
}

#[test]
fn an_unverified_executor_is_never_launched() {
    let tmp = tempfile::tempdir().unwrap();
    let untrusted = tmp.path().join("wxc-exec.exe");
    fs::write(&untrusted, b"untrusted").unwrap();
    assert!(matches!(
        Sandbox::probe(&untrusted, []),
        Err(Error::Unsupported)
    ));
}

#[test]
fn a_real_validation_uses_only_the_frozen_declared_inputs() {
    use zeekagent_sandbox::CaptureSettings;
    use zeekagent_security::{FileScope, PathTarget};
    let f = fixture();
    let original = f.root.join("source.txt");
    fs::write(&original, b"version one").unwrap();
    fs::write(f.root.join("private.txt"), b"not declared").unwrap();
    let request = f
        .workspace
        .files(FileScope::default())
        .prepare_snapshot(CaptureSettings {
            inputs: Some(vec![PathTarget::file("source.txt").unwrap()]),
            ..Default::default()
        })
        .unwrap();
    let mut live = authority();
    live.automatic = PermissionLevel::WorkspaceReadonly;
    let Decision::Allow(grant) = live.decide(request.action()) else {
        panic!("Expected validation access")
    };
    let frozen = request
        .capture(grant, &StopToken::default(), || Ok(live.clone()))
        .unwrap();
    assert_eq!(frozen.manifest().files.len(), 1);
    let digest = frozen.digest().to_owned();
    fs::write(&original, b"version two").unwrap();
    let mut request = node(
        r#"
        const fs=require('node:fs');
        if(fs.readFileSync('source.txt','utf8')!=='version one') process.exit(1);
        if(fs.existsSync('private.txt')) process.exit(2);
        try { fs.readFileSync(process.argv[1]); process.exit(3); }
        catch(e) { if(!['EACCES','EPERM'].includes(e.code)) throw e; }
        try { fs.writeFileSync('source.txt','changed'); process.exit(4); }
        catch(e) { if(!['EACCES','EPERM'].includes(e.code)) throw e; }
    "#,
    );
    request
        .arguments
        .push(original.to_str().unwrap().to_owned());
    request.access = Access::ReadOnly;
    let prepared = frozen.prepare_validation(sandbox(), request).unwrap();
    drop(frozen);
    live.binding.operation_id = "validation".into();
    let grant = allow(&prepared, &live);
    let result = prepared
        .run(grant, &StopToken::default(), |_| Ok(()), || Ok(live))
        .unwrap();
    assert!(
        result.receipt.success(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(result.receipt.launch.input_digest, Some(digest));
    assert_eq!(fs::read(&original).unwrap(), b"version two");
}

#[test]
fn validation_cannot_reuse_a_previous_runs_snapshot() {
    let f = fixture();
    fs::write(f.root.join("source.txt"), b"one").unwrap();
    let source = f
        .workspace
        .files(Default::default())
        .prepare_snapshot(Default::default())
        .unwrap();
    let mut live = authority();
    let Decision::Allow(grant) = live.decide(source.action()) else {
        panic!("Expected validation access")
    };
    let frozen = source
        .capture(grant, &StopToken::default(), || Ok(live.clone()))
        .unwrap();
    let mut request = node(r#"process.exit(0)"#);
    request.access = Access::ReadOnly;
    let prepared = frozen.prepare_validation(sandbox(), request).unwrap();
    live.binding.run_id = "other-run".into();
    let grant = allow(&prepared, &live);
    let result = prepared.run(
        grant,
        &StopToken::default(),
        |_| Err(io::Error::other("registered")),
        || Ok(live),
    );
    assert!(matches!(
        result,
        Err(Error::Denied(zeekagent_security::Denial::Changed))
    ));
}

fn native_runner() -> &'static [u8] {
    static IMAGE: OnceLock<Vec<u8>> = OnceLock::new();
    IMAGE.get_or_init(|| {
        let directory = tempfile::tempdir().unwrap();
        let binary = directory.path().join("runner.exe");
        let status = std::process::Command::new(option_env!("RUSTC").unwrap_or("rustc"))
            .args(["--edition=2024", "-Ctarget-feature=+crt-static", "-o"])
            .arg(&binary)
            .arg(Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/validation_process.rs"))
            .status()
            .unwrap();
        assert!(status.success());
        fs::read(binary).unwrap()
    })
}

fn observed_validation(scenario: &str) -> Execution {
    let base = tempfile::tempdir().unwrap();
    let installed = base.path().join("native process fixture");
    fs::create_dir(&installed).unwrap();
    // Use the image and argument shape recognized by the OS monitor.
    fs::write(installed.join("python.exe"), native_runner()).unwrap();
    let sandbox = Sandbox::probe(
        &broker(),
        [Toolchain {
            name: "python".into(),
            executable: installed.join("python.exe"),
            installation: Some(installed),
        }],
    )
    .unwrap();
    let root = base.path().join("source with spaces");
    fs::create_dir(&root).unwrap();
    fs::write(root.join("book.py"), b"marker").unwrap();
    let workspace = sandbox.workspace("workspace", &root, &[]).unwrap();
    let requested = workspace
        .files(Default::default())
        .prepare_snapshot(Default::default())
        .unwrap();
    let mut live = authority();
    live.automatic = PermissionLevel::WorkspaceReadonly;
    let Decision::Allow(grant) = live.decide(requested.action()) else {
        panic!("Expected read permission")
    };
    let frozen = requested
        .capture(grant, &StopToken::default(), || Ok(live.clone()))
        .unwrap();
    let prepared = frozen
        .prepare_validation(
            &sandbox,
            CommandRequest {
                program: "python".into(),
                arguments: ["-B", "-m", "unittest", "-v", scenario]
                    .into_iter()
                    .map(String::from)
                    .collect(),
                cwd: ".".into(),
                access: Access::ReadOnly,
                timeout: Duration::from_secs(15),
                output_limit: 32768,
            },
        )
        .unwrap();
    live.binding.operation_id = "validation".into();
    let grant = allow(&prepared, &live);
    let observed = prepared
        .run(grant, &StopToken::default(), |_| Ok(()), || Ok(live))
        .unwrap();
    assert!(
        observed.receipt.success(),
        "Synthetic validation failed: {}",
        String::from_utf8_lossy(&observed.stderr)
    );
    observed
}

#[test]
fn validation_records_native_restart_inside_the_passing_method() {
    let result = observed_validation("direct");
    let stderr = std::str::from_utf8(&result.stderr).unwrap();
    let left = stderr.find(" ... ok").unwrap();
    assert_eq!(result.launches.len(), 2);
    for (path, start, end) in &result.launches {
        assert_eq!(path, "book.py");
        assert!(left <= *start && start <= end && *end <= left + 5);
    }
}

#[test]
fn validation_rejects_a_command_printed_by_the_test() {
    let result = observed_validation("output");
    assert!(result.launches.is_empty());
}

#[test]
fn validation_rejects_a_grandchild_of_the_test_runner() {
    let result = observed_validation("indirect");
    assert!(result.launches.is_empty());
}

fn node_validation(code: &str) -> Execution {
    let f = fixture();
    fs::write(f.root.join("entry.mjs"), "console.log('ok');").unwrap();
    fs::write(
        f.root.join("test.mjs"),
        format!(
            r#"
        import assert from 'node:assert/strict';
        import test from 'node:test';
        import {{join}} from 'node:path';
        import {{spawnSync}} from 'node:child_process';
        const program=join(import.meta.dirname,'entry.mjs');
        test('example',()=>{{ {code} }});
    "#
        ),
    )
    .unwrap();
    let source = f
        .workspace
        .files(Default::default())
        .prepare_snapshot(Default::default())
        .unwrap();
    let live = authority();
    let Decision::Allow(grant) = live.decide(source.action()) else {
        panic!("read permission")
    };
    let frozen = source
        .capture(grant, &StopToken::default(), || Ok(live.clone()))
        .unwrap();
    let mut req = node("");
    req.arguments = vec!["--test".into(), "test.mjs".into()];
    req.access = Access::ReadOnly;
    let prepared = frozen.prepare_validation(sandbox(), req).unwrap();
    let grant = allow(&prepared, &live);
    let result = prepared
        .run(grant, &StopToken::default(), |_| Ok(()), || Ok(live))
        .unwrap();
    assert!(
        result.receipt.success(),
        "{} {}",
        String::from_utf8_lossy(&result.stdout),
        String::from_utf8_lossy(&result.stderr)
    );
    result
}

#[test]
fn node_validation_binds_completed_children_to_the_real_test_worker() {
    let run = node_validation(
        "for(let i=0;i<2;i++){assert.equal(spawnSync(process.execPath,[program]).status,0);}",
    );
    assert_eq!(
        run.node_launches,
        vec![("test.mjs".to_owned(), "entry.mjs".to_owned()); 2]
    );
    assert!(run.launches.is_empty());
}

#[test]
fn node_validation_never_attributes_a_grandchild_or_printed_command_to_a_test() {
    let run = node_validation(
        r#"console.log(process.execPath, program);
        const wrapper="require('child_process').execFileSync(process.execPath,[process.argv[1]])";
        assert.equal(spawnSync(process.execPath,['-e',wrapper,program]).status,0);"#,
    );
    assert!(run.node_launches.is_empty());
}
