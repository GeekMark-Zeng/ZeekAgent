#![cfg(windows)]
//! Live path: the compiled service and the existing TypeScript BrowserHost.
//! Run explicitly on Windows with the offline Electron and SDK dependencies.
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::Arc;
use std::time::{Duration, SystemTime};

use serde_json::{Value, json};
use tokio::io::AsyncWriteExt;
use tokio::net::TcpListener;
use tokio::process::Command;
use tokio::sync::{oneshot, watch};
use tokio::time::{sleep, timeout};
use zeekagent_api::{BrowserHost, Server};
use zeekagent_browser::{Artifact, BrowserJournal, Entry, JournalResult, Scenario};
use zeekagent_domain::new_id;
use zeekagent_sandbox::{CaptureSettings, Files, StopToken};
use zeekagent_security::{Authority, Binding, Decision, PathTarget, PermissionLevel};

#[path = "browser_electron/desktop_scenarios.rs"]
mod desktop_scenarios;

const BUILD: &str = r#"
const fs = require("node:fs");
require("esbuild").buildSync({
  stdin:{contents:fs.readFileSync(0,"utf8"),resolveDir:process.cwd()},
  outfile:process.argv[1],platform:"node",bundle:true,external:["electron"]
});
"#;

const ELECTRON: &str = r#"
import { app, BaseWindow, WebContentsView } from "electron";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { BrowserHost } from "./apps/desktop/browser/host";
import { installedBrowserWorker } from "./apps/desktop/browser/worker-process";
import { browserWorkerSwitch, startBrowserWorker } from "./apps/desktop/browser/worker";
import { CoreClient } from "./apps/desktop/transport/http";

const sdk = resolve("resources/browser_sdk");
let phase = "initialize";
async function main() {
  if (process.argv.includes(browserWorkerSwitch)) {
    await startBrowserWorker(sdk);
    if (existsSync(join(__dirname,"interrupt")))
      writeFileSync(join(__dirname,"owned.json"),JSON.stringify([process.ppid,process.pid]));
    return;
  }
  const [root, port, worker] = process.argv.slice(2);
  app.setPath("userData",join(root,"profile"));
  app.enableSandbox();
  phase = "pairing";
  const key = readFileSync(0).toString("hex");
  if (key.length !== 64) throw Error("Pairing input failed");
  phase = "application";
  await app.whenReady();
  const window = new BaseWindow({show:false,width:1000,height:800});
  const studio = new WebContentsView({ webPreferences: {sandbox:true,contextIsolation:true,nodeIntegration:false} });
  window.contentView.addChildView(studio);
  studio.setBounds({x:0,y:0,width:1000,height:800});
  await studio.webContents.loadURL("data:text/html,<h1>Owned test window</h1>");
  const owner = Object.assign(window,{studioContents:studio.webContents,studioView:studio});
  const runtime = worker ? installedBrowserWorker(worker) : undefined;
  const diagnostics = { record: (name, details) => console.error("test",name,details?.phase,details?.category) };
  phase = "host";
  const host = new BrowserHost(owner,sdk,join(root,"scratch"),diagnostics,runtime);
  const core = new CoreClient("http://127.0.0.1:" + port);
  phase = "attach";
  await host.attach(core,key);
  let ownershipChecked = false;
  const timer = setInterval(async()=>{
    const active = host.state().executions[0];
    if (active && !ownershipChecked) {
      try {
        host.display("different-session",active.id,{x:0,y:0,width:400,height:400});
        app.exit(11);
      } catch { ownershipChecked = true; }
    }
    if (!existsSync(join(root,"done"))) return;
    clearInterval(timer);
    await host.shutdown();
    core.close();
    const healthy = ownershipChecked && host.state().executions.length === 0 && !studio.webContents.isDestroyed();
    studio.webContents.close();
    window.destroy();
    app.exit(healthy ? 0 : 12);
  },20);
}
main().catch(error=>{ console.error("browser fixture error",phase,error.name,error.code);app.exit(13); });
"#;

struct Journal {
    authority: Authority,
    folder: PathBuf,
}

impl BrowserJournal for Journal {
    fn authority(&self) -> JournalResult<'_, Authority> {
        Box::pin(async { Ok(self.authority.clone()) })
    }
    fn persist(&self, entry: Entry) -> JournalResult<'_, ()> {
        Box::pin(async move {
            let mut file = OpenOptions::new()
                .create(true)
                .append(true)
                .open(self.folder.join("journal.jsonl"))?;
            writeln!(file, "{}", serde_json::to_string(&entry)?)?;
            file.sync_all()
        })
    }
    fn publish(&self, artifact: Artifact) -> JournalResult<'_, String> {
        Box::pin(async move {
            let id = new_id("artifact");
            let mut file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(self.folder.join(&id))?;
            file.write_all(&artifact.data)?;
            file.sync_all()?;
            Ok(id)
        })
    }
}

fn authority() -> Authority {
    Authority {
        binding: Binding {
            workspace_id: "ws".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: new_id("operation"),
            database_generation: 1,
            run_generation: 2,
            permission_revision: 3,
            lease_token: new_id("lease"),
        },
        expires_at: SystemTime::now() + Duration::from_secs(90),
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: Vec::new(),
    }
}

fn pairing() -> [u8; 32] {
    let mut pair = [0; 32];
    for chunk in pair.chunks_mut(16) {
        let id = new_id("key");
        for (i, byte) in chunk.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&id[4 + 2 * i..6 + 2 * i], 16).unwrap();
        }
    }
    pair
}

async fn launch(
    repo: &Path,
    dir: &Path,
    port: u16,
    pair: &[u8; 32],
    worker: bool,
) -> tokio::process::Child {
    let file = dir.join("browser.cjs");
    let mut build = Command::new("node")
        .current_dir(repo)
        .args(["-e", BUILD])
        .arg(&file)
        .stdin(Stdio::piped())
        .kill_on_drop(true)
        .spawn()
        .unwrap();
    build
        .stdin
        .take()
        .unwrap()
        .write_all(ELECTRON.as_bytes())
        .await
        .unwrap();
    assert!(build.wait().await.unwrap().success());
    let executable = repo.join("node_modules/electron/dist/electron.exe");
    let mut command = Command::new(executable);
    command
        .current_dir(repo)
        .arg(file)
        .arg(dir)
        .arg(port.to_string())
        .env_remove("ELECTRON_RUN_AS_NODE")
        .env_remove("NODE_OPTIONS")
        .env_remove("NODE_PATH")
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .kill_on_drop(true);
    if worker {
        let bin = std::env::var_os("ZEEK_TEST_NATIVE_RUNTIME")
            .map(PathBuf::from)
            .unwrap_or_else(|| {
                repo.join(if cfg!(debug_assertions) {
                    "target/debug"
                } else {
                    "target/release"
                })
            });
        assert!(bin.is_absolute(), "A test runtime must be absolute.");
        assert!(
            bin.join("zeekagent-browser-worker.exe").is_file(),
            "Build the native worker first."
        );
        command.arg(bin);
    }
    let mut child = command.spawn().unwrap();
    child.stdin.take().unwrap().write_all(pair).await.unwrap();
    child
}

async fn probe_owners(owners: &[u32; 2], live: bool) {
    // Signal zero checks only the two child PIDs announced by this fixture.
    let code = r#"
    const live=process.argv[1]==='true';
    const running=(id)=>{try{process.kill(+id,0);return true}catch(error){
      if(error.code==='ESRCH')return false;throw error;
    }};
    const owners=process.argv.slice(2);
    const deadline=Date.now()+5000;
    function check(){
      if(owners.every(id=>running(id)===live))process.exit(0);
      if(live || Date.now()>deadline)process.exit(1);
      setTimeout(check,25);
    }
    check();
    "#;
    let status = Command::new("node")
        .args(["-e", code, &live.to_string()])
        .args(owners.iter().map(u32::to_string))
        .status()
        .await
        .unwrap();
    assert!(
        status.success(),
        "Expected the browser supervisor and Chromium to be live={live}"
    );
}

async fn exercise(worker: bool, interrupt: bool) {
    let repo = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .parent()
        .unwrap();
    let temporary = repo.join(".dev/studio-client/tmp/native-browser");
    fs::create_dir_all(&temporary).unwrap();
    let trial = tempfile::tempdir_in(temporary).unwrap();
    let dir = trial.path();
    if interrupt {
        fs::write(dir.join("interrupt"), b"").unwrap();
    }
    for part in ["service", "profile", "snapshot", "artifacts"] {
        fs::create_dir(dir.join(part)).unwrap();
    }
    let pair = pairing();
    let host = BrowserHost::new(Some(pair));
    let server = Server::bind_paired(
        "127.0.0.1:0".parse().unwrap(),
        dir.join("service"),
        vec![],
        host.clone(),
    )
    .await
    .unwrap();
    let port = server.address().port();
    let (end, lifetime) = oneshot::channel();
    let task = tokio::spawn(server.serve(async move {
        let _ = lifetime.await;
    }));
    let mut child = launch(repo, dir, port, &pair, worker).await;
    timeout(Duration::from_secs(15), async {
        while host.available().is_err() {
            if let Some(status) = child.try_wait().unwrap() {
                panic!("Desktop exited prematurely: {status}");
            }
            sleep(Duration::from_millis(30)).await;
        }
    })
    .await
    .expect("BrowserHost did not pair with the service");

    let source = dir.join("snapshot");
    fs::write(
        source.join("entry.html"),
        br#"<!doctype html><meta name="viewport" content="width=device-width">
<button id="go">Start</button>
<script>const b=document.getElementById('go');
function paint(){ if(localStorage.getItem('saved')==='yes') b.textContent='Saved'; }
b.onclick=()=>{localStorage.setItem('saved','yes');paint()};paint()</script>"#,
    )
    .unwrap();
    fs::write(source.join("undisclosed.txt"), b"not an input").unwrap();
    let files = Files::open("ws", &source, &[], Default::default()).unwrap();
    let forbidden = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let blocked = format!(
        "async()=>{{try{{await fetch('http://{}/denied');return false}}catch{{return true}}}}",
        forbidden.local_addr().unwrap()
    );
    let check = |s: &str| json!({"tool":"browser_verify_expression","arguments":{"function":s}});
    let viewport = concat!(
        "()=>innerWidth===390 && innerHeight===844",
        " && typeof process==='undefined' && typeof require==='undefined'"
    );
    let cases = if interrupt {
        vec![(
            "preview",
            json!([check(
                "async()=>new Promise(resolve=>setTimeout(()=>resolve(true),20000))"
            )]),
        )]
    } else {
        vec![
            (
                "preview",
                json!([
                    {"tool":"browser_resize","arguments":{"width":390,"height":844}},
                    {"tool":"browser_tap","arguments":{"target":"#go"}},
                    {"tool":"browser_reload"},
                    {"tool":"browser_verify_text_visible","arguments":{"text":"Saved"},"requirement":"Persistence"},
                    check(viewport),
                    check(&blocked),
                    check("async()=> !(await fetch('undisclosed.txt')).ok"),
                    {"tool":"browser_take_screenshot","arguments":{"type":"png","filename":"narrow.png"}}
                ]),
            ),
            (
                "file",
                json!([check(
                    "()=>location.protocol==='file:' && !localStorage.saved"
                )]),
            ),
            (
                "http",
                json!([check(
                    "()=>location.protocol==='http:' && !localStorage.saved"
                )]),
            ),
        ]
    };
    for (mode, calls) in cases {
        let authority = authority();
        let seed = files
            .prepare_browser_snapshot(CaptureSettings {
                inputs: Some(vec![PathTarget::file("entry.html").unwrap()]),
                ..Default::default()
            })
            .unwrap();
        let Decision::Allow(grant) = authority.decide(seed.action()) else {
            panic!("capture")
        };
        let frozen = seed
            .capture(grant, &StopToken::default(), || Ok(authority.clone()))
            .unwrap();
        let scenario = Scenario::parse(json!({
            "entry_path":"entry.html","input_paths":["entry.html"],"calls":calls,"entry_mode":mode,
            "timeout_seconds":30,
        }))
        .unwrap();
        let plan = host.prepare(frozen, scenario, 4 * 1024 * 1024).unwrap();
        let Decision::Allow(grant) = authority.decide(plan.action()) else {
            panic!("permission")
        };
        let (_stop, signal) = watch::channel(false);
        let journal = Arc::new(Journal {
            authority,
            folder: dir.join("artifacts"),
        });
        let pending = tokio::spawn(plan.run(grant, journal.clone(), signal));
        if interrupt {
            timeout(Duration::from_secs(10), async {
                while !fs::read_to_string(journal.folder.join("journal.jsonl"))
                    .unwrap_or_default()
                    .lines()
                    .filter_map(|line| serde_json::from_str::<Value>(line).ok())
                    .any(|entry| {
                        entry["state"] == "checkpoint"
                            && entry["checkpoint"]["kind"] == "intent"
                            && entry["checkpoint"]["tool"] == "browser_verify_expression"
                    })
                {
                    if pending.is_finished() {
                        panic!("Expected an in-flight verification");
                    }
                    sleep(Duration::from_millis(25)).await;
                }
            })
            .await
            .expect("Missing durable assertion intent");
            let owners: [u32; 2] =
                serde_json::from_slice(&fs::read(dir.join("owned.json")).unwrap()).unwrap();
            probe_owners(&owners, true).await;
            child.kill().await.unwrap();
            let outcome = timeout(Duration::from_secs(5), pending)
                .await
                .unwrap()
                .unwrap();
            assert!(matches!(outcome, Err(zeekagent_browser::Error::Unknown)));
            probe_owners(&owners, false).await;
            let records = fs::read_to_string(journal.folder.join("journal.jsonl")).unwrap();
            let last: Value = serde_json::from_str(records.lines().last().unwrap()).unwrap();
            assert_eq!(last["state"], "unknown");
            end.send(()).unwrap();
            timeout(Duration::from_secs(4), task)
                .await
                .unwrap()
                .unwrap()
                .unwrap();
            return;
        }
        let result = pending.await.unwrap().unwrap();
        assert!(result.passed, "{mode}: {}", result.report["error"]);
        assert_eq!(result.report["security"]["renderer_sandbox"], true);
        assert_eq!(result.report["security"]["manual_intervention"], false);
        assert_eq!(
            result.report["completed_calls"],
            calls.as_array().unwrap().len() + 1
        );
        let contents = fs::read_to_string(journal.folder.join("journal.jsonl")).unwrap();
        let last: Value = serde_json::from_str(contents.lines().last().unwrap()).unwrap();
        assert_eq!(last["state"], "finished");
        assert_eq!(last["report"], result.report);
        if mode == "preview" {
            assert_eq!(result.report["assertions"], 4);
            assert_eq!(result.report["steps"][2]["touch"]["is_trusted"], true);
            assert_eq!(result.report["steps"][2]["touch"]["viewport_width"], 390);
            let image = result.report["steps"][8]["artifacts"]
                .as_array()
                .unwrap()
                .iter()
                .find(|a| a["media_type"] == "image/png")
                .unwrap();
            let png =
                fs::read(journal.folder.join(image["artifact_id"].as_str().unwrap())).unwrap();
            assert_eq!(&png[..8], b"\x89PNG\r\n\x1a\n");
            assert_eq!(&png[16..20], &390u32.to_be_bytes());
            assert_eq!(&png[20..24], &844u32.to_be_bytes());
        }
    }
    assert!(
        timeout(Duration::from_millis(100), forbidden.accept())
            .await
            .is_err()
    );
    fs::write(dir.join("done"), b"").unwrap();
    let child_exit = timeout(Duration::from_secs(10), child.wait())
        .await
        .unwrap()
        .unwrap();
    assert!(child_exit.success(), "Desktop cleanup failed: {child_exit}");
    end.send(()).unwrap();
    timeout(Duration::from_secs(4), task)
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    assert!(host.available().is_err());
    assert!(fs::read_dir(dir.join("scratch")).unwrap().next().is_none());
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "Requires a Windows desktop and installed Electron"]
async fn desktop_paired_browser() {
    exercise(false, false).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "Build the native worker first. Requires a Windows desktop and installed Electron"]
async fn owned_browser_worker() {
    exercise(true, false).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "Build the native worker first. Requires a Windows desktop and installed Electron"]
async fn lost_studio_owner_reaps_the_browser_tree_and_records_unknown() {
    exercise(true, true).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "Use node tests/compatibility/browser/replay.mjs with verified project copies."]
async fn sealed_browser_replay() {
    run_archive(false).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "Use node tests/compatibility/browser/replay.mjs --reference for the fault controls."]
async fn reference_fault_controls() {
    run_archive(true).await;
}

async fn run_archive(controls: bool) {
    let repo = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .parent()
        .unwrap();
    let base = repo.join(".dev/studio-client/tmp/verification-replay");
    let dir = PathBuf::from(
        std::env::var_os("ZEEK_ARCHIVE_REPLAY").expect("Missing archived input fixture"),
    );
    assert!(
        dir.is_absolute()
            && dir.canonicalize().unwrap().parent() == Some(base.canonicalize().unwrap().as_path())
    );
    let scenarios: Vec<Value> =
        serde_json::from_slice(&fs::read(dir.join("scenarios.json")).unwrap()).unwrap();
    assert!((1..=16).contains(&scenarios.len()));
    if controls {
        assert_eq!(scenarios.len(), 3);
        assert!(scenarios.windows(2).all(|pair| pair[0] == pair[1]));
    }
    for part in ["service", "profile"] {
        fs::create_dir(dir.join(part)).unwrap();
    }
    let key = pairing();
    let host = BrowserHost::new(Some(key));
    let server = Server::bind_paired(
        "127.0.0.1:0".parse().unwrap(),
        dir.join("service"),
        vec![],
        host.clone(),
    )
    .await
    .unwrap();
    let port = server.address().port();
    let (end, lifetime) = oneshot::channel();
    let task = tokio::spawn(server.serve(async move {
        let _ = lifetime.await;
    }));
    let mut child = launch(repo, &dir, port, &key, true).await;
    let run = async {
        timeout(Duration::from_secs(15), async {
            while host.available().is_err() {
                if let Some(code) = child.try_wait().unwrap() {
                    return Err(format!("Studio exited: {code}"));
                }
                sleep(Duration::from_millis(25)).await;
            }
            Ok(())
        })
        .await
        .map_err(|_| "Browser pairing timed out")??;
        for (index, raw) in scenarios.iter().enumerate() {
            let directory = dir.join(format!("sample-{index}"));
            let source = directory.join("input");
            let folder = directory.join("artifacts");
            assert!(
                directory.canonicalize().unwrap().parent()
                    == Some(dir.canonicalize().unwrap().as_path())
            );
            fs::create_dir(&folder).unwrap();
            let mut auth = authority();
            auth.binding.session_id = new_id("session");
            auth.binding.run_id = new_id("run");
            auth.binding.workspace_id = new_id("workspace");
            let files =
                Files::open(&auth.binding.workspace_id, &source, &[], Default::default()).unwrap();
            let scenario = Scenario::parse(raw.clone())
                .map_err(|_| format!("Case {index} did not meet the SDK contract"))?;
            let paths = scenario
                .input_paths()
                .iter()
                .map(|key| PathTarget::file(key).unwrap())
                .collect();
            let source = files
                .prepare_browser_snapshot(CaptureSettings {
                    inputs: Some(paths),
                    ..Default::default()
                })
                .unwrap();
            let Decision::Allow(grant) = auth.decide(source.action()) else {
                panic!("No read permission")
            };
            let frozen = source
                .capture(grant, &StopToken::default(), || Ok(auth.clone()))
                .unwrap();
            let prepared = host.prepare(frozen, scenario, 4 * 1024 * 1024).unwrap();
            let Decision::Allow(grant) = auth.decide(prepared.action()) else {
                panic!("No browser permission")
            };
            let journal = Arc::new(Journal {
                folder,
                authority: auth,
            });
            let (_stop, signal) = watch::channel(false);
            let outcome = prepared
                .run(grant, journal, signal)
                .await
                .map_err(|error| format!("Case {index}: {error}"))?;
            if controls {
                check_reference(&outcome.report, outcome.passed, index);
                continue;
            }
            if !outcome.passed {
                let count = outcome.report["completed_calls"]
                    .as_u64()
                    .unwrap_or_default();
                return Err(format!("Case {index}: failed at call {count}"));
            }
        }
        Ok::<(), String>(())
    }
    .await;
    fs::write(dir.join("done"), b"").unwrap();
    let exit = timeout(Duration::from_secs(10), child.wait())
        .await
        .unwrap()
        .unwrap();
    end.send(()).unwrap();
    timeout(Duration::from_secs(4), task)
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    run.unwrap();
    assert!(exit.success(), "Studio fixture did not retire its worker");
    assert!(fs::read_dir(dir.join("scratch")).unwrap().next().is_none());
}

fn check_reference(report: &Value, passed: bool, index: usize) {
    assert_eq!(report["security"]["renderer_sandbox"], true);
    assert_eq!(report["security"]["node_integration_disabled"], true);
    assert_eq!(report["security"]["isolated_session"], true);
    assert_eq!(report["security"]["manual_intervention"], false);
    // The initial navigation precedes the program's zero-based calls.
    let steps = report["steps"].as_array().unwrap();
    if index == 0 {
        assert!(passed, "The reference page failed");
        assert_eq!(report["assertions"], 9);
        assert!(steps.iter().all(|step| step["status"] == "success"));
    } else {
        let failed = if index == 1 { 6 } else { 15 };
        assert!(!passed, "The worker missed the injected fault");
        assert_eq!(steps.len(), failed + 2);
        assert!(
            steps[..=failed]
                .iter()
                .all(|step| step["status"] == "success")
        );
        assert_eq!(steps[failed + 1]["tool"], "browser_verify_text_visible");
        assert_eq!(steps[failed + 1]["status"], "error");
    }
}
