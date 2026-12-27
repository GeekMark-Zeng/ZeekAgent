use std::{path::Path, time::Duration};

use reqwest::{Client, RequestBuilder, Response};
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::sync::oneshot;
use tokio::task::JoinHandle;
use zeekagent_api::Server;
use zeekagent_storage::{Result, Store};

const ORIGIN: &str = "http://localhost:3040";

struct Live {
    client: Client,
    origin: String,
    end: oneshot::Sender<()>,
    join: JoinHandle<Result<()>>,
}

impl Live {
    async fn start(root: &Path) -> Self {
        Self::bind(root, false).await
    }
    async fn bind(root: &Path, executor: bool) -> Self {
        let server = Server::bind(
            "127.0.0.1:0".parse().unwrap(),
            root.join("db"),
            vec![ORIGIN.into()],
        )
        .await
        .unwrap();
        let origin = format!("http://{}/api/v1", server.address());
        let (end, rx) = oneshot::channel();
        let shutdown = async {
            let _ = rx.await;
        };
        let join = if executor {
            let mut stop = server.resources().shutdown;
            tokio::spawn(server.serve_with(shutdown, async move {
                let _ = stop.wait_for(|v| *v).await;
                Ok(())
            }))
        } else {
            tokio::spawn(server.serve(shutdown))
        };
        let client = Client::builder()
            .timeout(Duration::from_secs(8))
            .no_proxy()
            .build()
            .unwrap();
        Self {
            client,
            origin,
            end,
            join,
        }
    }
    fn get(&self, path: &str) -> RequestBuilder {
        self.client.get(format!("{}{path}", self.origin))
    }
    fn post(&self, path: &str, key: &str) -> RequestBuilder {
        self.client
            .post(format!("{}{path}", self.origin))
            .header("idempotency-key", key)
    }
    fn settings(&self, version: &str, key: &str) -> RequestBuilder {
        self.client
            .patch(format!("{}/service/settings", self.origin))
            .header("idempotency-key", key)
            .header("if-match", version)
    }
    async fn stop(self) {
        self.end.send(()).unwrap();
        tokio::time::timeout(Duration::from_secs(4), self.join)
            .await
            .unwrap()
            .unwrap()
            .unwrap();
    }
}

async fn status(req: RequestBuilder, code: u16) -> Response {
    let response = req.send().await.unwrap();
    if response.status().as_u16() != code {
        let found = response.status();
        panic!(
            "Expected {code}, got {found} with {:?}",
            response.text().await
        );
    }
    assert!(response.headers().contains_key("x-request-id"));
    assert_eq!(response.headers()["x-content-type-options"], "nosniff");
    response
}

async fn read(req: RequestBuilder, code: u16) -> Value {
    status(req, code).await.json().await.unwrap()
}

async fn fixture() -> (TempDir, Live) {
    let temp = tempfile::tempdir().unwrap();
    let api = Live::start(temp.path()).await;
    (temp, api)
}

#[tokio::test]
async fn local_host_and_port_are_checked_even_with_forwarded_headers() {
    let (_root, api) = fixture().await;
    for host in [
        "other.invalid",
        "127.0.0.1:0",
        "localhost:65536",
        "other@localhost",
        "127.1",
    ] {
        let body = read(
            api.get("/health")
                .header("host", host)
                .header("x-forwarded-host", "localhost"),
            403,
        )
        .await;
        assert_eq!(body["error"]["code"], "host_rejected");
    }
    api.stop().await;
}

#[tokio::test]
async fn only_explicit_origins_receive_preflight_and_response_access() {
    let (_root, api) = fixture().await;
    let denied = status(
        api.get("/health").header("origin", "http://localhost:3001"),
        403,
    )
    .await;
    assert!(!denied.headers().contains_key("access-control-allow-origin"));
    let result = status(
        api.client
            .request(
                reqwest::Method::OPTIONS,
                format!("{}/workspaces", api.origin),
            )
            .header("origin", ORIGIN)
            .header("access-control-request-method", "POST")
            .header(
                "access-control-request-headers",
                "idempotency-key, content-type",
            ),
        204,
    )
    .await;
    assert_eq!(result.headers()["access-control-allow-origin"], ORIGIN);
    api.stop().await;
}

#[tokio::test]
async fn malformed_json_never_switches_the_effective_permission() {
    let (_root, api) = fixture().await;
    let invalid = r#"{"memory":{"enabled":true,"en\u0061bled":false}}"#;
    let body = read(
        api.settings("\"1\"", "duplicate")
            .header("content-type", "application/json")
            .body(invalid),
        400,
    )
    .await;
    assert_eq!(body["error"]["code"], "invalid_request");
    assert_eq!(read(api.get("/service/settings"), 200).await["version"], 1);
    api.stop().await;
}

#[tokio::test]
async fn patching_settings_rejects_unknown_fields_without_mutation() {
    let (_root, api) = fixture().await;
    let original = read(api.get("/service/settings"), 200).await;
    read(
        api.settings("\"1\"", "setting")
            .json(&json!({"pipeline":{"unsupported":5}})),
        422,
    )
    .await;
    assert_eq!(original, read(api.get("/service/settings"), 200).await);
    api.stop().await;
}

#[tokio::test]
async fn settings_replay_keeps_the_original_etag_across_restart() {
    let (root, api) = fixture().await;
    let patch = json!({"limits":{"tool_timeout_seconds":31}});
    let original = status(api.settings("\"1\"", "first").json(&patch), 200).await;
    assert_eq!(original.headers()["etag"], "\"2\"");
    let body: Value = original.json().await.unwrap();
    read(
        api.settings("\"2\"", "second")
            .json(&json!({"default_model_ref":"provider/model"})),
        200,
    )
    .await;
    api.stop().await;
    let api = Live::start(root.path()).await;
    let replay = status(api.settings("\"1\"", "first").json(&patch), 200).await;
    assert_eq!(replay.headers()["etag"], "\"2\"");
    assert_eq!(replay.json::<Value>().await.unwrap(), body);
    let stale = read(api.settings("\"1\"", "third").json(&patch), 412).await;
    assert_eq!(stale["error"]["details"]["current_version"], 3);
    api.stop().await;
}

#[tokio::test]
async fn browser_allowlist_cannot_be_widened_to_remote_origins() {
    let (_root, api) = fixture().await;
    for target in [
        "https://example.com",
        "http://127.0.0.1/",
        "http://127.0.0.1#",
        "http://[::1]:65536",
    ] {
        read(
            api.settings("\"1\"", "origins")
                .json(&json!({"allowed_origins":[target]})),
            422,
        )
        .await;
    }
    api.stop().await;
}

#[tokio::test]
async fn capabilities_expose_the_running_workflow_executor_to_studio() {
    let root = tempfile::tempdir().unwrap();
    let api = Live::bind(root.path(), true).await;
    let caps = read(api.get("/capabilities"), 200).await;
    api.stop().await;
    assert_eq!(
        caps["workflow_node_types"],
        json!(["agent", "branch", "approval", "mcp_tool", "subgraph"])
    );
    assert_eq!(caps["execution_backends"], json!(["trusted_local"]));
    assert_eq!(caps["client_authentication"], "none");
    assert_eq!(caps["pty"], false);
    assert_eq!(caps["diagnostics"], json!([]));
}

#[tokio::test]
async fn capabilities_do_not_advertise_an_executor_on_a_transport_only_server() {
    let (_root, api) = fixture().await;
    let caps = read(api.get("/capabilities"), 200).await;
    api.stop().await;
    assert_eq!(caps["workflow_node_types"], json!([]));
    assert_eq!(caps["execution_backends"], json!([]));
    assert_eq!(caps["diagnostics"], json!([]));
}

#[tokio::test]
async fn capabilities_and_health_report_a_missing_command_image_without_disabling_local_work() {
    let root = tempfile::tempdir().unwrap();
    let profile = root.path().join("db");
    Store::open(profile.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    std::fs::write(
        profile.join("config.yaml"),
        "settings:\n  sandbox:\n    enabled: true\n",
    )
    .unwrap();
    let api = Live::bind(root.path(), true).await;
    let caps = read(api.get("/capabilities"), 200).await;
    let health = read(api.get("/health"), 200).await;
    api.stop().await;
    assert_eq!(health["status"], "degraded");
    assert_eq!(health["storage"], "ready");
    assert_eq!(caps["execution_backends"], json!(["trusted_local"]));
    assert_eq!(caps["diagnostics"][0]["code"], "sandbox_unavailable");
    assert_eq!(health["diagnostics"], caps["diagnostics"]);
}

#[tokio::test]
async fn capabilities_recheck_a_published_sandbox_change_in_the_same_profile() {
    let root = tempfile::tempdir().unwrap();
    let api = Live::bind(root.path(), true).await;
    let config = root.path().join("db/config.yaml");
    std::fs::write(&config, "settings:\n  sandbox:\n    enabled: true\n").unwrap();
    read(api.get("/service/settings"), 200).await;
    let disabled = read(api.get("/capabilities"), 200).await;
    std::fs::write(config, "settings:\n  sandbox:\n    enabled: false\n").unwrap();
    read(api.get("/service/settings"), 200).await;
    let current = read(api.get("/capabilities"), 200).await;
    api.stop().await;
    assert_eq!(disabled["diagnostics"][0]["code"], "sandbox_unavailable");
    assert_eq!(current["diagnostics"], json!([]));
    assert_eq!(current["execution_backends"], json!(["trusted_local"]));
}

#[tokio::test]
async fn capabilities_publish_only_mounted_routes() {
    let (_root, api) = fixture().await;
    let caps = read(api.get("/capabilities"), 200).await;
    let mut operations: Vec<_> = zeekagent_api::registered_surface().unwrap()["operations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v["id"].as_str().unwrap().to_owned())
        .collect();
    operations.sort();
    assert_eq!(caps["implemented_operations"], json!(operations));
    api.stop().await;
}

fn message(text: &str) -> Value {
    json!({"workspace_id":null,"execution_mode":"trusted_local",
           "input":{"content_blocks":[{"type":"text","text":text}]}})
}

#[tokio::test]
async fn a_service_profile_cannot_be_registered_as_a_workspace() {
    let (root, api) = fixture().await;
    let req = api
        .post("/workspaces", "untrusted")
        .json(&json!({"root_path":root.path().join("db")}));
    status(req, 403).await;
    api.stop().await;
}

#[tokio::test]
async fn conditional_patch_without_an_idempotency_key_is_still_a_write() {
    let (root, api) = fixture().await;
    let directory = root.path().join("project");
    std::fs::create_dir(&directory).unwrap();
    let workspace = read(
        api.post("/workspaces", "new")
            .json(&json!({"root_path":directory})),
        201,
    )
    .await;
    let path = format!("/workspaces/{}", workspace["id"].as_str().unwrap());
    let result = read(
        api.client
            .patch(format!("{}{path}", api.origin))
            .header("If-Match", "\"1\"")
            .json(&json!({"name":"Updated"})),
        200,
    )
    .await;
    assert_eq!(result["name"], "Updated");
    assert_eq!(result["version"], 2);
    api.stop().await;
}

#[tokio::test]
async fn missing_model_keeps_the_new_session_out_of_the_list() {
    let (_root, api) = fixture().await;
    let err = read(
        api.post("/sessions", "missing").json(&message("Start")),
        503,
    )
    .await;
    assert_eq!(
        err["error"]["details"]["configuration_required"],
        "model_ref"
    );
    assert_eq!(read(api.get("/sessions"), 200).await["items"], json!([]));
    api.stop().await;
}

async fn with_model() -> (TempDir, Live) {
    let (root, api) = fixture().await;
    let provider = json!({
        "definition":{"name":"offline","protocol":"openai_chat","base_url":"http://127.0.0.1:1/v1",
            "model_profiles":[{"name":"model","context_window_tokens":16384,"max_output_tokens":4096,
                "vision":false,"tool_calling":true,"structured_output":false}]},
        "enabled":true,"write_scope":{"scope":"user"}
    });
    read(api.post("/providers", "add-route").json(&provider), 201).await;
    // Installing a provider also updates the user configuration document.
    let settings = status(api.get("/service/settings"), 200).await;
    let etag = settings.headers()["etag"].to_str().unwrap();
    read(
        api.settings(etag, "choose-model")
            .json(&json!({"default_model_ref":"offline/model"})),
        200,
    )
    .await;
    (root, api)
}

#[tokio::test]
async fn committed_session_and_original_message_reopen_with_one_identity() {
    let (root, api) = with_model().await;
    let submitted = message("Start with read-only review.");
    let first = read(api.post("/sessions", "request").json(&submitted), 201).await;
    let path = format!(
        "/sessions/{}/messages",
        first["session"]["id"].as_str().unwrap()
    );
    let messages = read(api.get(&path), 200).await;
    assert_eq!(messages["items"].as_array().unwrap().len(), 1);
    api.stop().await;
    let api = Live::start(root.path()).await;
    assert_eq!(
        first,
        read(api.post("/sessions", "request").json(&submitted), 201).await
    );
    assert_eq!(messages["items"], read(api.get(&path), 200).await["items"]);
    let err = read(
        api.post("/sessions", "request").json(&message("Other")),
        409,
    )
    .await;
    assert_eq!(err["error"]["code"], "idempotency_conflict");
    api.stop().await;
}

async fn next_event(stream: &mut Response) -> (String, Value) {
    let mut frame = Vec::new();
    while !frame.windows(2).any(|w| w == b"\n\n") {
        frame.extend_from_slice(&stream.chunk().await.unwrap().expect("stream ended"));
    }
    let line = String::from_utf8(frame).unwrap();
    let token = line.lines().find_map(|s| s.strip_prefix("id: ")).unwrap();
    let data = line.lines().find_map(|s| s.strip_prefix("data: ")).unwrap();
    (token.into(), serde_json::from_str(data).unwrap())
}

#[tokio::test]
async fn reconnect_prefers_last_event_id_and_filters_other_scopes() {
    let (_root, api) = fixture().await;
    let mut stream = status(api.get("/events"), 200).await;
    read(
        api.settings("\"1\"", "one")
            .json(&json!({"harness_mode":"sim"})),
        200,
    )
    .await;
    let (token, event) = next_event(&mut stream).await;
    assert_eq!(event["type"], "configuration.changed");
    drop(stream);
    read(
        api.settings("\"2\"", "two")
            .json(&json!({"harness_mode":"standard"})),
        200,
    )
    .await;
    let mut resumed = status(
        api.get("/events?after=bad").header("last-event-id", &token),
        200,
    )
    .await;
    let (_, second) = next_event(&mut resumed).await;
    assert_eq!(second["sequence"], event["sequence"].as_i64().unwrap() + 1);
    drop(resumed);
    read(
        api.get("/events?exclude_deltas=true")
            .header("last-event-id", &token),
        400,
    )
    .await;
    read(
        api.get("/events?session_id=another")
            .header("last-event-id", &token),
        404,
    )
    .await;
    api.stop().await;
}

#[tokio::test]
async fn expired_run_cursor_restores_a_matching_snapshot_instead_of_streaming() {
    let (root, api) = with_model().await;
    let session = read(
        api.post("/sessions", "start")
            .json(&message("Debug a cursor")),
        201,
    )
    .await;
    let run = session["run"]["run_id"].as_str().unwrap();
    let path = format!("/runs/{run}/snapshot");
    let source = read(api.get(&path), 200).await;
    let cursor = source["snapshot_cursor"].as_str().unwrap();
    let feed = format!("/events?run_id={run}");
    api.stop().await;
    let db = Store::open(root.path().join("db")).await.unwrap();
    db.write(|tx| {
        tx.execute("UPDATE native_profile SET epoch='restored_from_backup'", [])?;
        Ok(())
    })
    .await
    .unwrap();
    db.shutdown().await.unwrap();
    let api = Live::start(root.path()).await;
    let err = read(api.get(&feed).header("last-event-id", cursor), 410).await;
    assert_eq!(err["error"]["code"], "event_cursor_expired");
    assert_eq!(
        err["error"]["details"]["snapshot_url"],
        format!("/api/v1{path}")
    );
    let restored = read(api.get(&path), 200).await;
    assert_eq!(restored["messages"], source["messages"]);
    assert_ne!(restored["snapshot_cursor"], cursor);
    let resumed = status(
        api.get(&feed).header(
            "last-event-id",
            restored["snapshot_cursor"].as_str().unwrap(),
        ),
        200,
    )
    .await;
    drop(resumed);
    api.stop().await;
}

#[tokio::test]
async fn unavailable_run_cannot_establish_a_subscription() {
    let (_root, api) = fixture().await;
    status(api.get("/events?run_id=missing"), 404).await;
    api.stop().await;
}

fn upload(api: &Live, key: &str, data: &str) -> RequestBuilder {
    api.post("/artifacts",key).header("content-type","multipart/form-data; boundary=sep").body(format!(
        "--sep\r\nContent-Disposition: form-data; name=\"file\"; filename=\"sample.txt\"\r\nContent-Type: text/plain\r\n\r\n{data}\r\n--sep--\r\n"
    ))
}

#[tokio::test]
async fn immutable_bytes_and_single_ranges_agree_with_the_upload() {
    let (_root, api) = fixture().await;
    let created = read(upload(&api, "a", "abcdef"), 201).await;
    let path = created["content_url"]
        .as_str()
        .unwrap()
        .strip_prefix("/api/v1")
        .unwrap();
    let interval = status(api.get(path).header("range", "bytes=2-4"), 206).await;
    assert_eq!(interval.headers()["content-range"], "bytes 2-4/6");
    assert_eq!(interval.bytes().await.unwrap().as_ref(), b"cde");
    assert_eq!(
        status(api.get(path).header("range", "bytes=9-"), 416)
            .await
            .headers()["content-range"],
        "bytes */6"
    );
    assert_eq!(created, read(upload(&api, "a", "abcdef"), 201).await);
    read(upload(&api, "a", "other"), 409).await;
    api.stop().await;
}

#[tokio::test]
async fn damaged_payload_is_never_served_even_on_a_partial_request() {
    let (root, api) = fixture().await;
    let entry = read(upload(&api, "a", "abcdef"), 201).await;
    let hash = entry["digest"]
        .as_str()
        .unwrap()
        .strip_prefix("sha256:")
        .unwrap();
    std::fs::write(root.path().join("db/blobs").join(hash), b"abcde!").unwrap();
    let path = entry["content_url"]
        .as_str()
        .unwrap()
        .strip_prefix("/api/v1")
        .unwrap();
    read(api.get(path).header("range", "bytes=0-1"), 503).await;
    api.stop().await;
}
