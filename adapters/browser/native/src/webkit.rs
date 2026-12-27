//! A single WebKit job has a private duplex stream. The desktop owns the
//! lifetime but cannot claim this job, submit its frames or read its files.
use crate::execution::{Entry, Job};
use crate::host::nonce;
use crate::receipts::Frame;
use crate::{Error, Result};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{sync::Arc, time::Duration};
use tokio::time::Instant;
use zeekagent_sandbox::{AuthorizedService, StdioSession};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Message {
    kind: String,
    payload: Value,
}

const CHUNK: usize = 512 * 1024;
const LIMIT: usize = 16 * 1024 * 1024;

#[derive(Default)]
struct Resource {
    path: String,
    bytes: Vec<u8>,
    offset: usize,
}

impl Resource {
    async fn read(&mut self, job: &Job, request: &Value) -> Result<Value> {
        let path = request["path"].as_str().ok_or(Error::Invalid)?;
        if request["offset"].as_u64() != Some(self.offset as u64) {
            return Err(Error::Conflict);
        }
        if self.offset == 0 {
            self.bytes = match job.resource(path).await {
                Ok(body) if body.len() <= LIMIT => body,
                _ => {
                    // A missing resource can be an intentional negative test.
                    // A revoked owner must instead end the whole execution.
                    job.current().await?;
                    return Ok(json!({"missing":true}));
                }
            };
            self.path = path.to_owned();
        }
        if path != self.path {
            return Err(Error::Conflict);
        }
        let end = (self.offset + CHUNK).min(self.bytes.len());
        let last = end == self.bytes.len();
        let data = STANDARD.encode(&self.bytes[self.offset..end]);
        if last {
            *self = Self::default();
        } else {
            self.offset = end;
        }
        Ok(json!({"data":data,"final":last}))
    }
}

async fn open(job: Arc<Job>, grant: Arc<AuthorizedService>) -> Result<StdioSession> {
    let runtime = tokio::runtime::Handle::current();
    tokio::task::spawn_blocking(move || {
        grant.open(
            |record| {
                runtime.block_on(job.journal.persist(Entry::Checkpoint {
                    execution_id: job.id.clone(),
                    checkpoint: json!({"webkit_launch":record}),
                }))
            },
            || {
                let authority = runtime.block_on(job.journal.authority())?;
                if job.cancelled() {
                    return Err(std::io::ErrorKind::Interrupted.into());
                }
                Ok(authority)
            },
        )
    })
    .await
    .map_err(|_| Error::Unknown)?
    .map_err(|_| Error::Unknown)
}

fn send(pipe: &mut StdioSession, content: &impl serde::Serialize) -> Result<()> {
    pipe.send(serde_json::to_vec(content).map_err(|_| Error::Invalid)?)
        .map_err(|_| Error::Unknown)
}

pub(super) async fn run(job: Arc<Job>, grant: Arc<AuthorizedService>) -> Result<()> {
    job.claim(&nonce()?[..32]).await?;
    let mut pipe = open(job.clone(), grant).await?;
    job.current().await?;
    send(&mut pipe, &job.scenario)?;
    let mut sequence = 0u16;
    let mut resource = Resource::default();
    let mut checked = Instant::now();
    loop {
        let Some(bytes) = pipe.poll().map_err(|_| Error::Unknown)? else {
            if checked.elapsed() >= Duration::from_millis(250) {
                job.current().await?;
                checked = Instant::now();
            }
            tokio::time::sleep(Duration::from_millis(2)).await;
            continue;
        };
        let Message { kind, payload } =
            serde_json::from_slice(&bytes).map_err(|_| Error::Invalid)?;
        let reply = if kind == "resource" {
            resource.read(&job, &payload).await?
        } else {
            if !matches!(
                kind.as_str(),
                "ready" | "intent" | "step" | "artifact" | "done" | "fatal"
            ) {
                return Err(Error::Conflict);
            }
            sequence = sequence.checked_add(1).ok_or(Error::Invalid)?;
            let terminal = matches!(kind.as_str(), "done" | "fatal");
            let frame = Frame::new(json!({"sequence":sequence,"kind":kind,"payload":payload}))?;
            let receipt = job.submit(frame).await?;
            if terminal {
                return Ok(());
            }
            receipt
        };
        job.current().await?;
        checked = Instant::now();
        send(&mut pipe, &reply)?;
    }
}
