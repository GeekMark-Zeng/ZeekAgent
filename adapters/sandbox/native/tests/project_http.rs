//! Opt-in end-to-end check with a fresh copy of the installed runtime's WSGI demo.
//! Build the native browser worker before running this Windows test.
#![cfg(windows)]

use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant, SystemTime},
};

use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::{Value, json};
use zeekagent_sandbox::{AuthorizedService, Error, Sandbox, StdioSession, StopToken, Toolchain};
use zeekagent_security::{
    Authority, Binding, Decision, Effect, PermissionLevel, ProposedAction, Targets,
};

fn authority() -> Authority {
    Authority {
        binding: Binding {
            workspace_id: "project".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: "http".into(),
            database_generation: 1,
            run_generation: 1,
            permission_revision: 1,
            lease_token: "held".into(),
        },
        expires_at: SystemTime::now() + Duration::from_secs(50),
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: Vec::new(),
    }
}

struct Application {
    bound: AuthorizedService,
    _source: tempfile::TempDir,
    _binaries: tempfile::TempDir,
}

impl Application {
    fn open(&self) -> StdioSession {
        self.bound.open(|_| Ok(()), || Ok(authority())).unwrap()
    }
}

const WORKER: &str = "zeekagent-browser-worker.exe";

fn program() -> PathBuf {
    std::env::current_exe()
        .unwrap()
        .ancestors()
        .find(|p| {
            p.file_name()
                .is_some_and(|name| name == "debug" || name == "release")
        })
        .expect("Cargo test target")
        .join(WORKER)
}

fn application() -> Application {
    let broker = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../../resources/vendor/mxc/win32-x86_64/wxc-exec.exe")
        .canonicalize()
        .unwrap();
    let binaries = tempfile::tempdir().unwrap();
    let fixture_broker = binaries.path().join("wxc-exec.exe");
    fs::copy(broker, &fixture_broker).unwrap();
    fs::copy(program(), binaries.path().join(WORKER))
        .expect("Build zeekagent-browser-worker before the live check");
    let runtime = [
        "C:/Python314",
        "C:/Python313",
        "C:/Python312",
        "C:/Python311",
    ]
    .into_iter()
    .map(PathBuf::from)
    .find(|p| p.join("Lib/wsgiref/simple_server.py").is_file())
    .expect("Install a supported external project runtime for this check");
    // Load a real project from the machine, renaming only its exported callable.
    let demo = fs::read_to_string(runtime.join("Lib/wsgiref/simple_server.py")).unwrap();
    let source = tempfile::tempdir().unwrap();
    fs::write(
        source.path().join("example.py"),
        demo.replace("demo_app", "application"),
    )
    .unwrap();
    let sandbox = Sandbox::probe(
        &fixture_broker,
        [Toolchain {
            name: "python".into(),
            executable: runtime.join("python.exe"),
            installation: Some(runtime),
        }],
    )
    .unwrap();
    let workspace = sandbox
        .workspace("project", source.path(), &[binaries.path().to_owned()])
        .unwrap();
    let request = workspace
        .files(Default::default())
        .prepare_browser_snapshot(Default::default())
        .unwrap();
    let live = authority();
    let Decision::Allow(grant) = live.decide(request.action()) else {
        panic!("snapshot permission")
    };
    let frozen = request
        .capture(grant, &StopToken::default(), || Ok(live.clone()))
        .unwrap();
    let parent = ProposedAction {
        workspace_id: "project".into(),
        tool: "run_browser".into(),
        targets: Targets::AllInside,
        high_risk: false,
        effect: Effect::WorkspaceCommand { read_only: true },
        fingerprint: [19; 32],
    };
    let service = frozen
        .browser_service(
            &sandbox,
            &parent,
            "example.py",
            "/api",
            Duration::from_secs(15),
        )
        .unwrap();
    let Decision::Allow(grant) = live.decide(service.action()) else {
        panic!("application permission")
    };
    let bound = service.bind(grant).unwrap();
    Application {
        bound,
        _source: source,
        _binaries: binaries,
    }
}

fn exchange(pipe: &mut StdioSession, n: u64, path: &str) -> Option<Value> {
    let request = json!({"sequence":n, "method":"GET", "port":9001, "path":path, "body":"", "content_type":""});
    send(pipe, request)
}

fn send(pipe: &mut StdioSession, request: Value) -> Option<Value> {
    pipe.send(serde_json::to_vec(&request).unwrap()).unwrap();
    let deadline = Instant::now() + Duration::from_secs(8);
    loop {
        match pipe.poll() {
            Ok(Some(bytes)) => return Some(serde_json::from_slice(&bytes).unwrap()),
            Ok(None) if Instant::now() < deadline => thread::sleep(Duration::from_millis(10)),
            Err(_) => return None,
            _ => panic!("application did not settle"),
        }
    }
}

#[test]
#[ignore = "requires Windows PSEC, a built browser worker and an external project runtime"]
fn snapshot_application_preserves_wsgi_paths_and_only_cgi_fields() {
    let context = application();
    let mut pipe = context.open();
    for n in 1..=2 {
        let reply = exchange(&mut pipe, n, "/api/hello%20world?order=1").unwrap();
        assert_eq!(reply["status"], 200);
        assert_eq!(reply["sequence"], n);
        let body =
            String::from_utf8(STANDARD.decode(reply["body"].as_str().unwrap()).unwrap()).unwrap();
        assert!(
            body.contains("PATH_INFO = '/hello world'")
                && body.contains("QUERY_STRING = 'order=1'")
        );
        assert!(body.contains("SCRIPT_NAME = '/api'"));
        assert!(!body.contains("ZEEK_VALIDATION_SCRATCH") && !body.contains("USERPROFILE"));
    }
}

#[test]
#[ignore = "requires Windows PSEC, a built browser worker and an external project runtime"]
fn application_does_not_serve_outside_of_the_bound_mount() {
    let context = application();
    let mut pipe = context.open();
    assert!(exchange(&mut pipe, 1, "/api/hello").is_some());
    assert!(exchange(&mut pipe, 2, "/api-other/private").is_none());
}

#[test]
#[ignore = "requires Windows PSEC, a built browser worker and an external project runtime"]
fn application_uses_request_bytes_and_not_encoded_body_length() {
    let context = application();
    let mut pipe = context.open();
    let value = json!({"sequence":1,"method":"POST","port":9001,"path":"/api/records",
        "body":STANDARD.encode([0,255,35,65]),"content_type":"application/octet-stream"});
    let reply = send(&mut pipe, value).unwrap();
    assert_eq!(reply["status"], 200);
    let body =
        String::from_utf8(STANDARD.decode(reply["body"].as_str().unwrap()).unwrap()).unwrap();
    assert!(body.contains("CONTENT_LENGTH = '4'"));
    assert!(body.contains("CONTENT_TYPE = 'application/octet-stream'"));
    assert!(body.contains("REQUEST_METHOD = 'POST'"));
}

#[test]
#[ignore = "requires Windows PSEC, a built browser worker and an external project runtime"]
fn application_request_cannot_be_replayed() {
    let context = application();
    let mut pipe = context.open();
    assert!(exchange(&mut pipe, 1, "/api/start").is_some());
    assert!(exchange(&mut pipe, 1, "/api/again").is_none());
}

#[test]
#[ignore = "requires Windows PSEC, a built browser worker and an external project runtime"]
fn a_revoked_launch_consumes_the_bound_application_grant() {
    let context = application();
    let mut changed = authority();
    changed.binding.permission_revision += 1;
    let result = context.bound.open(|_| Ok(()), || Ok(changed));
    assert!(matches!(result, Err(Error::Denied(_))));
    let retry = context
        .bound
        .open(|_| panic!("registration repeated"), || Ok(authority()));
    assert!(matches!(retry, Err(Error::Cancelled)));
}

#[test]
#[ignore = "requires a built Windows browser worker"]
fn the_private_role_rejects_stdio_without_a_process_container() {
    let temp = tempfile::tempdir().unwrap();
    let result = Command::new(program())
        .current_dir(temp.path())
        .env_clear()
        .env("ZEEK_VALIDATION_SCRATCH", temp.path())
        .args(["--project-http-worker", "314", "example.py", "/api"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap()
        .wait_with_output()
        .unwrap();
    assert!(!result.status.success());
    assert!(result.stdout.is_empty());
    assert!(
        String::from_utf8(result.stderr)
            .unwrap()
            .contains("BROWSER_FAILURE Project")
    );
}
