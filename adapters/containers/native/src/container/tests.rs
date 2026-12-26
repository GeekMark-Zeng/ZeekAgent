use super::*;
mod commands;
mod egress;
use std::{
    path::PathBuf,
    sync::{
        Mutex,
        atomic::{AtomicBool, Ordering},
    },
};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, DuplexStream, duplex};

const TOOL: &str = "/usr/local/bin/sample";
const CONTAINER: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const EXEC: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

fn plan() -> Plan {
    let image = format!("sha256:{CONTAINER}");
    Plan {
        settings: Settings::parse(&json!({"enabled":true,"image":image})).unwrap(),
        identity: Identity {
            owner: EXEC.into(),
            operation: zeekagent_domain::new_id("operation"),
            environment: zeekagent_domain::new_id("zeek-mcp-env"),
            image,
        },
        arguments: vec![TOOL.to_owned(), "sample argument".to_owned()],
        read_only: true,
        cwd: "/workspace".into(),
        targets: vec![],
    }
}

#[test]
fn engine_configuration_never_accepts_a_remote_address_tag_or_privileged_identity() {
    for (key, value) in [
        ("endpoint", json!("tcp://127.0.0.1:2375")),
        ("image", json!("example:latest")),
        ("uid", json!(0)),
        ("gid", json!(0)),
        ("lease_seconds", json!(5)),
        ("enabled", json!("true")),
    ] {
        let mut raw = json!({"enabled":true,"image":format!("sha256:{CONTAINER}")});
        raw[key] = value;
        assert!(Settings::parse(&raw).is_err());
    }
}

#[test]
fn isolated_launch_uses_no_host_mount_direct_network_or_shell() {
    let plan = plan();
    let options = plan.definition();
    assert_eq!(options["Entrypoint"], json!([settings::GUARD]));
    assert!(!options.to_string().contains(TOOL));
    let host = &options["HostConfig"];
    assert_eq!(host["ReadonlyRootfs"], true);
    assert_eq!(host["NetworkMode"], "none");
    assert_eq!(host["CapDrop"], json!(["ALL"]));
    assert_eq!(host["Init"], true);
    assert!(host["Binds"].is_null() && host["Mounts"].is_null());
    assert!(
        host["Tmpfs"]["/workspace"]
            .as_str()
            .unwrap()
            .contains("mode=0750")
    );
    assert_ne!(options["User"], "0:0");
    assert_ne!(
        options["User"],
        format!("{}:{}", plan.settings.uid, plan.settings.gid)
    );
}

struct Scratch(PathBuf);
impl Scratch {
    fn new() -> Self {
        let path = std::env::temp_dir().join(zeekagent_domain::new_id("zeek-guard-test"));
        std::fs::create_dir(&path).unwrap();
        Self(path)
    }
}
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.0.join("data/marker"));
        let _ = std::fs::remove_dir(self.0.join("data"));
        let _ = std::fs::remove_dir(&self.0);
    }
}

#[test]
fn guard_rejects_a_directory_outside_the_empty_input_tree() {
    let root = Scratch::new();
    let (tx, rx) = std::sync::mpsc::channel();
    tx.send(format!("D {}", hex::encode("../outside"))).unwrap();
    let result = guard::serve(
        &rx,
        std::io::sink(),
        &root.0,
        Duration::from_secs(1),
        guard::Mode::ReadOnly,
        0,
    );
    assert_eq!(result.unwrap_err().kind(), std::io::ErrorKind::InvalidData);
}

#[test]
fn guard_stops_when_the_owner_keeps_stdin_open_but_fails_to_renew() {
    let root = Scratch::new();
    let (tx, rx) = std::sync::mpsc::channel();
    tx.send("READY".to_owned()).unwrap();
    tx.send("PING".to_owned()).unwrap();
    let result = guard::serve(
        &rx,
        std::io::sink(),
        &root.0,
        Duration::from_millis(25),
        guard::Mode::ReadOnly,
        0,
    );
    assert_eq!(result.unwrap_err().kind(), std::io::ErrorKind::TimedOut);
}

struct Policy(AtomicBool);
impl Access for Policy {
    fn check(&self) -> Pending<'_, ()> {
        Box::pin(async {
            if self.0.load(Ordering::Acquire) {
                Ok(())
            } else {
                Err(Error::Authority)
            }
        })
    }
    fn read<'a>(&'a self, _file: &'a File) -> Pending<'a, Vec<u8>> {
        Box::pin(async { Ok(b"sample".to_vec()) })
    }
}

#[derive(Default)]
struct Scenario {
    requests: Vec<String>,
    definition: Option<Value>,
    owner_changed: bool,
    control: Vec<String>,
    tool: Vec<Value>,
    proxy: bool,
    idle: bool,
    command: Option<commands::Scenario>,
}
#[derive(Default, Clone)]
struct Fake(Arc<Mutex<Scenario>>);

impl Connector for Fake {
    fn open(&self) -> Pending<'_, Box<dyn Pipe>> {
        let peer = self.clone();
        Box::pin(async move {
            let (client, server) = duplex(8192);
            tokio::spawn(async move {
                let _ = peer.reply(server).await;
            });
            Ok(Box::new(client) as Box<dyn Pipe>)
        })
    }
}

async fn frame(socket: &mut BufReader<DuplexStream>, message: &Value) -> std::io::Result<()> {
    let bytes = format!("{message}\n");
    let sink = socket.get_mut();
    for block in bytes.as_bytes().chunks(7) {
        sink.write_all(&[1, 0, 0, 0]).await?;
        sink.write_u32(block.len() as u32).await?;
        sink.write_all(block).await?;
    }
    Ok(())
}

impl Fake {
    async fn reply(&self, raw: DuplexStream) -> std::io::Result<()> {
        let mut io = BufReader::new(raw);
        let mut request = String::new();
        io.read_line(&mut request).await?;
        let raw = request.split_whitespace().nth(1).unwrap();
        let path = raw.strip_prefix("/v1.43").unwrap();
        let mut size = 0;
        loop {
            let mut header = String::new();
            io.read_line(&mut header).await?;
            if header == "\r\n" {
                break;
            }
            if let Some(length) = header.strip_prefix("Content-Length: ") {
                size = length.trim().parse().unwrap();
            }
        }
        let mut bytes = vec![0u8; size];
        io.read_exact(&mut bytes).await?;
        let body = if size == 0 {
            Value::Null
        } else {
            serde_json::from_slice(&bytes).unwrap()
        };
        self.0.lock().unwrap().requests.push(path.into());
        if path.contains("/attach?") || path.ends_with("/start") && path.starts_with("/exec/") {
            io.get_mut().write_all(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: tcp\r\n\r\n").await?;
            let guard = path.contains("/attach?");
            let command = self.0.lock().unwrap().command;
            if guard {
                frame(&mut io, &json!({"guard":1})).await?;
            } else if let Some(event) = command {
                return event.output(&mut io).await;
            } else if self.0.lock().unwrap().idle {
                let notice =
                    b"{\"jsonrpc\":\"2.0\",\"method\":\"notifications/tools/list_changed\"}\n";
                let output = io.get_mut();
                output.write_all(&[1, 0, 0]).await?;
                tokio::time::sleep(Duration::from_millis(20)).await;
                output.write_u8(0).await?;
                output.write_u32(notice.len() as u32).await?;
                output.write_all(&notice[..8]).await?;
                tokio::time::sleep(Duration::from_millis(20)).await;
                output.write_all(&notice[8..]).await?;
            }
            loop {
                let mut line = String::new();
                if io.read_line(&mut line).await? == 0 {
                    return Ok(());
                }
                if guard {
                    self.0.lock().unwrap().control.push(line.trim().to_owned());
                    if line.trim() == "EXPORT"
                        && let Some(event) = command
                    {
                        return event.export(&mut io).await;
                    }
                    if line.trim() == "READY" {
                        frame(&mut io, &json!({"ready":true})).await?;
                    }
                    if line.trim() == "PING" {
                        frame(&mut io, &json!({"alive":true})).await?;
                    }
                } else {
                    let message: Value = serde_json::from_str(&line).unwrap();
                    self.0.lock().unwrap().tool.push(message.clone());
                    frame(
                        &mut io,
                        &json!({"id":message["id"],"jsonrpc":"2.0","result":{"ok":true}}),
                    )
                    .await?;
                }
            }
        }
        let (code, data) = {
            let mut state = self.0.lock().unwrap();
            if path == "/info" {
                (200, json!({"OSType":"linux"}))
            } else if path.starts_with("/images/") {
                let proxy = if state.proxy { "1" } else { "0" };
                (
                    200,
                    json!({"Id":format!("sha256:{CONTAINER}"),"Os":"linux",
                    "Config":{"Labels":{"org.zeekagent.mcp.guard":"1","org.zeekagent.mcp.proxy":proxy,
                        "org.zeekagent.command.guard":if state.command.is_some() {"1"} else {"0"}}}}),
                )
            } else if path.starts_with("/containers/create?") {
                assert!(!body.to_string().contains("only-for-the-child"));
                state.definition = Some(body);
                (201, json!({"Id":CONTAINER,"Warnings":[]}))
            } else if path == format!("/exec/{EXEC}/json") {
                (200, state.command.unwrap().exit())
            } else if path.ends_with("/json") && state.definition.is_none() {
                (404, json!({}))
            } else if path.ends_with("/json") {
                let mut config = state.definition.clone().unwrap();
                let name = format!(
                    "/{}",
                    config["Labels"]["zeek.environment"].as_str().unwrap()
                );
                if state.owner_changed {
                    config["Labels"]["zeek.operation"] = json!("different");
                }
                (
                    200,
                    json!({"Id":CONTAINER,"Name":name,"Image":config["Image"],"Config":config,
                    "HostConfig":config["HostConfig"],"State":{"Running":false},"Mounts":[]}),
                )
            } else if path.ends_with("/exec") {
                assert_eq!(body["Cmd"], json!([TOOL, "sample argument"]));
                if state.command.is_some() {
                    assert_eq!(body["Env"], json!([]));
                    assert_eq!(body["AttachStdin"], false);
                } else {
                    assert_eq!(body["Env"], json!(["LABEL=only-for-the-child"]));
                }
                assert_eq!(body["Privileged"], false);
                assert_eq!(body["User"], "1000:1000");
                (201, json!({"Id":EXEC}))
            } else {
                assert!(path.ends_with("/start") || request.starts_with("DELETE "));
                (204, Value::Null)
            }
        };
        let data = if code == 204 {
            String::new()
        } else {
            data.to_string()
        };
        let headers = format!(
            "HTTP/1.1 {code} OK\r\nContent-Length: {}\r\n\r\n{data}",
            data.len()
        );
        io.get_mut().write_all(headers.as_bytes()).await
    }
}

#[tokio::test]
async fn requested_egress_requires_the_selected_image_to_supply_the_proxy() {
    let fake = Fake::default();
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let mut plan = plan();
    plan.targets.push(Target {
        host: "example.invalid".into(),
        port: 443,
        allow_private: false,
    });
    assert_eq!(engine.probe(&plan).await, Err(Error::Unsupported));
    fake.0.lock().unwrap().proxy = true;
    assert_eq!(engine.probe(&plan).await, Ok(()));
    assert_eq!(plan.definition()["HostConfig"]["NetworkMode"], "none");
    assert_eq!(plan.definition()["Cmd"][2], "10");
    assert!(fake.0.lock().unwrap().definition.is_none());
}

#[tokio::test]
async fn the_synthetic_engine_requires_the_same_owner_for_start_and_cleanup() {
    let fake = Fake::default();
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    fake.0.lock().unwrap().owner_changed = true;
    let plan = plan();
    let identity = plan.identity.clone();
    let access = Arc::new(Policy(AtomicBool::new(true)));
    let inputs = Inputs {
        schema_version: 1,
        ..Default::default()
    };
    let launch = engine
        .start(plan, inputs, Zeroizing::new(vec![]), access)
        .await;
    assert!(matches!(launch, Err(Error::Authority)));
    assert_eq!(engine.remove(&identity).await, Err(Error::Authority));
    let state = fake.0.lock().unwrap();
    assert!(
        state
            .requests
            .iter()
            .all(|s| !s.ends_with("/start") && !s.contains("?force="))
    );
}

#[tokio::test]
async fn the_synthetic_engine_materializes_only_verified_inputs_and_rechecks_the_session() {
    use sha2::{Digest, Sha256};
    let fake = Fake::default();
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let policy = Arc::new(Policy(AtomicBool::new(true)));
    let plan = plan();
    let inputs = Inputs {
        schema_version: 1,
        directories: vec!["data".into()],
        files: vec![File {
            path: "data/marker".into(),
            byte_length: 6,
            executable: false,
            digest: format!("sha256:{}", hex::encode(Sha256::digest(b"sample"))),
        }],
    };
    engine.probe(&plan).await.unwrap();
    let env = Zeroizing::new(vec!["LABEL=only-for-the-child".into()]);
    let mut tool = engine
        .start(plan, inputs, env, policy.clone())
        .await
        .unwrap();
    tool.send(json!({"id":7})).await.unwrap();
    assert_eq!(tool.receive().await.unwrap()["id"], 7);
    policy.0.store(false, Ordering::Release);
    assert_eq!(tool.send(json!({"id":8})).await, Err(Error::Authority));
    tool.abort().await.unwrap();
    let state = fake.0.lock().unwrap();
    assert_eq!(state.control[2], format!("B {}", hex::encode("sample")));
    assert_eq!(state.tool, vec![json!({"id":7})]);
    assert_eq!(
        state
            .requests
            .iter()
            .filter(|s| s.contains("?force="))
            .count(),
        1
    );
}

#[tokio::test]
async fn idle_stdio_preserves_split_frame_headers_and_payloads_without_a_request() {
    let fake = Fake::default();
    fake.0.lock().unwrap().idle = true;
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let policy = Arc::new(Policy(AtomicBool::new(true)));
    let inputs = Inputs {
        schema_version: 1,
        ..Default::default()
    };
    let env = Zeroizing::new(vec!["LABEL=only-for-the-child".into()]);
    let mut tool = engine.start(plan(), inputs, env, policy).await.unwrap();
    let notice = tokio::time::timeout(Duration::from_secs(1), async {
        loop {
            if let Some(value) = tool.try_receive().unwrap() {
                return value;
            }
            tokio::time::sleep(Duration::from_millis(2)).await;
        }
    })
    .await
    .unwrap();
    assert_eq!(notice["method"], "notifications/tools/list_changed");
    assert!(fake.0.lock().unwrap().tool.is_empty());
    tool.abort().await.unwrap();
}
