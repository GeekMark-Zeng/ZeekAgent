use std::time::Duration;

use reqwest::{Client, RequestBuilder};
use serde_json::{Value, json};
use tokio::sync::oneshot;
use zeekagent_api::{BrowserHost, Server};
use zeekagent_browser::{asset_digest, sdk_version};

const ALLOWED: &str = "http://localhost:5173";

struct Paired {
    service: String,
    client: Client,
    host: BrowserHost,
    end: oneshot::Sender<()>,
    task: tokio::task::JoinHandle<zeekagent_storage::Result<()>>,
    _profile: tempfile::TempDir,
}

impl Paired {
    async fn start() -> Self {
        let profile = tempfile::tempdir().unwrap();
        let host = BrowserHost::new(Some([10; 32]));
        let server = Server::bind_paired(
            "127.0.0.1:0".parse().unwrap(),
            profile.path().to_owned(),
            vec![ALLOWED.into()],
            host.clone(),
        )
        .await
        .unwrap();
        let service = format!("http://{}", server.address());
        let (end, wait) = oneshot::channel();
        let task = tokio::spawn(server.serve(async move {
            let _ = wait.await;
        }));
        let client = Client::builder()
            .no_proxy()
            .timeout(Duration::from_secs(10))
            .build()
            .unwrap();
        Self {
            service,
            client,
            host,
            end,
            task,
            _profile: profile,
        }
    }

    fn request(&self) -> RequestBuilder {
        self.client.post(format!("{}/api/v1/browser-hosts/register",self.service)).json(&json!({
            "protocol":1,"sdk":sdk_version(),"assets":asset_digest(),"electron":"42.0","chromium":"148.1",
            "host":"bd".repeat(32)
        }))
    }

    async fn register(&self) -> String {
        let response = self
            .request()
            .header("x-zeek-browser-key", "0a".repeat(32))
            .send()
            .await
            .unwrap();
        assert_eq!(response.status(), 200);
        assert_eq!(response.headers()["cache-control"], "no-store");
        let active = response.json::<Value>().await.unwrap();
        assert_eq!(active["host_id"], active["epoch"]);
        active["epoch"].as_str().unwrap().to_owned()
    }

    fn stream(&self, epoch: &str) -> RequestBuilder {
        self.client
            .get(format!(
                "{}/api/v1/browser-hosts/{epoch}/events",
                self.service
            ))
            .header("x-zeek-browser-key", "0a".repeat(32))
            .header("x-zeek-browser-epoch", epoch)
    }

    async fn stop(self) {
        self.end.send(()).unwrap();
        tokio::time::timeout(Duration::from_secs(4), self.task)
            .await
            .unwrap()
            .unwrap()
            .unwrap();
        assert!(self.host.authenticate(&"0a".repeat(32)).is_err());
    }
}

#[tokio::test]
async fn private_routes_stay_outside_the_renderer_catalog() {
    let app = Paired::start().await;
    let openapi = app
        .client
        .get(format!("{}/openapi.json", app.service))
        .send()
        .await
        .unwrap()
        .text()
        .await
        .unwrap();
    for fragment in [
        "browser-hosts/",
        "browser-executions/",
        "x-zeek-browser-key",
    ] {
        assert!(!openapi.contains(fragment));
    }
    app.stop().await;
}

#[tokio::test]
async fn even_an_allowed_origin_with_a_valid_pair_cannot_control_browser_jobs() {
    let app = Paired::start().await;
    let registration = app
        .request()
        .header("x-zeek-browser-key", "0a".repeat(32))
        .header("origin", ALLOWED)
        .send()
        .await
        .unwrap();
    assert_eq!(registration.status(), 403);
    let epoch = app.register().await;
    assert_eq!(
        app.stream(&epoch)
            .header("origin", ALLOWED)
            .send()
            .await
            .unwrap()
            .status(),
        403
    );
    assert!(app.host.available().is_err());
    app.stop().await;
}

#[tokio::test]
async fn duplicate_pairing_headers_are_denied_before_parsing_any_frame() {
    let app = Paired::start().await;
    let response = app
        .request()
        .header("x-zeek-browser-key", "0a".repeat(32))
        .header("x-zeek-browser-key", "0a".repeat(32))
        .body("invalid")
        .send()
        .await
        .unwrap();
    assert_eq!(response.status(), 403);
    assert!(!response.text().await.unwrap().contains(&"0a".repeat(32)));
    app.stop().await;
}

#[tokio::test]
async fn a_stale_event_stream_cannot_outlive_a_successful_renewal() {
    let app = Paired::start().await;
    let old = app.register().await;
    let mut stream = app.stream(&old).send().await.unwrap();
    assert_eq!(stream.headers()["content-type"], "text/event-stream");
    assert!(app.host.available().is_ok());
    let renew = app
        .client
        .post(format!("{}/api/v1/browser-hosts/reconnect", app.service))
        .header("x-zeek-browser-key", "0a".repeat(32))
        .header("x-zeek-browser-epoch", &old)
        .json(&json!({}))
        .send()
        .await
        .unwrap()
        .json::<Value>()
        .await
        .unwrap();
    assert!(stream.chunk().await.unwrap().is_none());
    let active = renew["epoch"].as_str().unwrap();
    assert_ne!(active, old);
    assert_eq!(app.stream(&old).send().await.unwrap().status(), 403);
    let mut current = app.stream(active).send().await.unwrap();
    assert_eq!(current.status(), 200);
    app.stop().await;
    assert!(current.chunk().await.unwrap().is_none());
}
