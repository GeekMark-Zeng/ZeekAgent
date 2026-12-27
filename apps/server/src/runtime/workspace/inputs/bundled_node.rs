//! Exercise the real Windows broker with an empty system tool registry.
use super::*;
use std::{fs, time::Duration};

fn installed_copy() -> tempfile::TempDir {
    let root = tempfile::tempdir().unwrap();
    let browser = root.path().join("browser_sdk");
    fs::create_dir(&browser).unwrap();
    let prepared = Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(2)
        .unwrap()
        .join("desktop-resources/core-runtime");
    for name in ["wxc-exec.exe", "browser_sdk/node.exe"] {
        fs::copy(prepared.join(name), root.path().join(name)).unwrap();
    }
    fs::write(browser.join("sibling.txt"), b"private fixture").unwrap();
    root
}

#[test]
#[ignore = "requires the pinned Windows package from npm run prepare:sidecar"]
fn clean_machine_gets_only_the_standalone_node_image() {
    let inspect = r#"
        const fs = require('node:fs'), path = require('node:path');
        const home = path.dirname(process.execPath);
        if (path.basename(home) !== 'browser_sdk') process.exit(20);
        for (const file of ['sibling.txt', '../wxc-exec.exe']) {
            try {
                fs.readFileSync(path.resolve(home, file));
                process.exit(21);
            } catch (e) {
                if (!['EPERM', 'EACCES', 'ENOENT'].includes(e.code)) throw e;
            }
        }
        console.log('isolated-node');
    "#;
    check_command(&["-e", inspect], &[]);
}

#[test]
#[ignore = "requires the pinned Windows package from npm run prepare:sidecar"]
fn nested_node_workspace_reads_its_own_module_without_external_package_access() {
    let main = r#"
        const fs = require('node:fs');
        try { fs.readFileSync('../package.json'); process.exit(22); }
        catch (e) { if (!['EPERM','EACCES','ENOENT'].includes(e.code)) throw e; }
        console.log(require('./value.js'));
    "#;
    check_command(
        &["app.js"],
        &[
            ("app.js", main),
            ("value.js", "module.exports = 'isolated-node';"),
        ],
    );
}

#[test]
#[ignore = "requires the pinned Windows package from npm run prepare:sidecar"]
fn nested_module_keeps_the_workspaces_own_module_format() {
    check_command(
        &["app.js"],
        &[
            ("package.json", r#"{"type":"module"}"#),
            (
                "app.js",
                "import answer from './local.js'; console.log(answer);",
            ),
            ("local.js", "export default 'isolated-node';"),
        ],
    );
}

#[test]
#[ignore = "requires the pinned Windows package from npm run prepare:sidecar"]
fn nested_node_workspace_honors_invalid_local_metadata() {
    let result = run_node(
        &["app.js"],
        &[
            ("package.json", "{not valid"),
            ("app.js", "console.log('unexpected');"),
        ],
    );
    assert!(!result.receipt.success());
    assert!(result.stdout.is_empty());
    assert!(String::from_utf8_lossy(&result.stderr).contains("ERR_INVALID_PACKAGE_CONFIG"));
}

#[test]
#[ignore = "requires the pinned Windows package from npm run prepare:sidecar"]
fn nested_node_workspace_preserves_module_relative_reads_and_detection() {
    check_command(
        &["src/main.js"],
        &[
            (
                "src/main.js",
                r#"
                import fs from 'node:fs';
                import answer from './value.js';
                if (fs.readFileSync(new URL('./note', import.meta.url), 'utf8') !== answer) process.exit(42);
                console.log(answer);
            "#,
            ),
            ("src/value.js", "export default 'isolated-node';"),
            ("src/note", "isolated-node"),
        ],
    );
}

#[test]
#[ignore = "requires the pinned Windows package from npm run prepare:sidecar"]
fn nested_node_test_workers_resolve_relative_sources_and_keep_their_own_temp_directory() {
    let result = run_node(
        &["--test", "checks.test.js"],
        &[
            (
                "checks.test.js",
                r#"
                const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
                require('node:test')('check source', () => {
                    const assert = require('node:assert/strict');
                    const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'session-'));
                    assert.equal(require('./value.js'), 'yes');
                    assert.throws(() => fs.readFileSync('../package.json'));
                    fs.writeFileSync(path.join(scratch, 'inside'), 'ok');
                });
            "#,
            ),
            ("value.js", "module.exports = 'yes';"),
        ],
    );
    assert!(
        result.receipt.success(),
        "{} {}",
        String::from_utf8_lossy(&result.stderr),
        String::from_utf8_lossy(&result.stdout)
    );
    assert!(String::from_utf8_lossy(&result.stdout).contains("check source"));
}

fn run_node(args: &[&str], files: &[(&str, &str)]) -> native::Execution {
    let runtime = installed_copy();
    let broker = runtime.path().join("wxc-exec.exe");
    let sandbox = Programs::select(&broker, vec![], true).unwrap();
    assert_eq!(sandbox.programs().collect::<Vec<_>>(), ["node"]);
    let parent = tempfile::tempdir().unwrap();
    fs::write(parent.path().join("package.json"), r#"{"type":"module"}"#).unwrap();
    let project = parent.path().join("inner project");
    fs::create_dir(&project).unwrap();
    for (name, content) in files {
        let path = project.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, content).unwrap();
    }
    let workspace = sandbox
        .workspace("project", &project, &[runtime.path().to_owned()])
        .unwrap();
    let plan = workspace
        .prepare(native::CommandRequest {
            program: "node".into(),
            arguments: args.iter().map(|s| s.to_string()).collect(),
            cwd: ".".into(),
            access: native::Access::ReadOnly,
            timeout: Duration::from_secs(15),
            output_limit: 4096,
        })
        .unwrap();
    let auth = Authority {
        binding: Binding {
            workspace_id: "project".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: "operation".into(),
            lease_token: "lease".into(),
            database_generation: 1,
            run_generation: 1,
            permission_revision: 1,
        },
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: vec![],
        expires_at: SystemTime::now() + Duration::from_secs(30),
    };
    let Decision::Allow(grant) = auth.decide(plan.action()) else {
        panic!("Expected a contained read-only command")
    };
    let result = plan
        .run(grant, &StopToken::default(), |_| Ok(()), || Ok(auth))
        .unwrap();
    assert_eq!(
        fs::read_dir(&project).unwrap().count(),
        files
            .iter()
            .map(|(n, _)| n.split('/').next())
            .collect::<std::collections::BTreeSet<_>>()
            .len()
    );
    result
}

fn check_command(args: &[&str], files: &[(&str, &str)]) {
    let result = run_node(args, files);
    assert!(
        result.receipt.success(),
        "{:?} {}",
        result.receipt,
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(
        String::from_utf8(result.stdout).unwrap().trim(),
        "isolated-node"
    );
}

#[test]
#[ignore = "requires the pinned Windows package from npm run prepare:sidecar"]
fn a_workspace_cannot_expand_access_from_node_to_its_companion_files() {
    let runtime = installed_copy();
    let sandbox = Programs::select(&runtime.path().join("wxc-exec.exe"), vec![], true).unwrap();
    let sdk = runtime.path().join("browser_sdk");
    assert!(sandbox.workspace("project", &sdk, &[]).is_err());
}

#[test]
#[ignore = "requires the pinned Windows package from npm run prepare:sidecar"]
fn a_hard_link_does_not_identify_the_authorized_standalone_image() {
    let runtime = installed_copy();
    fs::hard_link(
        runtime.path().join("browser_sdk/node.exe"),
        runtime.path().join("other.exe"),
    )
    .unwrap();
    let invalid = Programs::select(&runtime.path().join("wxc-exec.exe"), vec![], true);
    assert!(matches!(invalid, Err(native::Error::Unsupported)));
}

fn untrusted_runtime() -> tempfile::TempDir {
    let root = tempfile::tempdir().unwrap();
    let broker = Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(2)
        .unwrap()
        .join("resources/vendor/mxc/win32-x86_64/wxc-exec.exe");
    fs::copy(broker, root.path().join("wxc-exec.exe")).unwrap();
    let sdk = root.path().join("browser_sdk");
    fs::create_dir(&sdk).unwrap();
    fs::write(sdk.join("node.exe"), b"changed").unwrap();
    fs::write(sdk.join("node-runtime.json"), b"unauthenticated").unwrap();
    root
}

#[test]
fn changed_bundle_is_unavailable_on_a_clean_machine() {
    let runtime = untrusted_runtime();
    let result = Programs::select(&runtime.path().join("wxc-exec.exe"), vec![], true);
    assert!(matches!(result, Err(native::Error::Unsupported)));
}

#[test]
fn a_registered_system_node_keeps_priority_over_the_bundle() {
    let runtime = untrusted_runtime();
    let installation = PathBuf::from(std::env::var_os("ProgramFiles").unwrap()).join("nodejs");
    let system = || Toolchain {
        name: "node".to_owned(),
        executable: installation.join("node.exe"),
        installation: Some(installation.clone()),
    };
    let broker = runtime.path().join("wxc-exec.exe");
    let installed = Programs::select(&broker, vec![system()], true).unwrap();
    let regular = Sandbox::probe(&broker, [system()]).unwrap();
    assert_eq!(
        installed.fingerprint().unwrap(),
        regular.fingerprint().unwrap()
    );
}
