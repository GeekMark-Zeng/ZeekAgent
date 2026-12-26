//! The owner is the only component that resolves or dials. The guest can
//! request an exact authorized destination but never supplies an IP override,
//! a private-network flag, a transfer budget or a socket address to connect.
use super::*;
use std::{
    collections::BTreeMap,
    sync::atomic::{AtomicU64, Ordering},
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    sync::mpsc,
    task::JoinHandle,
    time::timeout,
};

const CHUNK: usize = 16 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Report {
    alive: bool,
    events: Vec<Event>,
}

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "lowercase", deny_unknown_fields)]
enum Event {
    Open { id: u64, host: String, port: u16 },
    Data { id: u64, data: String },
    Close { id: u64 },
}

struct Client {
    send: mpsc::Sender<Vec<u8>>,
    receive: mpsc::Receiver<Reply>,
    task: JoinHandle<Result<()>>,
    ready: bool,
}

impl Drop for Client {
    fn drop(&mut self) {
        self.task.abort();
    }
}

enum Reply {
    Accepted,
    Bytes(Vec<u8>),
}

#[derive(Clone)]
struct Authority {
    access: Arc<dyn Access>,
    remaining: Arc<AtomicU64>,
    idle: Duration,
}

impl Authority {
    async fn transfer(&self, size: usize) -> Result<()> {
        self.access.check().await?;
        self.remaining
            .try_update(Ordering::AcqRel, Ordering::Acquire, |n| {
                n.checked_sub(size as u64)
            })
            .map_err(|_| Error::Limit)?;
        Ok(())
    }

    async fn run(
        self,
        target: Target,
        mut from_tool: mpsc::Receiver<Vec<u8>>,
        to_tool: mpsc::Sender<Reply>,
    ) -> Result<()> {
        let mut peer = timeout(self.idle, async {
            self.access.check().await?;
            self.access.connect(&target).await
        })
        .await
        .map_err(|_| Error::Timeout)??;
        to_tool
            .send(Reply::Accepted)
            .await
            .map_err(|_| Error::Transport)?;
        let mut buffer = [0; CHUNK];
        loop {
            let progress = timeout(self.idle, async {
                tokio::select! {
                    output = from_tool.recv() => {
                        let Some(bytes) = output else { return Ok(false); };
                        self.transfer(bytes.len()).await?;
                        peer.write_all(&bytes).await.map_err(|_| Error::Transport)?;
                        peer.flush().await.map_err(|_| Error::Transport)?;
                    }
                    input = peer.read(&mut buffer) => {
                        let count = input.map_err(|_| Error::Transport)?;
                        if count == 0 {
                            return Ok(false);
                        }
                        self.transfer(count).await?;
                        let bytes = Reply::Bytes(buffer[..count].to_vec());
                        to_tool.send(bytes).await.map_err(|_| Error::Transport)?;
                    }
                }
                Ok::<_, Error>(true)
            })
            .await
            .map_err(|_| Error::Timeout)??;
            if !progress {
                return Ok(());
            }
        }
    }
}

pub(super) struct Proxy {
    targets: Vec<Target>,
    capacity: usize,
    last: u64,
    clients: BTreeMap<u64, Client>,
    authority: Authority,
}

impl Proxy {
    pub(super) fn new(targets: Vec<Target>, limits: &Limits, access: Arc<dyn Access>) -> Self {
        Self {
            targets,
            capacity: limits.max_connections as usize,
            last: 0,
            clients: BTreeMap::new(),
            authority: Authority {
                access,
                remaining: Arc::new(AtomicU64::new(limits.max_transfer_bytes)),
                idle: Duration::from_secs_f64(limits.idle_timeout_seconds),
            },
        }
    }

    fn open(&mut self, id: u64, host: &str, port: u16) -> Result<bool> {
        if self.last.checked_add(1) != Some(id) {
            return Err(Error::Protocol);
        }
        self.last = id;
        let Some(target) = self
            .targets
            .iter()
            .find(|v| v.host == host && v.port == port)
        else {
            return Ok(false);
        };
        if self.clients.len() >= self.capacity
            || self.authority.remaining.load(Ordering::Acquire) == 0
        {
            return Ok(false);
        }
        let (send, input) = mpsc::channel(4);
        let (output, receive) = mpsc::channel(4);
        let task = tokio::spawn(self.authority.clone().run(target.clone(), input, output));
        self.clients.insert(
            id,
            Client {
                send,
                receive,
                task,
                ready: false,
            },
        );
        Ok(true)
    }

    pub(super) fn tick(&mut self, receipt: Value) -> Result<Vec<String>> {
        let report: Report = serde_json::from_value(receipt).map_err(|_| Error::Protocol)?;
        if !report.alive || report.events.len() > self.capacity {
            return Err(Error::Protocol);
        }
        let mut commands = vec![];
        for event in report.events {
            match event {
                Event::Open { id, host, port } => {
                    if !self.open(id, &host, port)? {
                        commands.push(format!("DENY {id}"));
                    }
                }
                Event::Close { id } if id > 0 && id <= self.last => {
                    self.clients.remove(&id);
                }
                Event::Data { id, data } if id > 0 && id <= self.last => {
                    let Some(peer) = self.clients.get(&id) else {
                        // A close may already be travelling in the other direction.
                        continue;
                    };
                    if !peer.ready || data.is_empty() || data.len() > 2 * CHUNK {
                        return Err(Error::Protocol);
                    }
                    let bytes = hex::decode(data).map_err(|_| Error::Protocol)?;
                    if peer.send.try_send(bytes).is_err() {
                        self.clients.remove(&id);
                        commands.push(format!("CLOSE {id}"));
                    }
                }
                _ => return Err(Error::Protocol),
            }
        }
        self.clients.retain(|id, peer| {
            match peer.receive.try_recv() {
                Ok(Reply::Accepted) => {
                    peer.ready = true;
                    commands.push(format!("OK {id}"));
                }
                Ok(Reply::Bytes(bytes)) => {
                    commands.push(format!("DATA {id} {}", hex::encode(bytes)))
                }
                Err(mpsc::error::TryRecvError::Empty) => {}
                Err(mpsc::error::TryRecvError::Disconnected) => {
                    let verb = if peer.ready { "CLOSE" } else { "DENY" };
                    commands.push(format!("{verb} {id}"));
                    return false;
                }
            }
            true
        });
        Ok(commands)
    }
}
