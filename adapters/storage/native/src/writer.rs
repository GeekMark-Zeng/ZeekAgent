use std::{
    collections::VecDeque,
    path::{Path, PathBuf},
    thread,
    time::{Duration, Instant},
};

use rusqlite::{Connection, OpenFlags, Transaction, TransactionBehavior};
use std::sync::{Arc, OnceLock};
use thiserror::Error;
use tokio::sync::{mpsc, oneshot, watch};

/// A successful return means that SQLite confirmed the commit, even if the
/// original requester has already disconnected. An unknown commit must be
/// reconciled using the business idempotency key before attempting it again.
#[derive(Debug, Error)]
pub enum DatabaseError {
    #[error("storage is not accepting new writes")]
    Closed,
    #[error("the writer stopped with an outstanding request")]
    UnknownOutcome,
    #[error("could not start the database worker")]
    Worker(#[from] std::io::Error),
    #[error("the database rejected an operation")]
    Sql(#[from] rusqlite::Error),
    #[error("storage requires a bounded positive queue and WAL support")]
    Unsupported,
    #[error("the write did not reach a confirmed commit")]
    Unconfirmed(#[source] rusqlite::Error),
}

#[derive(Debug)]
pub struct Timings {
    /// Includes backpressure before the bounded queue admits the job.
    pub queued: Duration,
    pub lock_wait: Duration,
    /// From a successful BEGIN IMMEDIATE through the commit response.
    pub held: Duration,
    pub commit: Duration,
}

#[derive(Debug)]
pub struct Committed<R> {
    pub value: R,
    pub timings: Timings,
}

type Job = Box<dyn FnOnce(&mut Connection, &watch::Sender<u64>) + Send>;

#[derive(Clone, Copy, Eq, PartialEq)]
pub enum Priority {
    Control,
    Ready,
    Normal,
}

struct Queued {
    priority: Priority,
    job: Job,
    space: tokio::sync::OwnedSemaphorePermit,
}

/// Preserve acceptance order within each class. Process at most three
/// dispatches in front of ordinary work. Control changes go first and have a
/// separate bounded burst so a busy controller cannot starve other callers.
#[derive(Default)]
struct Pending {
    normal: VecDeque<Queued>,
    controls: VecDeque<Queued>,
    ready: VecDeque<Queued>,
    controls_in_row: u8,
    ready_in_row: u8,
}

impl Pending {
    fn push(&mut self, entry: Queued) {
        match entry.priority {
            Priority::Normal => self.normal.push_back(entry),
            Priority::Ready => self.ready.push_back(entry),
            Priority::Control => self.controls.push_back(entry),
        }
    }

    fn next(&mut self, receiver: &mut mpsc::Receiver<Queued>) -> Option<Job> {
        if self.controls.is_empty() && self.ready.is_empty() && self.normal.is_empty() {
            self.push(receiver.blocking_recv()?);
        }
        while let Ok(request) = receiver.try_recv() {
            self.push(request);
        }
        let item = if !self.controls.is_empty()
            && (self.controls_in_row < 4 || self.ready.is_empty() && self.normal.is_empty())
        {
            self.controls_in_row = self.controls_in_row.saturating_add(1);
            self.controls.pop_front()
        } else {
            self.controls_in_row = 0;
            if !self.ready.is_empty() && (self.ready_in_row < 3 || self.normal.is_empty()) {
                self.ready_in_row = self.ready_in_row.saturating_add(1);
                self.ready.pop_front()
            } else {
                self.ready_in_row = 0;
                self.normal.pop_front()
            }
        }?;
        drop(item.space);
        Some(item.job)
    }
}

/// Never leak a watch borrow to a consumer. Retaining one across an await
/// would block the sole writer just after commit, before publishing its result.
pub struct CommitSignal(watch::Receiver<u64>);

impl CommitSignal {
    pub fn snapshot(&self) -> u64 {
        *self.0.borrow()
    }

    pub fn has_changed(&self) -> Result<bool, DatabaseError> {
        self.0.has_changed().map_err(|_| DatabaseError::Closed)
    }

    pub async fn changed(&mut self) -> Result<(), DatabaseError> {
        self.0.changed().await.map_err(|_| DatabaseError::Closed)
    }
}

/// One connection, owned and closed on its own thread. Hold the profile lock
/// until shutdown returns. Queue entries are trusted synchronous operations
/// from storage adapters. A queued write outlives its caller's cancellation.
pub struct Writer {
    measurements: OnceLock<Arc<crate::measurements::WriteSample>>,
    queue: mpsc::Sender<Queued>,
    capacity: Arc<tokio::sync::Semaphore>,
    changed: watch::Receiver<u64>,
    worker: thread::JoinHandle<Result<(), DatabaseError>>,
}

fn connect(path: &Path, busy: Duration) -> Result<Connection, DatabaseError> {
    let db = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_WRITE
            | OpenFlags::SQLITE_OPEN_CREATE
            | OpenFlags::SQLITE_OPEN_NOFOLLOW
            | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?;
    db.busy_timeout(busy)?;
    db.pragma_update(None, "foreign_keys", true)?;
    db.pragma_update(None, "trusted_schema", false)?;
    let journal: String = db.query_row("PRAGMA journal_mode=WAL", [], |row| row.get(0))?;
    if !journal.eq_ignore_ascii_case("wal") {
        return Err(DatabaseError::Unsupported);
    }
    db.pragma_update(None, "synchronous", "FULL")?;
    db.set_prepared_statement_cache_capacity(128);
    Ok(db)
}

impl Writer {
    pub async fn open(
        path: PathBuf,
        capacity: usize,
        busy: Duration,
    ) -> Result<Self, DatabaseError> {
        Self::open_owned(path, capacity, busy, ()).await
    }

    pub(crate) async fn open_owned(
        path: PathBuf,
        capacity: usize,
        busy: Duration,
        owner: impl Send + 'static,
    ) -> Result<Self, DatabaseError> {
        if capacity == 0
            || capacity > tokio::sync::Semaphore::MAX_PERMITS
            || busy.as_millis() > i32::MAX as u128
        {
            return Err(DatabaseError::Unsupported);
        }
        let (queue, mut incoming) = mpsc::channel::<Queued>(capacity);
        let (signals, changed) = watch::channel(0);
        let (started, ready) = oneshot::channel();
        let worker = thread::Builder::new()
            .name("zeekagent-sqlite".into())
            .spawn(move || {
                let _owner = owner;
                let mut db = match connect(&path, busy) {
                    Ok(db) => db,
                    Err(err) => {
                        let _ = started.send(Err(err));
                        return Ok(());
                    }
                };
                if started.send(Ok(())).is_ok() {
                    let mut pending = Pending::default();
                    while let Some(job) = pending.next(&mut incoming) {
                        job(&mut db, &signals);
                        if !db.is_autocommit() {
                            return Err(DatabaseError::UnknownOutcome);
                        }
                    }
                }
                db.close().map_err(|(_, err)| DatabaseError::Sql(err))
            })?;
        ready.await.map_err(|_| DatabaseError::Closed)??;
        Ok(Self {
            queue,
            capacity: Arc::new(tokio::sync::Semaphore::new(capacity)),
            measurements: Default::default(),
            changed,
            worker,
        })
    }

    /// A coalescing wake-up only. Consumers must read committed facts from
    /// their own cursor. This counter has no meaning across process restarts.
    pub fn subscribe(&self) -> CommitSignal {
        let mut current = self.changed.clone();
        current.mark_unchanged();
        CommitSignal(current)
    }

    pub(crate) fn samples(&self) -> Arc<crate::measurements::WriteSample> {
        self.measurements.get_or_init(Default::default).clone()
    }

    pub async fn transact<R, E, F>(&self, operation: F) -> Result<Committed<R>, E>
    where
        R: Send + 'static,
        E: From<DatabaseError> + Send + 'static,
        F: FnOnce(&Transaction<'_>) -> Result<R, E> + Send + 'static,
    {
        self.scheduled(Priority::Normal, operation).await
    }

    pub async fn scheduled<R, E, F>(
        &self,
        priority: Priority,
        operation: F,
    ) -> Result<Committed<R>, E>
    where
        R: Send + 'static,
        E: From<DatabaseError> + Send + 'static,
        F: FnOnce(&Transaction<'_>) -> Result<R, E> + Send + 'static,
    {
        let entered = Instant::now();
        // Retain a permit while in either the channel or a local deque.
        // A closed consumer drops all permits and response handles.
        let space = self
            .capacity
            .clone()
            .acquire_owned()
            .await
            .map_err(|_| DatabaseError::Closed)?;
        let samples = self.measurements.get().cloned();
        let (reply, result) = oneshot::channel();
        let request: Job = Box::new(move |db, signals| {
            let outcome = run(db, entered, operation);
            if let (Some(observer), Ok(entry)) = (samples, &outcome) {
                observer.push(&entry.timings);
            }
            if outcome.is_ok() {
                signals.send_modify(|n| *n = n.wrapping_add(1));
            }
            let _ = reply.send(outcome);
        });
        self.queue
            .send(Queued {
                priority,
                job: request,
                space,
            })
            .await
            .map_err(|_| DatabaseError::Closed)?;
        result.await.map_err(|_| DatabaseError::UnknownOutcome)?
    }

    pub async fn write<R, F>(&self, operation: F) -> Result<Committed<R>, DatabaseError>
    where
        R: Send + 'static,
        F: FnOnce(&Transaction<'_>) -> rusqlite::Result<R> + Send + 'static,
    {
        self.transact(move |tx| Ok(operation(tx)?)).await
    }

    /// Closing the last owner drains accepted requests and releases the
    /// connection before the surrounding service gives up directory ownership.
    pub async fn shutdown(self) -> Result<(), DatabaseError> {
        drop(self.queue);
        tokio::task::spawn_blocking(move || self.worker.join())
            .await
            .map_err(|_| DatabaseError::UnknownOutcome)?
            .map_err(|_| DatabaseError::UnknownOutcome)?
    }
}

fn run<R, E: From<DatabaseError>>(
    db: &mut Connection,
    entered: Instant,
    operation: impl FnOnce(&Transaction<'_>) -> Result<R, E>,
) -> Result<Committed<R>, E> {
    let before_lock = Instant::now();
    let tx = db
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(DatabaseError::Sql)?;
    let acquired = Instant::now();
    let value = match operation(&tx) {
        Ok(value) => value,
        Err(error) => {
            tx.rollback().map_err(DatabaseError::Unconfirmed)?;
            return Err(error);
        }
    };
    let before_commit = Instant::now();
    tx.commit().map_err(DatabaseError::Unconfirmed)?;
    let done = Instant::now();
    Ok(Committed {
        value,
        timings: Timings {
            queued: before_lock - entered,
            lock_wait: acquired - before_lock,
            held: done - acquired,
            commit: done - before_commit,
        },
    })
}
