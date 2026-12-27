use std::collections::{BTreeMap, VecDeque};
use std::sync::{Arc, Mutex, MutexGuard};

use serde_json::{Value, json};
use subtle::ConstantTimeEq;
use tokio::sync::mpsc;
use zeroize::Zeroizing;

use super::execution::Job;
use super::receipts::{Completed, Frame};
use crate::{Capability, Error, Result, assets::is_hex};

const CAPACITY: usize = 128;

pub(crate) fn nonce() -> Result<String> {
    let mut raw = [0; 24];
    getrandom::fill(&mut raw).map_err(|_| Error::Unavailable)?;
    Ok(hex::encode(raw))
}

fn matches(epoch: &str, expected: &str) -> bool {
    is_hex(epoch, 48) && bool::from(epoch.as_bytes().ct_eq(expected.as_bytes()))
}

struct Connection {
    epoch: String,
    renewed_from: String,
    sender: mpsc::Sender<Value>,
    stream: Option<mpsc::Receiver<Value>>,
    completed: VecDeque<Completed>,
    jobs: BTreeMap<String, Arc<Job>>,
}

impl Connection {
    fn new(renewed_from: String) -> Result<Self> {
        let (sender, stream) = mpsc::channel(CAPACITY);
        Ok(Self {
            epoch: nonce()?,
            renewed_from,
            sender,
            stream: Some(stream),
            completed: VecDeque::new(),
            jobs: BTreeMap::new(),
        })
    }

    fn live(&self) -> bool {
        self.stream.is_none() && !self.sender.is_closed()
    }
}

impl Drop for Connection {
    fn drop(&mut self) {
        for (_, job) in std::mem::take(&mut self.jobs) {
            job.revoke();
        }
    }
}

struct State {
    key: Option<Zeroizing<[u8; 32]>>,
    capability: Option<Capability>,
    last: String,
    connection: Option<Connection>,
}

impl State {
    fn connection(&mut self, epoch: &str) -> Result<&mut Connection> {
        self.connection
            .as_mut()
            .filter(|c| matches(epoch, &c.epoch))
            .ok_or(Error::Denied)
    }

    fn activate(&mut self, connection: Connection) -> String {
        self.last = connection.epoch.clone();
        self.connection = Some(connection);
        self.last.clone()
    }
}

/// One service lifetime. Browser control is never enabled for an unpaired server.
#[derive(Clone)]
pub struct Host(Arc<Mutex<State>>);

impl Host {
    pub fn new(key: Option<[u8; 32]>) -> Self {
        Self(Arc::new(Mutex::new(State {
            key: key.map(Zeroizing::new),
            capability: None,
            last: String::new(),
            connection: None,
        })))
    }

    fn state(&self) -> Result<MutexGuard<'_, State>> {
        self.0.lock().map_err(|_| Error::Unavailable)
    }

    /// The HTTP layer must first reject requests with an Origin or duplicate key.
    pub fn authenticate(&self, secret: &str) -> Result<Control> {
        let state = self.state()?;
        let key = state.key.as_deref().ok_or(Error::Pairing)?;
        let mut supplied = Zeroizing::new([0; 32]);
        if !is_hex(secret, 64)
            || hex::decode_to_slice(secret, &mut *supplied).is_err()
            || !bool::from(key.ct_eq(&*supplied))
        {
            return Err(Error::Pairing);
        }
        Ok(Control(self.clone()))
    }

    pub fn shutdown(&self) {
        let mut state = self.0.lock().unwrap_or_else(|err| err.into_inner());
        state.key = None;
        state.last.clear();
        state.capability = None;
        state.connection = None;
    }

    pub fn available(&self) -> Result<String> {
        self.provider().map(|(_, c)| c.fingerprint())
    }

    pub(crate) fn provider(&self) -> Result<(String, Capability)> {
        let state = self.state()?;
        let current = state
            .connection
            .as_ref()
            .filter(|c| c.live())
            .ok_or(Error::Unavailable)?;
        Ok((
            current.epoch.clone(),
            state.capability.clone().ok_or(Error::Unavailable)?,
        ))
    }

    pub(crate) fn dispatch(&self, epoch: &str, job: Arc<Job>) -> Result<()> {
        let mut state = self.state()?;
        let current = state.connection(epoch)?;
        if !current.live()
            || current.jobs.len() >= CAPACITY
            || current.jobs.contains_key(&job.id)
            || current.completed.iter().any(|r| r.id == job.id)
        {
            return Err(Error::Unavailable);
        }
        // A WebKit worker inherits the pairing lifetime and capacity, never
        // its transport. No desktop request may claim or feed that worker.
        if !job.scenario.is_webkit() {
            current
                .sender
                .try_send(job.announcement())
                .map_err(|_| Error::Unavailable)?;
        }
        current.jobs.insert(job.id.clone(), job);
        Ok(())
    }

    pub(crate) fn retire(&self, epoch: &str, job: &Job, terminal: Option<Completed>) {
        job.revoke();
        let Ok(mut state) = self.state() else {
            return;
        };
        let Ok(current) = state.connection(epoch) else {
            return;
        };
        if current.jobs.remove(&job.id).is_none() || job.scenario.is_webkit() {
            return;
        }
        if let Some(ack) = terminal {
            current.completed.push_back(ack);
            if current.completed.len() > CAPACITY {
                current.completed.pop_front();
            }
        }
        let close = json!({"kind":"close","execution_id":job.id});
        if current.sender.try_send(close).is_err() {
            // A lost close would leave a live page. Revoke every job and end this stream.
            state.connection = None;
        }
    }
}

/// Constructed only after verifying a single request's in-memory desktop key.
pub struct Control(Host);

impl Control {
    pub fn register(&self, value: Value) -> Result<String> {
        let capability = Capability::parse(value)?;
        let mut state = self.0.state()?;
        if state.key.is_none() {
            return Err(Error::Pairing);
        }
        if state
            .connection
            .as_ref()
            .is_some_and(|c| !c.jobs.is_empty())
        {
            return Err(Error::Conflict);
        }
        let connection = Connection::new(String::new())?;
        state.capability = Some(capability);
        Ok(state.activate(connection))
    }

    pub fn reconnect(&self, previous: &str) -> Result<String> {
        let mut state = self.0.state()?;
        if let Some(current) = &state.connection
            && matches(previous, &current.renewed_from)
        {
            // A lost registration reply may be fetched until reader admission.
            return Ok(current.epoch.clone());
        }
        if !matches(previous, &state.last) {
            return Err(Error::Denied);
        }
        Ok(state.activate(Connection::new(previous.into())?))
    }

    pub fn events(&self, epoch: &str) -> Result<Events> {
        let mut state = self.0.state()?;
        let current = state.connection(epoch)?;
        let input = current.stream.take().ok_or(Error::Conflict)?;
        current.renewed_from.clear();
        Ok(Events {
            host: self.0.clone(),
            epoch: epoch.into(),
            input,
        })
    }

    fn job(&self, epoch: &str, id: &str) -> Result<Arc<Job>> {
        self.0
            .state()?
            .connection(epoch)?
            .jobs
            .get(id)
            .filter(|job| !job.scenario.is_webkit())
            .cloned()
            .ok_or(Error::Denied)
    }

    pub async fn claim(&self, epoch: &str, id: &str, attempt: &str) -> Result<Value> {
        self.job(epoch, id)?.claim(attempt).await
    }

    pub async fn claim_failure(&self, epoch: &str, id: &str, attempt: &str) -> Result<Value> {
        self.job(epoch, id)?.decline(attempt).await
    }

    pub async fn resource(&self, epoch: &str, id: &str, path: &str) -> Result<Vec<u8>> {
        self.job(epoch, id)?.resource(path).await
    }

    #[cfg(windows)]
    pub async fn application(&self, epoch: &str, id: &str, data: Value) -> Result<Value> {
        self.job(epoch, id)?.exchange(data).await
    }

    pub async fn report(&self, epoch: &str, id: &str, data: Value) -> Result<Value> {
        let frame = Frame::new(data)?;
        let job = {
            let mut state = self.0.state()?;
            let current = state.connection(epoch)?;
            if let Some(saved) = current.completed.iter().find(|c| c.id == id) {
                return saved.retry(&frame);
            }
            current
                .jobs
                .get(id)
                .filter(|job| !job.scenario.is_webkit())
                .cloned()
                .ok_or(Error::Denied)?
        };
        job.submit(frame).await
    }
}

/// The one event stream owns this epoch. Even a cancelled HTTP response that
/// was never polled must revoke it, so the guard lives in the stream itself.
pub struct Events {
    host: Host,
    epoch: String,
    input: mpsc::Receiver<Value>,
}

impl Events {
    pub async fn recv(&mut self) -> Option<Value> {
        let event = self.input.recv().await?;
        let mut state = self.host.state().ok()?;
        state.connection(&self.epoch).ok()?;
        Some(event)
    }
}

impl Drop for Events {
    fn drop(&mut self) {
        if let Ok(mut state) = self.host.state()
            && state.connection(&self.epoch).is_ok()
        {
            state.connection = None;
        }
    }
}
