//! Event-driven bounded local queues. The store owns durable claims. Capacity
//! bounds active work, not the number of retained or waiting conversations.
#![forbid(unsafe_code)]
use std::sync::Arc;
use tokio::sync::watch;
use tokio::task::JoinSet;

/// A cursor must preserve a change between checking the queue and waiting.
/// Multiple notifications may coalesce. The database is the source of truth.
pub trait Changes: Send {
    type Error: Send;
    fn changed(&mut self) -> impl Future<Output = Result<(), Self::Error>> + Send;
}

/// Claim at most 'free' items. Do not commit if the queue is empty.
/// Worker errors are fatal only if a durable disposition could not be recorded.
pub trait Queue: Send + Sync + 'static {
    type Work: Send + 'static;
    type Error: Send + 'static;
    type Cursor: Changes<Error = Self::Error>;
    fn capacity(&self) -> usize;
    fn subscribe(&self) -> Self::Cursor;
    fn claim(
        &self,
        free: usize,
    ) -> impl Future<Output = Result<Vec<Self::Work>, Self::Error>> + Send;
    fn execute(
        &self,
        work: Self::Work,
        stopping: watch::Receiver<bool>,
    ) -> impl Future<Output = Result<(), Self::Error>> + Send;
}

#[derive(Debug, PartialEq, Eq)]
pub enum Fault<E> {
    Store(E),
    WorkerLost,
    ExcessClaims,
}

async fn stopping(signal: &mut watch::Receiver<bool>) {
    let _ = signal.wait_for(|stop| *stop).await;
}

fn joined<E>(outcome: Result<Result<(), E>, tokio::task::JoinError>) -> Result<(), Fault<E>> {
    outcome
        .map_err(|_| Fault::WorkerLost)?
        .map_err(Fault::Store)
}

/// Drain workers on service shutdown. Do not abort a task at a file replacement,
/// a model admission transaction, or while it still owns a native process.
pub async fn drive<Q: Queue>(
    queue: Arc<Q>,
    mut shutdown: watch::Receiver<bool>,
) -> Result<(), Fault<Q::Error>> {
    let mut commits = queue.subscribe();
    let (stop, _) = watch::channel(false);
    let mut tasks = JoinSet::new();
    let mut outcome = loop {
        if *shutdown.borrow() || shutdown.has_changed().is_err() {
            break Ok(());
        }
        while let Some(done) = tasks.try_join_next() {
            if let Err(e) = joined(done) {
                stop.send_replace(true);
                while tasks.join_next().await.is_some() {}
                return Err(e);
            }
        }
        let free = queue.capacity().saturating_sub(tasks.len());
        if free > 0 {
            // Do not race shutdown with an in-flight claim transaction. If
            // stopping wins afterwards, the owner still receives the stop.
            let items = match queue.claim(free).await {
                Ok(items) if items.len() <= free => items,
                Ok(_) => break Err(Fault::ExcessClaims),
                Err(e) => break Err(Fault::Store(e)),
            };
            for item in items {
                let executor = queue.clone();
                let recv = stop.subscribe();
                tasks.spawn(async move { executor.execute(item, recv).await });
            }
        }
        tokio::select! {
            biased;
            _=stopping(&mut shutdown)=>break Ok(()),
            Some(done)=tasks.join_next(),if !tasks.is_empty()=>{
                if let Err(e)=joined(done){break Err(e);}
            },
            notice=commits.changed(), if tasks.len()<queue.capacity() || queue.capacity()==0=>{
                if let Err(e)=notice{break Err(Fault::Store(e))}
            }
        }
    };
    stop.send_replace(true);
    while let Some(done) = tasks.join_next().await {
        if let Err(e) = joined(done)
            && outcome.is_ok()
        {
            outcome = Err(e);
        }
    }
    outcome
}
