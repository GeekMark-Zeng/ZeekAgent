#![cfg(windows)]

#[path = "leases/webkit.rs"]
mod webkit;

use std::fs;
use std::io;
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime};

use serde_json::{Value, json};
use tokio::sync::{Notify, watch};
use zeekagent_browser::{
    Artifact, BrowserJournal, Control, Entry, Error, Events, Host, JournalResult, Result, Scenario,
    Verification, asset_digest, sdk_version,
};
use zeekagent_sandbox::{Files, StopToken};
use zeekagent_security::{Authority, Binding, Decision, PermissionLevel};

const CLAIM: &str = "0123456789abcdef0123456789abcdef";
const SECURITY: &str =
    r#"{"renderer_sandbox":true,"node_integration_disabled":true,"isolated_session":true}"#;

fn base_authority() -> Authority {
    Authority {
        binding: Binding {
            workspace_id: "workspace".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: "operation".into(),
            database_generation: 1,
            run_generation: 2,
            permission_revision: 3,
            lease_token: "private-lease".into(),
        },
        expires_at: SystemTime::now() + Duration::from_secs(60),
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: Vec::new(),
    }
}

#[derive(Default)]
struct Journal {
    records: Mutex<Vec<Entry>>,
    change: Mutex<bool>,
    pause_intent: Mutex<bool>,
    waiting: Notify,
    resume: Notify,
}

impl BrowserJournal for Journal {
    fn authority(&self) -> JournalResult<'_, Authority> {
        Box::pin(async {
            let mut live = base_authority();
            if *self.change.lock().unwrap() {
                live.binding.permission_revision += 1;
            }
            Ok(live)
        })
    }

    fn persist(&self, entry: Entry) -> JournalResult<'_, ()> {
        Box::pin(async move {
            if let Entry::Checkpoint { checkpoint, .. } = &entry
                && checkpoint["kind"] == "intent"
                && *self.pause_intent.lock().unwrap()
            {
                self.waiting.notify_one();
                self.resume.notified().await;
            }
            self.records.lock().unwrap().push(entry);
            Ok(())
        })
    }

    fn publish(&self, artifact: Artifact) -> JournalResult<'_, String> {
        Box::pin(async move {
            if artifact.data != b"hello" {
                return Err(io::Error::other("wrong content"));
            }
            Ok("artifact-1".into())
        })
    }
}

struct Job {
    host: Host,
    control: Control,
    events: Events,
    epoch: String,
    execution: String,
    progress: Arc<Journal>,
    task: tokio::task::JoinHandle<Result<Verification>>,
    stop: watch::Sender<bool>,
}

fn capability() -> Value {
    json!({
        "protocol":1,"electron":"42.1","chromium":"148","sdk":sdk_version(),
        "assets":asset_digest(),"host":"ad".repeat(32)
    })
}

fn frame(sequence: u16, kind: &str, payload: Value) -> Value {
    json!({"sequence":sequence,"kind":kind,"payload":payload})
}

fn intent(sequence: u16, index: usize, tool: &str) -> Value {
    frame(sequence, "intent", json!({"index":index,"tool":tool}))
}

fn step(sequence: u16, index: usize, tool: &str) -> Value {
    frame(
        sequence,
        "step",
        json!({"index":index,"step":{
            "tool":tool,"status":"success","files":[],
            "requirement":if index==0 {"Open fixed page"}else{""},
        }}),
    )
}

fn ready() -> Value {
    let profile: Value = serde_json::from_str(SECURITY).unwrap();
    frame(1, "ready", json!({"security":profile}))
}

async fn dispatch(calls: Value) -> Job {
    let host = Host::new(Some([10; 32]));
    let control = host.authenticate(&"0a".repeat(32)).unwrap();
    let epoch = control.register(capability()).unwrap();
    let mut events = control.events(&epoch).unwrap();
    let page = tempfile::tempdir().unwrap();
    fs::write(page.path().join("entry.html"), b"original").unwrap();
    let tree = Files::open("workspace", page.path(), &[], Default::default()).unwrap();
    let snapshot = tree.prepare_browser_snapshot(Default::default()).unwrap();
    let live = base_authority();
    let Decision::Allow(grant) = live.decide(snapshot.action()) else {
        panic!("snapshot authorization")
    };
    let frozen = snapshot
        .capture(grant, &StopToken::default(), || Ok(live.clone()))
        .unwrap();
    fs::write(page.path().join("entry.html"), b"overwritten").unwrap();
    let scenario = Scenario::parse(json!({
        "entry_path":"entry.html","input_paths":["entry.html"],"calls":calls,"timeout_seconds":5,
    }))
    .unwrap();
    let pending = host.prepare(frozen, scenario, 4 * 1024 * 1024).unwrap();
    let Decision::Allow(grant) = live.decide(pending.action()) else {
        panic!("browser authorization")
    };
    let progress = Arc::new(Journal::default());
    let (stop, lifetime) = watch::channel(false);
    let task = tokio::spawn(pending.run(grant, progress.clone(), lifetime));
    let event = tokio::time::timeout(Duration::from_secs(2), events.recv())
        .await
        .unwrap()
        .unwrap();
    assert!(matches!(
        progress.records.lock().unwrap().first(),
        Some(Entry::Started { .. })
    ));
    let execution = event["execution_id"].as_str().unwrap().to_owned();
    Job {
        host,
        control,
        epoch,
        events,
        execution,
        progress,
        task,
        stop,
    }
}

impl Job {
    async fn claim(&self) -> Value {
        self.control
            .claim(&self.epoch, &self.execution, CLAIM)
            .await
            .unwrap()
    }

    async fn send(&self, item: Value) -> Result<Value> {
        self.control
            .report(&self.epoch, &self.execution, item)
            .await
    }

    async fn load(&self) {
        self.claim().await;
        self.send(ready()).await.unwrap();
        self.send(intent(2, 0, "browser_navigate")).await.unwrap();
        self.control
            .resource(&self.epoch, &self.execution, "entry.html")
            .await
            .unwrap();
        self.send(step(3, 0, "browser_navigate")).await.unwrap();
    }
}

#[tokio::test]
async fn claims_are_single_use_and_never_contain_the_lease_secret() {
    let job = dispatch(json!([])).await;
    let request = job.claim().await;
    assert_eq!(
        request["owner"],
        json!({
            "session_id":"session","operation_id":"operation","run_id":"run","generation":2,
        })
    );
    assert!(!request.to_string().contains("private-lease"));
    assert_eq!(
        job.control.claim(&job.epoch, &job.execution, CLAIM).await,
        Err(Error::Conflict)
    );
    assert_eq!(job.control.register(capability()), Err(Error::Conflict));
}

#[tokio::test]
async fn a_lost_claim_can_only_be_settled_by_its_original_attempt_before_readiness() {
    let job = dispatch(json!([])).await;
    job.claim().await;
    assert_eq!(
        job.control
            .claim_failure(&job.epoch, &job.execution, &"bc".repeat(16))
            .await,
        Err(Error::Denied)
    );
    job.control
        .claim_failure(&job.epoch, &job.execution, CLAIM)
        .await
        .unwrap();
    let outcome = job.task.await.unwrap().unwrap();
    assert!(!outcome.passed);
    assert_eq!(outcome.report["failure_phase"], "preparation");
    assert_eq!(outcome.report["completed_calls"], 0);
}

#[tokio::test]
async fn navigation_gets_input_bytes_only_after_durable_intent() {
    let job = dispatch(json!([])).await;
    job.claim().await;
    job.send(ready()).await.unwrap();
    assert_eq!(
        job.control
            .resource(&job.epoch, &job.execution, "entry.html")
            .await,
        Err(Error::Denied)
    );
    job.send(intent(2, 0, "browser_navigate")).await.unwrap();
    assert_eq!(
        job.control
            .resource(&job.epoch, &job.execution, "entry.html")
            .await
            .unwrap(),
        b"original"
    );
    for path in ["../entry.html", "entry.html:alternate", "other.html"] {
        assert_eq!(
            job.control.resource(&job.epoch, &job.execution, path).await,
            Err(Error::Denied)
        );
    }
}

#[tokio::test]
async fn a_lost_http_waiter_does_not_repeat_an_in_flight_action() {
    let job = Arc::new(dispatch(json!([])).await);
    job.claim().await;
    job.send(ready()).await.unwrap();
    *job.progress.pause_intent.lock().unwrap() = true;
    let first = job.clone();
    let task = tokio::spawn(async move { first.send(intent(2, 0, "browser_navigate")).await });
    job.progress.waiting.notified().await;
    assert!(!task.is_finished());
    task.abort();
    assert_eq!(
        job.send(intent(2, 0, "browser_click")).await,
        Err(Error::Conflict)
    );
    job.progress.resume.notify_one();
    assert_eq!(
        job.send(intent(2, 0, "browser_navigate")).await.unwrap()["continue"],
        true
    );
    assert_eq!(
        job.progress
            .records
            .lock()
            .unwrap()
            .iter()
            .filter(|entry| matches!(
                entry, Entry::Checkpoint{checkpoint,..} if checkpoint["kind"]=="intent"
            ))
            .count(),
        1
    );
}

#[tokio::test]
async fn lease_revocation_during_durable_intent_never_grants_an_action() {
    let job = Arc::new(dispatch(json!([])).await);
    job.claim().await;
    job.send(ready()).await.unwrap();
    *job.progress.pause_intent.lock().unwrap() = true;
    let first = job.clone();
    let task = tokio::spawn(async move { first.send(intent(2, 0, "browser_navigate")).await });
    job.progress.waiting.notified().await;
    *job.progress.change.lock().unwrap() = true;
    job.progress.resume.notify_one();
    assert_eq!(task.await.unwrap(), Err(Error::Denied));
    assert!(matches!(
        job.progress.records.lock().unwrap().last(),
        Some(Entry::Unknown { .. })
    ));
}

#[tokio::test]
async fn an_incomplete_security_profile_revokes_the_execution() {
    let job = dispatch(json!([])).await;
    job.claim().await;
    let mut record = ready();
    record["payload"]["security"]["isolated_session"] = json!(false);
    assert!(job.send(record).await.is_err());
    assert!(matches!(job.task.await.unwrap(), Err(Error::Unknown)));
}

#[tokio::test]
async fn disconnect_retires_the_in_flight_page_before_reconnect() {
    let job = dispatch(json!([])).await;
    job.load().await;
    drop(job.events);
    let renewal = job.control.reconnect(&job.epoch).unwrap();
    let _reader = job.control.events(&renewal).unwrap();
    assert!(job.host.available().is_ok());
    assert!(matches!(job.task.await.unwrap(), Err(Error::Unknown)));
    assert_eq!(
        job.control
            .resource(&renewal, &job.execution, "entry.html")
            .await,
        Err(Error::Denied)
    );
}

#[tokio::test]
async fn cancellation_notifies_the_owner_and_prevents_a_late_success() {
    let mut job = dispatch(json!([])).await;
    job.load().await;
    job.stop.send_replace(true);
    assert_eq!(job.events.recv().await.unwrap()["kind"], "close");
    assert!(matches!(job.task.await.unwrap(), Err(Error::Unknown)));
    let done = frame(4, "done", json!({}));
    assert_eq!(
        job.control.report(&job.epoch, &job.execution, done).await,
        Err(Error::Denied)
    );
}

#[tokio::test]
async fn manual_takeover_cannot_convert_observations_to_a_passing_run() {
    let job = dispatch(json!([])).await;
    job.load().await;
    job.send(frame(4, "takeover", json!({"index":0})))
        .await
        .unwrap();
    job.send(frame(5, "intervened", json!({}))).await.unwrap();
    let settled = job.task.await.unwrap().unwrap();
    assert!(!settled.passed);
    assert_eq!(settled.report["security"]["manual_intervention"], true);
}

#[tokio::test]
async fn done_cannot_skip_a_declared_assertion() {
    let job =
        dispatch(json!([{"tool":"browser_verify_text_visible","arguments":{"text":"Ready"}}]))
            .await;
    job.load().await;
    assert!(job.send(frame(4, "done", json!({}))).await.is_err());
    assert!(matches!(job.task.await.unwrap(), Err(Error::Unknown)));
}

#[tokio::test]
async fn only_the_exact_terminal_receipt_is_replayable_after_completion() {
    let job = dispatch(json!([])).await;
    job.load().await;
    let done = frame(4, "done", json!({}));
    let ack = job.send(done.clone()).await.unwrap();
    assert!(job.task.await.unwrap().unwrap().passed);
    assert_eq!(
        job.control
            .report(&job.epoch, &job.execution, done)
            .await
            .unwrap(),
        ack
    );
    assert_eq!(
        job.control
            .report(
                &job.epoch,
                &job.execution,
                frame(4, "done", json!({"changed":true}))
            )
            .await,
        Err(Error::Conflict)
    );
}

#[tokio::test]
async fn a_successful_click_cannot_substitute_for_an_observed_trusted_tap() {
    let job = dispatch(json!([
        {"tool":"browser_resize","arguments":{"width":390,"height":844}},
        {"tool":"browser_tap","arguments":{"target":"#go"}}
    ]))
    .await;
    job.load().await;
    job.send(intent(4, 1, "browser_resize")).await.unwrap();
    job.send(step(5, 1, "browser_resize")).await.unwrap();
    job.send(intent(6, 2, "browser_tap")).await.unwrap();
    let mut result = step(7, 2, "browser_tap");
    result["payload"]["step"]["touch"] = json!({
        "target":"#go","browser_step":1,"is_trusted":true,"pointer_type":"touch","contacts":1,
        "events":["pointerdown","touchstart","pointerup","touchend"],"viewport_width":1280,"viewport_height":720,
    });
    assert!(job.send(result).await.unwrap()["assertion_error"].is_string());
    job.send(frame(8, "done", json!({}))).await.unwrap();
    let settled = job.task.await.unwrap().unwrap();
    assert!(!settled.passed);
    assert_eq!(settled.report["steps"][2]["status"], "error");
}

#[tokio::test]
async fn a_claimed_success_cannot_substitute_for_a_real_entry_read() {
    let job = dispatch(json!([])).await;
    job.claim().await;
    job.send(ready()).await.unwrap();
    job.send(intent(2, 0, "browser_navigate")).await.unwrap();
    assert!(job.send(step(3, 0, "browser_navigate")).await.is_err());
    assert!(matches!(job.task.await.unwrap(), Err(Error::Unknown)));
}

fn artifact(sequence: u16, content: &str, offset: usize, last: bool) -> Value {
    frame(
        sequence,
        "artifact",
        json!({
            "name":"snapshot-0.yml","kind":"snapshot","media_type":"text/plain",
            "data":content,"offset":offset,"final":last,
            "digest":"2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
        }),
    )
}

#[tokio::test]
async fn imported_snapshot_has_the_journal_identity_and_the_verified_chunk_bytes() {
    let job = dispatch(json!([])).await;
    job.claim().await;
    job.send(ready()).await.unwrap();
    job.send(intent(2, 0, "browser_navigate")).await.unwrap();
    job.control
        .resource(&job.epoch, &job.execution, "entry.html")
        .await
        .unwrap();
    job.send(artifact(3, "aGU=", 0, false)).await.unwrap();
    let receipt = job.send(artifact(4, "bGxv", 2, true)).await.unwrap();
    assert_eq!(receipt["artifact"]["artifact_id"], "artifact-1");
    let mut action = step(5, 0, "browser_navigate");
    action["payload"]["step"]["files"] = json!([{
        "filename":"snapshot-0.yml","kind":"snapshot","media_type":"text/plain",
    }]);
    job.send(action).await.unwrap();
    job.send(frame(6, "done", json!({}))).await.unwrap();
    let verification = job.task.await.unwrap().unwrap();
    assert_eq!(
        verification.report["steps"][0]["snapshots"][0],
        json!({
            "text":"hello","complete":true,"artifact_id":"artifact-1"
        })
    );
}

#[tokio::test]
async fn artifact_bytes_cannot_be_substituted_under_another_digest() {
    let job = dispatch(json!([])).await;
    job.claim().await;
    job.send(ready()).await.unwrap();
    job.send(intent(2, 0, "browser_navigate")).await.unwrap();
    assert!(job.send(artifact(3, "ZmFrZQ==", 0, true)).await.is_err());
    assert!(matches!(job.task.await.unwrap(), Err(Error::Unknown)));
}
