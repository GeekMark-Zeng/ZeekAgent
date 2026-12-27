//! A genuine offline backup, opened without a writer or a live worker.
use reqwest::{Client, RequestBuilder};
use serde_json::{Value, json};
use std::{fs, path::PathBuf, time::Duration};
use tempfile::TempDir;
use tokio::{sync::oneshot, task::JoinHandle};
use zeekagent_api::InspectionServer;
use zeekagent_credentials::Master;
use zeekagent_storage::{
    Call, RequestKey, Result, Store, conversations,
    history::{self, BackupKey},
};

struct Fixture {
    _temp: TempDir,
    target: PathBuf,
    digest: String,
    workspace: Value,
}

impl Fixture {
    async fn new() -> Self {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("source");
        let project = tmp.path().join("project");
        fs::create_dir(&project).unwrap();
        let store = Store::open(root.clone()).await.unwrap();
        let mut req = Call::new("createWorkspace");
        req.body = json!({"root_path":project});
        let key = RequestKey::new("POST", "/api/v1/workspaces", "sample", &req).unwrap();
        let workspace = store
            .mutate(req, key, conversations::prepare, conversations::handle)
            .await
            .unwrap()
            .body;
        store.shutdown().await.unwrap();
        let backup = tmp.path().join("backup");
        let target = tmp.path().join("candidate");
        let key = BackupKey::External(
            Master::from_encoded("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=").unwrap(),
        );
        let backup_id = history::backup(&root, &backup, &key).unwrap();
        let metadata = history::restore(
            &backup,
            &target,
            backup_id["backup_sha256"].as_str().unwrap(),
            &key,
        )
        .unwrap();
        assert_eq!(metadata["stage"], "review");
        Self {
            _temp: tmp,
            target,
            digest: metadata["review_sha256"].as_str().unwrap().into(),
            workspace,
        }
    }
    async fn start(&self) -> Live {
        let server = InspectionServer::bind(
            "127.0.0.1:0".parse().unwrap(),
            self.target.clone(),
            &self.digest,
        )
        .await
        .unwrap();
        let root = format!("http://{}", server.address());
        let client = Client::builder()
            .no_proxy()
            .timeout(Duration::from_secs(8))
            .build()
            .unwrap();
        let (cancel, done) = oneshot::channel();
        let worker = tokio::spawn(server.serve(async move {
            let _ = done.await;
        }));
        Live {
            root,
            client,
            cancel,
            worker,
        }
    }
}

struct Live {
    root: String,
    client: Client,
    cancel: oneshot::Sender<()>,
    worker: JoinHandle<Result<()>>,
}

impl Live {
    fn get(&self, path: &str) -> RequestBuilder {
        self.client.get(format!("{}{path}", self.root))
    }
    async fn read(&self, path: &str) -> Value {
        let response = self
            .get(path)
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap();
        assert_eq!(response.headers()["x-zeekagent-mode"], "history-review");
        response.json().await.unwrap()
    }
    async fn stop(self) {
        self.cancel.send(()).unwrap();
        tokio::time::timeout(Duration::from_secs(4), self.worker)
            .await
            .unwrap()
            .unwrap()
            .unwrap();
    }
}

#[tokio::test]
async fn studio_reads_the_reviewed_workspace_without_changing_the_candidate() {
    let data = Fixture::new().await;
    let path = data.target.join("native.sqlite3");
    let before = fs::read(&path).unwrap();
    let live = data.start().await;
    let status = live.read("/api/v1/health").await;
    assert_eq!(status["diagnostics"][0]["code"], "history_review");
    let list = live.read("/api/v1/workspaces").await;
    assert_eq!(list["items"][0]["id"], data.workspace["id"]);
    let ws = live
        .read(&format!(
            "/api/v1/workspaces/{}",
            data.workspace["id"].as_str().unwrap()
        ))
        .await;
    assert_eq!(ws["root_path"], data.workspace["root_path"]);
    assert_eq!(live.read("/api/v1/sessions").await["items"], json!([]));
    assert_eq!(
        live.read("/api/v1/hyperagent").await["dispatch_enabled"],
        false
    );
    assert_eq!(
        live.read("/api/v1/hyperagent/conversations").await["items"],
        json!([])
    );
    live.stop().await;
    assert!(fs::read(path).unwrap() == before);
    assert_eq!(history::status(&data.target).unwrap()["stage"], "review");
}

#[tokio::test]
async fn the_public_review_contract_exposes_no_controls_credential_or_raw_attachment_routes() {
    let data = Fixture::new().await;
    let live = data.start().await;
    let operations = live.read("/api/v1/capabilities").await;
    assert_eq!(operations["workflow_node_types"], json!([]));
    assert_eq!(operations["execution_backends"], json!([]));
    assert_eq!(operations["pty"], false);
    assert_eq!(operations["diagnostics"][0]["code"], "history_review");
    assert_eq!(operations["diagnostics"][0]["details"]["read_only"], true);
    let catalog = live.read("/openapi.json").await;
    let allowed = operations["implemented_operations"].as_array().unwrap();
    assert!(allowed.contains(&json!("listCheckpoints")));
    assert!(allowed.contains(&json!("getRunChangeDiff")));
    assert!(!allowed.contains(&json!("listProviders")));
    assert!(
        catalog["paths"]
            .as_object()
            .unwrap()
            .values()
            .all(|path| path.as_object().unwrap().keys().all(|verb| verb == "get"))
    );
    for req in [
        live.client.post(format!("{}/api/v1/workspaces", live.root)),
        live.client
            .patch(format!("{}/api/v1/hyperagent", live.root)),
        live.client
            .delete(format!("{}/api/v1/sessions/not-an-owner", live.root)),
        live.get("/api/v1/providers"),
        live.get("/api/v1/service/settings"),
        live.get("/api/v1/artifacts/test/content"),
        live.get("/api/v1/workspaces/test/file-events"),
    ] {
        let response = req.send().await.unwrap();
        assert_eq!(response.status().as_u16(), 403, "{}", response.url());
        assert!(response.text().await.unwrap().contains("read-only"));
    }
    live.stop().await;
}

#[tokio::test]
async fn review_rejects_mismatched_identities_before_serving() {
    let data = Fixture::new().await;
    for (addr, digest) in [
        ("127.0.0.1:0", "0".repeat(64)),
        ("0.0.0.0:0", data.digest.clone()),
    ] {
        let result =
            InspectionServer::bind(addr.parse().unwrap(), data.target.clone(), &digest).await;
        assert!(result.is_err());
    }
    let live = data.start().await;
    for (header, value) in [
        ("host", "localhost:8765"),
        ("origin", "http://127.0.0.1:3000"),
        ("origin", "null"),
    ] {
        let res = live
            .get("/api/v1/health")
            .header(header, value)
            .send()
            .await
            .unwrap();
        assert_eq!(res.status().as_u16(), 403);
    }
    live.stop().await;
}

#[tokio::test]
async fn a_frozen_subscription_is_idle_scope_checked_and_closes_with_the_listener() {
    let data = Fixture::new().await;
    let live = data.start().await;
    let invalid = live
        .get("/api/v1/events")
        .header("Last-Event-ID", "obsolete")
        .send()
        .await
        .unwrap();
    assert_eq!(invalid.status().as_u16(), 400);
    let mut frames = live
        .get("/api/v1/events?exclude_deltas=true")
        .send()
        .await
        .unwrap();
    assert_eq!(frames.status(), 200);
    assert!(
        frames.headers()["content-type"]
            .to_str()
            .unwrap()
            .starts_with("text/event-stream")
    );
    let first = frames.chunk().await.unwrap().unwrap();
    assert!(std::str::from_utf8(&first).unwrap().starts_with(':'));
    live.stop().await;
    assert!(frames.chunk().await.unwrap().is_none());
}

#[tokio::test]
async fn interrupted_candidate_journals_are_never_treated_as_a_clean_review() {
    let data = Fixture::new().await;
    let journal = data.target.join("native.sqlite3-journal");
    fs::write(&journal, b"interrupted commit").unwrap();
    let opened = InspectionServer::bind(
        "127.0.0.1:0".parse().unwrap(),
        data.target.clone(),
        &data.digest,
    )
    .await;
    assert!(opened.is_err());
    assert_eq!(fs::read(&journal).unwrap(), b"interrupted commit");
}
