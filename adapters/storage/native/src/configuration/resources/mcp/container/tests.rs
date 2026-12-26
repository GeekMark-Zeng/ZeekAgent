//! Exercise the actual request, approval, operation journal and MCP protocol.
//! All Engine requests end in an in-memory duplex stream in this test task.
use super::*;
use crate::{configuration, conversations, effects, execution, providers};
use std::{
    io,
    sync::{Arc, Mutex},
};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, DuplexStream};
use zeekagent_mcp::{
    Pending,
    container::{Connector, Engine, Pipe},
};
use zeekagent_models::client::Cancellation;

tokio::task_local! {pub(super) static ENGINE:Engine;}
const ID: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const JOB: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

#[derive(Default)]
struct Requests {
    requests: Vec<String>,
    fixture: Value,
    calls: Vec<String>,
    control: Vec<String>,
    offline: bool,
    port: Option<u16>,
}

#[derive(Clone, Default)]
struct Peer(Arc<Mutex<Requests>>);
impl Connector for Peer {
    fn open(&self) -> Pending<'_, Box<dyn Pipe>> {
        let owner = self.clone();
        Box::pin(async move {
            if owner.0.lock().unwrap().offline {
                return Err(zeekagent_mcp::Error::Transport);
            }
            let (reader, writer) = tokio::io::duplex(16384);
            tokio::spawn(async move {
                let _ = owner.respond(writer).await;
            });
            Ok(Box::new(reader) as Box<dyn Pipe>)
        })
    }
}

async fn send(stream: &mut BufReader<DuplexStream>, value: Value) -> io::Result<()> {
    let bytes = format!("{value}\n");
    let target = stream.get_mut();
    target.write_all(&[1, 0, 0, 0]).await?;
    target.write_u32(bytes.len() as u32).await?;
    target.write_all(bytes.as_bytes()).await
}

impl Peer {
    async fn respond(&self, pipe: DuplexStream) -> io::Result<()> {
        let mut stream = BufReader::new(pipe);
        let mut request = String::new();
        stream.read_line(&mut request).await?;
        let route = request.split_whitespace().nth(1).unwrap();
        self.0.lock().unwrap().requests.push(request.clone());
        let mut size = 0;
        loop {
            let mut line = String::new();
            stream.read_line(&mut line).await?;
            if line == "\r\n" {
                break;
            }
            if let Some(n) = line.strip_prefix("Content-Length: ") {
                size = n.trim().parse().unwrap();
            }
        }
        let mut data = vec![0; size];
        stream.read_exact(&mut data).await?;
        if route.contains("/attach?") || route.ends_with("/start") && route.contains("/exec/") {
            stream.get_mut().write_all(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: tcp\r\nConnection: Upgrade\r\n\r\n").await?;
            let guard = route.contains("/attach?");
            let port = self.0.lock().unwrap().port;
            let mut opened = false;
            let mut accepted = false;
            if guard {
                send(&mut stream, json!({"guard":1})).await?;
            }
            loop {
                let mut line = String::new();
                if stream.read_line(&mut line).await? == 0 {
                    return Ok(());
                }
                if guard {
                    self.0.lock().unwrap().control.push(line.trim().to_string());
                    if let Some(port) = port {
                        if line == "READY\n" {
                            send(&mut stream, json!({"ready":true,"port":15000})).await?;
                        } else if line == "OK 1\n" {
                            accepted = true;
                        } else if line == "PING\n" {
                            let events = if !opened {
                                opened = true;
                                json!([{"kind":"open","id":1,"host":"127.0.0.1","port":port}])
                            } else if accepted {
                                accepted = false;
                                json!([{"kind":"data","id":1,"data":hex::encode("fixture")}])
                            } else {
                                json!([])
                            };
                            send(&mut stream, json!({"alive":true,"events":events})).await?;
                        }
                        continue;
                    }
                    if line == "READY\n" {
                        send(&mut stream, json!({"ready":true})).await?;
                    }
                    if line == "PING\n" {
                        send(&mut stream, json!({"alive":true})).await?;
                    }
                    continue;
                }
                let message: Value = serde_json::from_str(&line).unwrap();
                let method = message["method"].as_str().unwrap();
                self.0.lock().unwrap().calls.push(method.to_string());
                let result = match method {
                    "server/discover" => json!({"supportedVersions":["2026-07-28"],
                        "capabilities":{"tools":{}},"resultType":"complete"}),
                    "tools/list" => {
                        json!({"tools":[{"name":"inspect","inputSchema":{"type":"object"}}]})
                    }
                    _ => panic!("Unexpected MCP call"),
                };
                send(
                    &mut stream,
                    json!({"id":message["id"],"jsonrpc":"2.0","result":result}),
                )
                .await?;
            }
        }
        let image = format!("sha256:{ID}");
        let (code, body) = {
            let mut log = self.0.lock().unwrap();
            if route.ends_with("/info") {
                (200, json!({"OSType":"linux"}))
            } else if route.contains("/images/") {
                (
                    200,
                    json!({"Os":"linux","Id":image,"Config":{"Labels":{
                        "org.zeekagent.mcp.guard":"1","org.zeekagent.mcp.proxy":"1"}}}),
                )
            } else if route.contains("/create?") {
                log.fixture = serde_json::from_slice(&data).unwrap();
                log.fixture["Labels"]["org.zeekagent.mcp.proxy"] = json!("1");
                assert_eq!(log.fixture["HostConfig"]["NetworkMode"], "none");
                (201, json!({"Id":ID,"Warnings":[]}))
            } else if route.ends_with("/json") {
                let name = log.fixture["Labels"]["zeek.environment"].as_str().unwrap();
                (
                    200,
                    json!({"Id":ID,"Image":image,"Config":log.fixture,
                    "Name":format!("/{name}"),"HostConfig":log.fixture["HostConfig"],
                    "State":{"Running":false},"Mounts":[]}),
                )
            } else if route.ends_with("/exec") {
                if log.port.is_some() {
                    let exec: Value = serde_json::from_slice(&data).unwrap();
                    let vars = exec["Env"].as_array().unwrap();
                    assert!(vars.contains(&json!("HTTP_PROXY=http://127.0.0.1:15000")));
                    assert!(vars.contains(&json!("HTTPS_PROXY=http://127.0.0.1:15000")));
                    assert!(vars.contains(&json!("NO_PROXY=")));
                }
                (201, json!({"Id":JOB}))
            } else {
                assert!(route.ends_with("/start") || request.starts_with("DELETE "));
                (204, Value::Null)
            }
        };
        let body = if code == 204 {
            String::new()
        } else {
            body.to_string()
        };
        let reply = format!(
            "HTTP/1.1 {code} OK\r\nContent-Length: {}\r\n\r\n{body}",
            body.len()
        );
        stream.get_mut().write_all(reply.as_bytes()).await
    }
}

async fn worker(store: &Store) -> Result<Value> {
    let req = runtime::request(store);
    let lease = store
        .write(move |db| execution::claim_job(db, &req, "synthetic", &["mcp_connection"]))
        .await?
        .unwrap();
    let id = lease.job_id.clone();
    runtime::mcp_job(store, runtime::request(store), lease, &Cancellation::new()).await?;
    store
        .read(move |db| {
            crate::visible_job(db, &id)?;
            let raw: String = db.query_row(
                "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
                [id],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str(&raw)?)
        })
        .await
}

async fn create_session(store: &Store, workspace: Option<String>) -> Result<String> {
    let mut provider = Call::new("createProvider");
    provider.body = json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{
        "name":"fixture","protocol":"openai_chat","base_url":"http://127.0.0.1:1/v1",
        "model_profiles":[{"name":"controlled","vision":false,"tool_calling":true,
            "structured_output":false,"context_window_tokens":32000,"max_output_tokens":4096}]}});
    let key = RequestKey::new("POST", "/providers", "provider", &provider)?;
    providers::dispatch(store, provider, Some(key)).await?;
    let mut req = Call::new("createSessionFromMessage");
    req.body = json!({"workspace_id":workspace,"execution_mode":"isolated","permission_level":"workspace_full",
        "model_ref":"fixture/controlled","harness_mode":"standard",
        "input":{"content_blocks":[{"type":"text","text":"Use the private snapshot."}]}});
    let key = RequestKey::new("POST", "/sessions", "session", &req)?;
    let (req, key) = conversations::refresh_for_admission(store, req, key)
        .await?
        .unwrap();
    let response = store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?;
    Ok(field(&response.body["session"], "id")?.into())
}

async fn captured_session(store: &Store, temp: &std::path::Path) -> Result<String> {
    use sha2::{Digest, Sha256};
    let root = temp.join("project");
    std::fs::create_dir_all(root.join(".zeek")).unwrap();
    std::fs::create_dir(root.join("src")).unwrap();
    let mut req = Call::new("createWorkspace");
    req.body = json!({"root_path":root});
    let key = RequestKey::new("POST", "/workspaces", "workspace", &req)?;
    let workspace = store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?
        .body;
    let session = create_session(store, Some(field(&workspace, "id")?.to_owned())).await?;
    let req = runtime::request(store);
    let (task, target) = store
        .write(move |db| {
            let task = execution::claim_job(db, &req, "capture", &["working_copy"])?.unwrap();
            let target = execution::copy_target(db, &req, &task)?;
            Ok((task, target))
        })
        .await?;
    let bytes = b"snapshot";
    let digest = |content: &[u8]| format!("sha256:{}", hex::encode(Sha256::digest(content)));
    let manifest = json!({"schema_version":1,"directories":["src"],"files":[{
        "path":"src/input","byte_length":bytes.len(),"executable":false,"digest":digest(bytes)
    }]});
    let identity = digest(&serde_json::to_vec(&manifest)?);
    let mut sink = execution::prepare_copy(store, target, manifest, &identity)?;
    sink.file("src/input", bytes)?;
    let copy = sink.finish()?;
    let req = runtime::request(store);
    store
        .write(move |db| execution::complete_copy(db, &req, &task, &copy))
        .await?;
    std::fs::write(root.join("src/input"), b"host-only bytes").unwrap();
    Ok(session)
}

#[derive(PartialEq)]
enum Scenario {
    Close,
    Missing,
    Replaced,
    OwnershipLost,
    Revoked,
    AgentRevoked,
    PrivateAllowed,
    PrivateDenied,
    Snapshot,
}

async fn control_observed(peer: &Peer, expected: &str) {
    tokio::time::timeout(std::time::Duration::from_secs(5), async {
        while !peer
            .0
            .lock()
            .unwrap()
            .control
            .iter()
            .any(|line| line == expected)
        {
            tokio::time::sleep(std::time::Duration::from_millis(10)).await;
        }
    })
    .await
    .expect("The control message did not reach the synthetic guard");
}

async fn exercise(
    store: &Store,
    peer: Peer,
    scenario: Scenario,
    temp: &std::path::Path,
) -> Result<()> {
    let session = if scenario == Scenario::Snapshot {
        captured_session(store, temp).await?
    } else {
        create_session(store, None).await?
    };
    let mut req = Call::new("createMcpServer");
    req.body = json!({"enabled":true,"name":"sample","write_scope":{"scope":"user"},
        "connection":{"transport":"stdio","execution_mode":"isolated","command":"/fixture/tool"}});
    if scenario == Scenario::Snapshot {
        req.body["connection"]["cwd"] = json!("/workspace/src");
    }
    if scenario == Scenario::AgentRevoked {
        req.body["connection"]["workspace_access"] = json!("workspace_full");
    }
    let listener = if matches!(scenario, Scenario::PrivateAllowed | Scenario::PrivateDenied) {
        let endpoint = tokio::net::TcpListener::bind(("127.0.0.1", 0))
            .await
            .unwrap();
        let port = endpoint.local_addr().unwrap().port();
        peer.0.lock().unwrap().port = Some(port);
        req.body["connection"]["network_targets"] = json!([{
            "host":"127.0.0.1","port":port,"allow_private":scenario == Scenario::PrivateAllowed
        }]);
        Some(endpoint)
    } else {
        None
    };
    let key = RequestKey::new("POST", "/mcp-servers", "server", &req)?;
    let server = configuration::dispatch(store, req, Some(key)).await?.body;
    let server_id = field(&server, "id")?;
    let mut req = Call::new("createMcpConnection");
    req.path.insert("server_id".into(), server_id.into());
    req.body = json!({"session_id":session,"execution_context":{"mode":"isolated"}});
    let key = RequestKey::new("POST", "/connections", "connect", &req)?;
    configuration::dispatch(store, req, Some(key)).await?;
    let pending = worker(store).await?;
    assert_eq!(pending["status"], "waiting_approval", "{pending}");
    assert!(peer.0.lock().unwrap().requests.is_empty());
    let mut req = Call::new("getApproval");
    req.path.insert(
        "approval_id".into(),
        pending["approval_ids"][0].as_str().unwrap().into(),
    );
    let ticket = store
        .read(move |db| Ok(effects::handle(db, &req)?.body))
        .await?;
    if let Some(server) = &listener {
        assert_eq!(
            ticket["target"]["container"]["network_targets"][0],
            json!({"host":"127.0.0.1","port":server.local_addr().unwrap().port(),
                "allow_private":scenario == Scenario::PrivateAllowed})
        );
    }
    let mut req = Call::new("decideApproval");
    req.epoch = store.epoch().into();
    req.path
        .insert("approval_id".into(), field(&ticket, "id")?.into());
    req.body = json!({"decision":"approve","grant_scope":"none","expected_version":1,"action_digest":ticket["action_digest"]});
    req.version = Some(1);
    store.write(move |db| effects::handle(db, &req)).await?;
    peer.0.lock().unwrap().offline = scenario == Scenario::Missing;
    let result = worker(store).await?;
    if scenario == Scenario::Missing {
        assert_eq!(result["status"], "failed");
        assert_eq!(result["diagnostics"][0]["code"], "dependency_unavailable");
        let operation = field(&ticket, "operation_id")?.to_owned();
        let op = store.read(move |db| effects::get(db, &operation)).await?;
        assert_eq!(op["status"], "not_started");
        assert!(peer.0.lock().unwrap().requests.is_empty());
        return Ok(());
    }
    assert_eq!(result["status"], "succeeded", "{result}");
    if let Some(endpoint) = listener {
        if scenario == Scenario::PrivateAllowed {
            control_observed(&peer, "OK 1").await;
            let (mut socket, _) = endpoint.accept().await.unwrap();
            let mut bytes = [0u8; 7];
            tokio::time::timeout(
                std::time::Duration::from_secs(5),
                socket.read_exact(&mut bytes),
            )
            .await
            .unwrap()
            .unwrap();
            assert_eq!(&bytes, b"fixture");
            socket.write_all(b"answer").await.unwrap();
            control_observed(&peer, &format!("DATA 1 {}", hex::encode("answer"))).await;
        } else {
            control_observed(&peer, "DENY 1").await;
            assert!(
                tokio::time::timeout(std::time::Duration::from_millis(50), endpoint.accept())
                    .await
                    .is_err()
            );
        }
    }
    let mut req = Call::new("listMcpTools");
    req.path.insert("server_id".into(), server_id.into());
    req.query.insert("session_id".into(), session.clone());
    let tools = configuration::dispatch(store, req, None).await?.body;
    assert_eq!(tools["items"][0]["name"], "inspect");
    assert_eq!(tools["items"][0]["catalog_approved"], false);
    let mut req = Call::new("listMcpConnections");
    req.path.insert("server_id".into(), server_id.into());
    req.query.insert("session_id".into(), session.clone());
    if matches!(scenario, Scenario::Replaced | Scenario::OwnershipLost) {
        peer.0.lock().unwrap().fixture["Labels"]["zeek.owner"] = json!("another-profile");
    }
    if scenario == Scenario::Replaced {
        store.mcp.shutdown();
        configuration::startup(store).await?;
    } else if matches!(
        scenario,
        Scenario::Revoked | Scenario::OwnershipLost | Scenario::AgentRevoked
    ) {
        if scenario == Scenario::AgentRevoked {
            let directory = store.directory().join("agents");
            std::fs::create_dir_all(&directory).unwrap();
            std::fs::write(
                directory.join("zeekagent.yaml"),
                json!({"name":"zeekagent","type":"main","extends":"builtin","permission":"workspace_readonly"})
                    .to_string(),
            ).unwrap();
        } else {
            std::fs::write(store.directory().join("config.yaml"), "settings: {}\n").unwrap();
        }
        let until = tokio::time::Instant::now() + std::time::Duration::from_secs(6);
        loop {
            runtime::prune(store, None).await?;
            let mut list = Call::new("listMcpConnections");
            list.path.insert("server_id".into(), server_id.into());
            list.query.insert("session_id".into(), session.clone());
            let current = configuration::dispatch(store, list, None).await?.body;
            if current["items"][0]["status"] != "ready" {
                break;
            }
            assert!(tokio::time::Instant::now() < until);
            tokio::time::sleep(std::time::Duration::from_millis(50)).await;
        }
    }
    let current = configuration::dispatch(store, req, None).await?.body;
    if matches!(scenario, Scenario::Replaced | Scenario::OwnershipLost) {
        assert_eq!(current["items"][0]["status"], "failed");
        assert_eq!(
            current["items"][0]["last_error"]["code"],
            "operation_result_unknown"
        );
        assert!(
            peer.0
                .lock()
                .unwrap()
                .requests
                .iter()
                .all(|v| !v.starts_with("DELETE "))
        );
        return Ok(());
    }
    if matches!(scenario, Scenario::Revoked | Scenario::AgentRevoked) {
        assert_eq!(current["items"][0]["status"], "disconnected");
        assert!(
            peer.0
                .lock()
                .unwrap()
                .requests
                .last()
                .unwrap()
                .starts_with("DELETE ")
        );
        return Ok(());
    }
    let mut req = Call::new("closeMcpConnection");
    req.path.insert("server_id".into(), server_id.into());
    req.query.insert("session_id".into(), session);
    req.version = current["items"][0]["version"].as_i64();
    assert_eq!(configuration::dispatch(store, req, None).await?.status, 204);
    let log = peer.0.lock().unwrap();
    assert_eq!(log.calls, ["server/discover", "tools/list"]);
    assert!(log.requests.last().unwrap().starts_with("DELETE "));
    if scenario == Scenario::Snapshot {
        let expected = [
            format!("D {}", hex::encode("src")),
            format!("F false 8 {}", hex::encode("src/input")),
            format!("B {}", hex::encode("snapshot")),
            "READY".to_owned(),
        ];
        assert_eq!(&log.control[..4], &expected);
        assert!(log.fixture["HostConfig"]["Binds"].is_null());
    } else {
        assert_eq!(log.control[0], "READY");
    }
    Ok(())
}

async fn run(scenario: Scenario) {
    let temp = tempfile::tempdir().unwrap();
    let root = temp.path().join("profile");
    let store = Store::open(root.clone()).await.unwrap();
    std::fs::write(
        root.join("config.yaml"),
        json!({"settings":{"sandbox":{
        "enabled":true,"image":format!("sha256:{ID}")}}})
        .to_string(),
    )
    .unwrap();
    configuration::startup(&store).await.unwrap();
    let peer = Peer::default();
    let result = ENGINE
        .scope(
            Engine::with_connector(Arc::new(peer.clone())),
            exercise(&store, peer, scenario, temp.path()),
        )
        .await;
    store.shutdown().await.unwrap();
    result.unwrap();
}

#[tokio::test]
async fn approved_image_owns_one_private_channel_until_explicit_close() {
    run(Scenario::Close).await
}

#[tokio::test]
async fn missing_engine_fails_preflight_without_a_launch_record() {
    run(Scenario::Missing).await
}

#[tokio::test]
async fn restarted_service_cannot_destroy_an_environment_replaced_by_another_owner() {
    run(Scenario::Replaced).await
}

#[tokio::test]
async fn withdrawing_the_configured_image_revokes_the_live_channel_on_renewal() {
    run(Scenario::Revoked).await
}

#[tokio::test]
async fn loss_of_ownership_marks_one_channel_unknown_without_stopping_the_watcher() {
    run(Scenario::OwnershipLost).await
}

#[tokio::test]
async fn private_egress_reaches_only_the_reviewed_loopback_endpoint() {
    run(Scenario::PrivateAllowed).await
}

#[tokio::test]
async fn private_egress_is_denied_when_the_review_does_not_cover_private_addresses() {
    run(Scenario::PrivateDenied).await
}

#[tokio::test]
async fn isolated_cwd_and_input_bytes_belong_to_the_reviewed_snapshot() {
    run(Scenario::Snapshot).await
}

#[tokio::test]
async fn a_read_only_agent_override_on_disk_revokes_the_writable_channel() {
    run(Scenario::AgentRevoked).await
}
