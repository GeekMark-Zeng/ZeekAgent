//! The only bridge between a paired snapshot page and an adopted WSGI
//! service. Each scenario owns one private process tree with a framed pipe.
mod evidence;
mod protocol;

use crate::{
    Error, Result, Scenario,
    execution::{Entry, Job},
    scenario::Service,
};
use evidence::{Capture, Witness};
use protocol::{Reply, Request};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    time::Duration,
};
use tokio::sync::{Mutex as Queue, Semaphore};
use zeekagent_sandbox::{AuthorizedService, BrowserService, StdioSession};
use zeekagent_security::AuthorizedAction;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Version {
    handoff_id: String,
    producer_task_id: String,
    publication_id: String,
    publication_version: u64,
    digest: String,
    path: String,
}

#[derive(Serialize, Deserialize)]
struct Source {
    #[serde(flatten)]
    file: Version,
    receipt_id: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    upstream: Vec<Version>,
}

pub(super) struct Prepared {
    pub command: BrowserService,
    pub source: Value,
}

pub(super) fn validate(scenario: &Scenario, source: &Value, digest: &str) -> Result<()> {
    let declared = scenario.service().ok_or(Error::Invalid)?;
    let parsed: Source = serde_json::from_value(source.clone()).map_err(|_| Error::Invalid)?;
    if parsed.file.handoff_id != declared.handoff_id
        || parsed.file.digest != digest
        || parsed.receipt_id.is_empty()
        || parsed.file.publication_version == 0
        || parsed.file.producer_task_id.is_empty()
        || parsed.file.publication_id.is_empty()
        || !parsed.file.path.ends_with(".py")
        || serde_json::to_value(parsed).map_err(|_| Error::Invalid)? != *source
    {
        return Err(Error::Denied);
    }
    Ok(())
}

struct State {
    pipe: Option<StdioSession>,
    port: Option<u16>,
    seen: BTreeSet<String>,
}

pub(super) struct Application {
    pub grant: Arc<AuthorizedService>,
    source: Value,
    mount: Service,
    trace: Mutex<Witness>,
    state: Queue<State>,
    requests: Semaphore,
    step: AtomicUsize,
    closed: Arc<AtomicBool>,
}

impl Application {
    pub fn bind(program: Prepared, scenario: &Scenario, grant: AuthorizedAction) -> Result<Self> {
        let reserved = program.command.bind(grant).map_err(|_| Error::Denied)?;
        Ok(Self {
            grant: Arc::new(reserved),
            source: program.source,
            mount: scenario.service().ok_or(Error::Invalid)?.clone(),
            trace: Mutex::new(Witness::new(scenario)),
            state: Queue::new(State {
                pipe: None,
                port: None,
                seen: BTreeSet::new(),
            }),
            requests: Semaphore::new(16),
            step: AtomicUsize::new(usize::MAX),
            closed: Arc::new(AtomicBool::new(false)),
        })
    }

    pub fn revoke(&self) {
        self.closed.store(true, Ordering::Release);
        self.requests.close();
        if let Ok(mut state) = self.state.try_lock()
            && let Some(session) = &mut state.pipe
        {
            let _ = session.terminate();
        }
    }

    pub async fn open(&self, job: &Job) -> Result<()> {
        let mut state = self.state.lock().await;
        job.current().await?;
        self.live()?;
        let grant = self.grant.clone();
        let journal = job.journal.clone();
        let id = job.id.clone();
        let runtime = tokio::runtime::Handle::current();
        let closed = self.closed.clone();
        let pipe = tokio::task::spawn_blocking(move || {
            grant.open(
                |record| {
                    runtime.block_on(journal.persist(Entry::Checkpoint {
                        execution_id: id.clone(),
                        checkpoint: json!({"application_launch":record}),
                    }))
                },
                || {
                    let authority = runtime.block_on(journal.authority())?;
                    if closed.load(Ordering::Acquire) {
                        return Err(std::io::ErrorKind::Interrupted.into());
                    }
                    Ok(authority)
                },
            )
        })
        .await
        .map_err(|_| Error::Unknown)?
        .map_err(|_| Error::Unknown)?;
        self.live()?;
        job.current().await?;
        state.pipe = Some(pipe);
        Ok(())
    }

    fn live(&self) -> Result<()> {
        if self.closed.load(Ordering::Acquire) {
            Err(Error::Denied)
        } else {
            Ok(())
        }
    }

    pub fn intent(&self, step: usize) {
        self.step.store(step, Ordering::Release);
    }

    pub fn entered(&self, bytes: &[u8]) -> Result<()> {
        self.trace.lock().map_err(|_| Error::Unknown)?.enter(bytes);
        Ok(())
    }

    pub fn assertion(
        &self,
        scenario: &Scenario,
        index: usize,
        success: bool,
    ) -> Result<Option<&'static str>> {
        Ok(self
            .trace
            .lock()
            .map_err(|_| Error::Unknown)?
            .assertion(scenario, index, success))
    }

    /// A connection loss after sending a frame must retire this pipe. Never
    /// consume a delayed response in the context of a different HTTP request.
    pub async fn exchange(&self, job: &Job, body: Value) -> Result<Value> {
        self.live()?;
        let _slot = self.requests.try_acquire().map_err(|_| Error::Busy)?;
        let (request, bytes) = Request::parse(body, &self.mount.mount)?;
        let mut state = self.state.lock().await;
        job.current().await?;
        self.live()?;
        let started = self.step.load(Ordering::Acquire);
        if started == usize::MAX
            || state.port.is_some_and(|p| p != request.port)
            || state.seen.len() >= 512
            || !state.seen.insert(request.id.clone())
        {
            return Err(Error::Conflict);
        }
        state.port = Some(request.port);
        let n = state.seen.len() as u64;
        // Move the session out during the exchange. Dropping this future
        // drops the private job, so cancellation cannot leak or replay work.
        let mut pipe = state.pipe.take().ok_or(Error::Denied)?;
        pipe.send(request.encode(n)?).map_err(|_| Error::Unknown)?;
        let raw = tokio::time::timeout(Duration::from_secs(10), async {
            loop {
                self.live()?;
                if let Some(value) = pipe.poll().map_err(|_| Error::Unknown)? {
                    return Ok(value);
                }
                tokio::time::sleep(Duration::from_millis(2)).await;
            }
        })
        .await
        .map_err(|_| Error::Unknown)??;
        let (response, result) = Reply::parse(&raw, &request, n, &self.mount.mount)?;
        job.current().await?;
        self.live()?;
        let settled = self.step.load(Ordering::Acquire);
        self.trace
            .lock()
            .map_err(|_| Error::Unknown)?
            .observe(Capture {
                request: &request,
                reply: &response,
                body: &bytes,
                response: &result,
                started,
                settled,
            });
        state.pipe = Some(pipe);
        Ok(response.public())
    }

    pub async fn finish(&self) -> Result<Value> {
        self.closed.store(true, Ordering::Release);
        self.requests.close();
        let mut state = self.state.lock().await;
        if let Some(mut pipe) = state.pipe.take() {
            pipe.terminate().map_err(|_| Error::Unknown)?;
            tokio::time::timeout(Duration::from_secs(2), async {
                while !pipe.stopped().map_err(|_| Error::Unknown)? {
                    tokio::time::sleep(Duration::from_millis(10)).await;
                }
                Ok::<(), Error>(())
            })
            .await
            .map_err(|_| Error::Unknown)??;
        } else if self.step.load(Ordering::Acquire) != usize::MAX {
            return Err(Error::Unknown);
        }
        Ok(self
            .trace
            .lock()
            .map_err(|_| Error::Unknown)?
            .receipt(&self.mount, &self.source))
    }
}
