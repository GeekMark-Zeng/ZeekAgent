//! In-memory Engine peer shared by the adapter and service offline suites.
use super::*;
use std::sync::Mutex;
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, DuplexStream, duplex};

pub const TOOL: &str = "/usr/local/bin/sample";
pub const CONTAINER: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
pub const EXEC: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

#[derive(Default)]
pub(super) struct Scenario {
    pub(super) requests: Vec<String>,
    pub(super) definition: Option<Value>,
    pub(super) owner_changed: bool,
    pub(super) control: Vec<String>,
    pub(super) tool: Vec<Value>,
    pub(super) proxy: bool,
    pub(super) idle: bool,
    pub(super) command: Option<CommandCase>,
}
#[derive(Default, Clone)]
pub struct Fake(pub(super) Arc<Mutex<Scenario>>);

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
                        let ready = if self.0.lock().unwrap().proxy {
                            json!({"ready":true,"port":3489})
                        } else {
                            json!({"ready":true})
                        };
                        frame(&mut io, &ready).await?;
                    }
                    if line.trim() == "PING" {
                        // Routed heartbeats always include the relay event list,
                        // even while no client has opened a connection.
                        let heartbeat = if self.0.lock().unwrap().proxy {
                            json!({"alive":true, "events":[]})
                        } else {
                            json!({"alive":true})
                        };
                        frame(&mut io, &heartbeat).await?;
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
                if state.proxy {
                    config["Labels"]["org.zeekagent.mcp.proxy"] = json!("1");
                }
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
                    if state.proxy {
                        assert_eq!(body["Env"][0], "HTTP_PROXY=http://127.0.0.1:3489");
                    } else {
                        assert_eq!(body["Env"], json!([]));
                    }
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

#[derive(Clone, Copy)]
pub enum CommandCase {
    Completed,
    Truncated,
    InvalidFrame,
    Oversized,
    Alias,
    WrongOwner,
    Slow,
    ShortFile,
}

impl CommandCase {
    pub(super) async fn output(self, io: &mut BufReader<DuplexStream>) -> std::io::Result<()> {
        let sink = io.get_mut();
        if matches!(self, Self::Slow) {
            sink.read_to_end(&mut Vec::new()).await?;
            return Ok(());
        }
        for (channel, data) in [(1u8, &b"{\"complete\":true}\n"[..]), (2, &[255, 0, 27][..])] {
            sink.write_all(&[channel, 0]).await?;
            sink.write_all(&[0, 0]).await?;
            let extra = u32::from(
                matches!(self, Self::InvalidFrame)
                    || channel == 2 && matches!(self, Self::Truncated),
            );
            sink.write_u32(data.len() as u32 + extra).await?;
            sink.write_all(data).await?;
        }
        Ok(())
    }

    pub(super) fn exit(self) -> Value {
        let owner = if matches!(self, Self::WrongOwner) {
            EXEC
        } else {
            CONTAINER
        };
        json!({"ExitCode":3,"Running":false,"ID":EXEC,"ContainerID":owner})
    }

    pub(super) async fn export(self, socket: &mut BufReader<DuplexStream>) -> std::io::Result<()> {
        let mut replies = vec![
            json!({"directory":hex::encode("notes")}),
            json!({"file":hex::encode("notes/data"),"size":if matches!(self,Self::Oversized){600}else{3}}),
            json!({"bytes":if matches!(self, Self::ShortFile){"01"}else{"0aff00"}}),
        ];
        if matches!(self, Self::Alias) {
            replies.push(json!({"file":hex::encode("Notes/Data"),"size":0}));
        }
        for event in replies {
            frame(socket, &event).await?;
            let mut next = String::new();
            if socket.read_line(&mut next).await? == 0 {
                return Ok(());
            }
            assert_eq!(next, "NEXT\n");
        }
        frame(socket, &json!({"complete":true})).await
    }
}

impl Fake {
    pub fn command(case: CommandCase) -> Self {
        let peer = Self::default();
        peer.0.lock().unwrap().command = Some(case);
        peer
    }
    pub fn contacted(&self) -> bool {
        !self.0.lock().unwrap().requests.is_empty()
    }
    pub fn change_owner(&self) {
        self.0.lock().unwrap().owner_changed = true;
    }
    pub fn removal_count(&self) -> usize {
        self.0
            .lock()
            .unwrap()
            .requests
            .iter()
            .filter(|s| s.contains("?force=true"))
            .count()
    }
    pub fn launched(&self) -> bool {
        self.0
            .lock()
            .unwrap()
            .requests
            .iter()
            .any(|v| v.ends_with("/exec"))
    }
    pub fn routed(&self) {
        self.0.lock().unwrap().proxy = true;
    }
    pub fn control(&self) -> Vec<String> {
        self.0.lock().unwrap().control.clone()
    }
}
