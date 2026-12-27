use super::*;
use crate::{Connector, Pending, Pipe};
use std::{
    collections::VecDeque,
    sync::{Arc, Mutex},
};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader, duplex};

const TAG: &str = "registry.invalid:5000/team/service:staged";
const LINUX: &str = r#"{"OSType":"linux"}"#;
const ID: &str = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const MANIFEST: &str = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

#[derive(Default)]
struct Peer {
    responses: Mutex<VecDeque<String>>,
    requests: Arc<Mutex<Vec<String>>>,
}

impl Peer {
    fn start(frames: &[String]) -> (Engine, Arc<Self>) {
        let peer = Arc::new(Self::default());
        peer.responses
            .lock()
            .unwrap()
            .extend(frames.iter().cloned());
        (Engine::with_connector(peer.clone()), peer)
    }
    fn lines(&self) -> Vec<String> {
        self.requests.lock().unwrap().clone()
    }
}

impl Connector for Peer {
    fn open(&self) -> Pending<'_, Box<dyn Pipe>> {
        Box::pin(async {
            let (client, server) = duplex(8192);
            let frame = self
                .responses
                .lock()
                .unwrap()
                .pop_front()
                .expect("unexpected engine request");
            let log = self.requests.clone();
            tokio::spawn(async move {
                let mut wire = BufReader::new(server);
                let mut line = String::new();
                wire.read_line(&mut line).await.unwrap();
                log.lock().unwrap().push(line.trim_end().to_owned());
                loop {
                    line.clear();
                    wire.read_line(&mut line).await.unwrap();
                    if line == "\r\n" {
                        break;
                    }
                    let key = line.split(':').next().unwrap().to_lowercase();
                    assert!(matches!(
                        key.as_str(),
                        "host" | "connection" | "content-length" | "content-type"
                    ));
                }
                let _ = wire.get_mut().write_all(frame.as_bytes()).await;
            });
            Ok(Box::new(client) as Box<dyn Pipe>)
        })
    }
}

fn response(payload: &str) -> String {
    format!(
        "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n{payload}",
        payload.len()
    )
}

fn streamed(payload: &str) -> String {
    let mut wire = String::from("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n");
    for bytes in payload.as_bytes().chunks(5) {
        wire += &format!(
            "{:x}\r\n{}\r\n",
            bytes.len(),
            std::str::from_utf8(bytes).unwrap()
        );
    }
    wire + "0\r\n\r\n"
}

fn image() -> Value {
    json!({
        "Id":ID, "Os":"linux", "RepoDigests":[format!("registry.invalid:5000/team/service@{MANIFEST}")],
        "Config":{"Labels":{"org.zeekagent.mcp.guard":"1"}}
    })
}

fn local() -> ImageSelection<'static> {
    ImageSelection {
        reference: TAG,
        endpoint: None,
        command: false,
        routed: false,
        pull: false,
    }
}

#[tokio::test]
async fn status_checks_linux_without_contacting_an_image_or_changing_state() {
    let (engine, peer) = Peer::start(&[response(LINUX)]);
    let status = engine.sandbox_status(None).await.unwrap();
    assert_eq!(status["image_downloaded"], false);
    assert_eq!(status["endpoint"], Settings::local_endpoint());
    assert_eq!(peer.lines(), ["GET /v1.43/info HTTP/1.1"]);
}

#[tokio::test]
async fn no_remote_or_user_supplied_socket_is_ever_opened() {
    let (engine, _) = Peer::start(&[]);
    for endpoint in [
        "https://registry.invalid",
        "unix:///tmp/other.sock",
        "npipe:////./pipe/other",
    ] {
        assert_eq!(
            engine.sandbox_status(Some(endpoint)).await,
            Err(Error::Definition)
        );
        let choice = ImageSelection {
            endpoint: Some(endpoint),
            pull: true,
            ..local()
        };
        assert_eq!(engine.prepare_image(&choice).await, Err(Error::Definition));
    }
}

#[tokio::test]
async fn local_preparation_prints_only_a_valid_pinned_configuration() {
    let (engine, peer) = Peer::start(&[response(LINUX), response(&image().to_string())]);
    let output = engine.prepare_image(&local()).await.unwrap();
    assert_eq!(output["image_id"], ID);
    assert_eq!(output["pull_requested"], false);
    let settings = Settings::parse(&output["settings"]["sandbox"]).unwrap();
    assert_eq!(settings.image().unwrap(), ID);
    assert_eq!(
        peer.lines(),
        [
            "GET /v1.43/info HTTP/1.1",
            "GET /v1.43/images/registry.invalid:5000/team/service:staged/json HTTP/1.1",
        ]
    );
}

#[tokio::test]
async fn an_unavailable_local_image_does_not_trigger_a_pull() {
    let (engine, peer) = Peer::start(&[
        response(LINUX),
        "HTTP/1.1 404 Missing\r\nContent-Length: 0\r\n\r\n".into(),
    ]);
    assert_eq!(
        engine.prepare_image(&local()).await,
        Err(Error::Unsupported)
    );
    assert_eq!(peer.lines().len(), 2);
}

#[tokio::test]
async fn an_untrusted_image_never_yields_reusable_settings() {
    let mut volumes = image();
    volumes["Config"]["Volumes"] = json!({"/var/lib/data":{}});
    let mut foreign = image();
    foreign["Os"] = json!("windows");
    let mut unguarded = image();
    unguarded["Config"]["Labels"] = json!({});
    let mut mutable = image();
    mutable["Id"] = json!("other:stable");
    for metadata in [volumes, foreign, unguarded, mutable] {
        let (engine, _) = Peer::start(&[response(LINUX), response(&metadata.to_string())]);
        assert_eq!(
            engine.prepare_image(&local()).await,
            Err(Error::Unsupported)
        );
    }
}

#[tokio::test]
async fn command_and_forwarding_modes_recheck_the_existing_guard_policy() {
    for (command, routed) in [(true, false), (false, true), (true, true)] {
        let (engine, _) = Peer::start(&[response(LINUX), response(&image().to_string())]);
        assert_eq!(
            engine
                .prepare_image(&ImageSelection {
                    command,
                    routed,
                    ..local()
                })
                .await,
            Err(Error::Unsupported)
        );
    }
    let mut eligible = image();
    eligible["Config"]["Labels"]["org.zeekagent.command.guard"] = json!("1");
    eligible["Config"]["Labels"]["org.zeekagent.mcp.proxy"] = json!("1");
    let (engine, _) = Peer::start(&[response(LINUX), response(&eligible.to_string())]);
    let output = engine
        .prepare_image(&ImageSelection {
            command: true,
            routed: true,
            ..local()
        })
        .await
        .unwrap();
    assert_eq!(output["image_id"], ID);
}

#[tokio::test]
async fn malformed_pull_references_fail_before_opening_the_engine() {
    let (engine, _) = Peer::start(&[]);
    for reference in [
        "",
        "team/app",
        "app:",
        "app:latest?fromSrc=bad",
        "https://example.invalid/repo:v1",
        "../app:v1",
        "/app:v1",
        "app//other:v1",
        "user@example.invalid/item:v1",
        "app:v1\r\nBad",
        "registry.invalid:300000/test:tag",
        "app@sha256:fake",
        ID,
    ] {
        let choice = ImageSelection {
            reference,
            pull: true,
            ..local()
        };
        assert_eq!(
            engine.prepare_image(&choice).await,
            Err(Error::Definition),
            "{reference}"
        );
    }
}

#[tokio::test]
async fn explicit_pull_requests_one_selector_and_checks_the_streamed_digest() {
    let (engine, peer) = Peer::start(&[
        response(LINUX),
        streamed(&format!("{{\"status\":\"Digest: {MANIFEST}\"}}\n")),
        response(&image().to_string()),
    ]);
    let report = engine
        .prepare_image(&ImageSelection {
            pull: true,
            ..local()
        })
        .await
        .unwrap();
    assert_eq!(report["image_id"], ID);
    assert_eq!(report["pull_requested"], true);
    assert_eq!(
        peer.lines(),
        [
            "GET /v1.43/info HTTP/1.1",
            "POST /v1.43/images/create?fromImage=registry.invalid%3A5000%2Fteam%2Fservice&tag=staged HTTP/1.1",
            "GET /v1.43/images/registry.invalid:5000/team/service:staged/json HTTP/1.1",
        ]
    );
}

#[tokio::test]
async fn an_in_band_error_after_success_never_falls_back_to_an_old_cached_image() {
    for line in [
        r#"{"error":"failure"}"#,
        r#"{"errorDetail":{}}"#,
        "not-json",
    ] {
        let stream = streamed(&format!("{{\"status\":\"Digest: {MANIFEST}\"}}\n{line}\n"));
        let (engine, peer) = Peer::start(&[response(LINUX), stream]);
        assert_eq!(
            engine
                .prepare_image(&ImageSelection {
                    pull: true,
                    ..local()
                })
                .await,
            Err(Error::Protocol)
        );
        assert_eq!(peer.lines().len(), 2);
    }
}

#[tokio::test]
async fn an_engine_redirect_is_never_followed() {
    let redirect =
        "HTTP/1.1 302 Found\r\nLocation: https://example.invalid\r\nContent-Length: 0\r\n\r\n";
    let (engine, peer) = Peer::start(&[response(LINUX), redirect.into()]);
    assert_eq!(
        engine
            .prepare_image(&ImageSelection {
                pull: true,
                ..local()
            })
            .await,
        Err(Error::Transport)
    );
    assert_eq!(peer.lines().len(), 2);
}

#[tokio::test]
async fn a_tag_change_between_pull_and_inspection_is_not_a_receipt() {
    let stream = streamed(&format!("{{\"status\":\"Digest: {ID}\"}}\n"));
    let (engine, _) = Peer::start(&[response(LINUX), stream, response(&image().to_string())]);
    assert_eq!(
        engine
            .prepare_image(&ImageSelection {
                pull: true,
                ..local()
            })
            .await,
        Err(Error::Authority)
    );
}

#[tokio::test]
async fn explicit_local_config_id_cannot_resolve_to_another_image() {
    let (engine, _) = Peer::start(&[response(LINUX), response(&image().to_string())]);
    assert_eq!(
        engine
            .prepare_image(&ImageSelection {
                reference: MANIFEST,
                ..local()
            })
            .await,
        Err(Error::Authority)
    );
}

#[tokio::test]
async fn an_explicit_repository_digest_uses_manifest_identity_and_returns_the_config_id() {
    let reference = format!("registry.invalid:5000/team/service@{MANIFEST}");
    let (engine, _) = Peer::start(&[response(LINUX), response(&image().to_string())]);
    let report = engine
        .prepare_image(&ImageSelection {
            reference: &reference,
            ..local()
        })
        .await
        .unwrap();
    assert_eq!(report["image_id"], ID);
    let stream = streamed(&format!("{{\"status\":\"Digest: {ID}\"}}\n"));
    let (engine, _) = Peer::start(&[response(LINUX), stream]);
    assert_eq!(
        engine
            .prepare_image(&ImageSelection {
                reference: &reference,
                pull: true,
                ..local()
            })
            .await,
        Err(Error::Authority)
    );
}
