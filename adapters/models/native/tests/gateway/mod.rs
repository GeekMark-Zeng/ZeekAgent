use std::{
    collections::BTreeSet,
    sync::{Arc, Mutex},
    time::Duration,
};

use serde_json::{Value, json};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    sync::oneshot,
    task::JoinHandle,
    time::timeout,
};
use zeekagent_models::{
    Message, ModelRequest,
    client::{Access, Authority, Denied, Invocation, Material, Purpose, Receipt},
};

type ObservedAttempt = (Purpose, u32, String, [u8; 32]);

#[derive(Default, Clone)]
pub struct Gate {
    pub source: Option<String>,
    pub seen: Arc<Mutex<Vec<ObservedAttempt>>>,
    pub reject_at: Option<u32>,
    pub observed: Arc<Mutex<Vec<Receipt>>>,
    accepted: Arc<Mutex<BTreeSet<(String, u64, u32)>>>,
}

impl Authority for Gate {
    fn observe(&self, receipt: &Receipt) -> Result<(), Denied> {
        self.observed.lock().unwrap().push(receipt.clone());
        Ok(())
    }
    async fn resolve(&self, access: &Access<'_>) -> Result<Material, Denied> {
        assert_eq!(access.endpoint.host_str(), Some("127.0.0.1"));
        assert_eq!(access.proxy, None);
        match access.credential_ref {
            Some("credential_sign") => Ok(Material::credential(
                self.source.clone().ok_or(Denied::Scope)?,
                18,
            )),
            Some("credential_test") => Ok(Material::credential("synthetic".into(), 17)),
            Some("credential_embedding") => Ok(Material::credential("embedding".into(), 18)),
            Some(_) => Err(Denied::CredentialUnavailable),
            None => Ok(Material::anonymous()),
        }
    }

    async fn admit(&self, access: &Access<'_>, revision: u64) -> Result<(), Denied> {
        if let Some(reference) = access.credential_ref {
            assert_eq!(
                revision,
                if reference == "credential_test" {
                    17
                } else {
                    18
                }
            );
        } else {
            assert_eq!(revision, 0);
        }
        let call = access.invocation;
        self.seen.lock().unwrap().push((
            access.purpose,
            access.ordinal,
            access.endpoint.to_string(),
            access.request_digest,
        ));
        if self.reject_at == Some(access.ordinal) {
            return Err(Denied::Changed);
        }
        if !self.accepted.lock().unwrap().insert((
            call.operation_id.clone(),
            call.generation,
            access.ordinal,
        )) {
            return Err(Denied::Duplicate);
        }
        Ok(())
    }
}

pub fn invocation(operation: &str) -> Invocation {
    Invocation {
        workspace_id: Some("ws".into()),
        session_id: Some("session".into()),
        operation_id: operation.into(),
        generation: 1,
    }
}

pub fn chat() -> ModelRequest {
    ModelRequest::chat(vec![Message::user("Hello")])
}

pub struct Received {
    pub header: String,
    pub original: String,
    pub body: Value,
}

pub struct Stub {
    pub url: String,
    requests: JoinHandle<Vec<Received>>,
    pub connected: oneshot::Receiver<()>,
}

async fn receive(socket: &mut TcpStream) -> Received {
    let mut bytes = Vec::with_capacity(1024);
    let boundary = loop {
        let n = socket.read_buf(&mut bytes).await.unwrap();
        assert!(n > 0 && bytes.len() < 1_000_000);
        if let Some(position) = bytes.windows(4).position(|w| w == b"\r\n\r\n") {
            break position + 4;
        }
    };
    let original = std::str::from_utf8(&bytes[..boundary]).unwrap().to_string();
    let header = original.to_ascii_lowercase();
    let length = header
        .lines()
        .find_map(|h| h.strip_prefix("content-length: "))
        .map(|n| n.parse::<usize>().unwrap())
        .unwrap_or_default();
    while bytes.len() < boundary + length {
        assert!(socket.read_buf(&mut bytes).await.unwrap() > 0);
    }
    let body = if header.contains("content-type: application/x-www-form-urlencoded") {
        json!(std::str::from_utf8(&bytes[boundary..]).unwrap())
    } else if length > 0 {
        serde_json::from_slice(&bytes[boundary..]).unwrap()
    } else {
        Value::Null
    };
    Received {
        header,
        original,
        body,
    }
}

impl Stub {
    pub async fn serve(responses: Vec<Vec<u8>>) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let (started, connected) = oneshot::channel();
        let requests = tokio::spawn(async move {
            let mut started = Some(started);
            let mut results = Vec::new();
            for response in responses {
                let (mut socket, _) = listener.accept().await.unwrap();
                let item = receive(&mut socket).await;
                if let Some(started) = started.take() {
                    let _ = started.send(());
                }
                results.push(item);
                if response.is_empty() {
                    let _ = socket.read(&mut [0u8; 1]).await;
                    continue;
                }
                for bytes in response.chunks(47) {
                    if socket.write_all(bytes).await.is_err() {
                        break;
                    }
                    tokio::task::yield_now().await;
                }
                let _ = socket.shutdown().await;
            }
            results
        });
        Self {
            url,
            requests,
            connected,
        }
    }

    pub async fn done(self) -> Vec<Received> {
        timeout(Duration::from_secs(5), self.requests)
            .await
            .expect("fixture requests")
            .unwrap()
    }
}

pub fn response(status: &str, mime: &str, headers: &str, body: &[u8]) -> Vec<u8> {
    let mut bytes=format!(
        "HTTP/1.1 {status}\r\nConnection: close\r\nContent-Type: {mime}\r\nContent-Length: {}\r\n{headers}\r\n",body.len()
    ).into_bytes();
    bytes.extend_from_slice(body);
    bytes
}

pub fn document(value: Value) -> Vec<u8> {
    response(
        "200 OK",
        "application/json; charset=utf-8",
        "",
        value.to_string().as_bytes(),
    )
}

pub fn events(values: Vec<Value>) -> Vec<u8> {
    let body = values
        .iter()
        .map(|value| format!("data: {value}\n\n"))
        .collect::<String>();
    response(
        "200 OK",
        "text/event-stream; charset=utf-8",
        "x-request-id: request_test\r\n",
        body.as_bytes(),
    )
}

pub fn answer(text: &str) -> Vec<u8> {
    document(
        json!({"id":"response","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":text}}],
        "usage":{"prompt_tokens":12,"completion_tokens":3,"total_tokens":15}}),
    )
}
