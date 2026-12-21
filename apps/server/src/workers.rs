//! Trusted assembly for the local worker queues. No external operation is
//! admitted before startup recovery completes.
use std::sync::Arc;

use tokio::sync::watch;
use zeekagent_api::Resources;
use zeekagent_models::client::Cancellation;
use zeekagent_scheduler::{Changes, Fault, Queue, drive};
use zeekagent_storage::{
    Call, CommitSignal, Error, Result, Store, effects,
    execution::{self, JobLease},
    inference::{self, PROVIDER_JOBS},
};

struct Jobs {
    store: Arc<Store>,
    capacity: usize,
    kinds: &'static [&'static str],
}

struct Signals(CommitSignal);

impl Changes for Signals {
    type Error = Error;
    async fn changed(&mut self) -> Result<()> {
        Ok(self.0.changed().await?)
    }
}

pub(crate) fn call(store: &Store, operation: &str) -> Call {
    let mut req = Call::new(operation);
    req.epoch = store.epoch().into();
    req
}

impl Queue for Jobs {
    type Work = JobLease;
    type Error = Error;
    type Cursor = Signals;
    fn capacity(&self) -> usize {
        self.capacity
    }
    fn subscribe(&self) -> Signals {
        Signals(self.store.subscribe())
    }
    async fn claim(&self, free: usize) -> Result<Vec<JobLease>> {
        let kinds = self.kinds;
        if !self
            .store
            .read(move |db| execution::job_ready(db, kinds))
            .await?
        {
            return Ok(Vec::new());
        }
        let req = call(&self.store, "claimModelJob");
        self.store
            .write(move |db| {
                let mut tasks = Vec::new();
                for _ in 0..free {
                    let Some(lease) = execution::claim_job(db, &req, kinds[0], kinds)? else {
                        break;
                    };
                    tasks.push(lease);
                }
                Ok(tasks)
            })
            .await
    }
    async fn execute(&self, lease: JobLease, mut stop: watch::Receiver<bool>) -> Result<()> {
        #[cfg(windows)]
        if lease.kind == "working_copy" {
            return super::copies::execute(self.store.clone(), lease, stop).await;
        }
        let cancel = Cancellation::new();
        let work = inference::execute_job(self.store.clone(), lease, cancel.clone());
        tokio::pin!(work);
        let result = tokio::select! {
            biased;
            _=async {let _=stop.wait_for(|value|*value).await;}=>{cancel.cancel();work.await},
            result=&mut work=>result
        };
        result.map(|_| ())
    }
}

fn failed(fault: Fault<Error>) -> Error {
    match fault {
        Fault::Store(e) => e,
        Fault::ExcessClaims | Fault::WorkerLost => Error::outstanding(),
    }
}

pub async fn open(
    resources: Resources,
) -> Result<impl Future<Output = Result<()>> + Send + 'static> {
    let Resources {
        store,
        settings,
        shutdown,
        ..
    } = resources;
    let req = call(&store, "recoverService");
    store
        .write(move |db| {
            effects::recover(db, &req)?;
            execution::recover_jobs(db, &req)?;
            execution::recover(db, &req)?;
            Ok(())
        })
        .await?;
    let capacity = settings["limits"]["concurrent_model_requests"]
        .as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .ok_or_else(Error::unavailable)?;
    let mut queues = vec![Arc::new(Jobs {
        store: store.clone(),
        capacity,
        kinds: PROVIDER_JOBS,
    })];
    #[cfg(windows)]
    queues.push(Arc::new(Jobs {
        store: store.clone(),
        capacity: settings["limits"]["concurrent_runs"]
            .as_u64()
            .and_then(|v| v.try_into().ok())
            .ok_or_else(Error::unavailable)?,
        kinds: &["working_copy"],
    }));
    Ok(async move {
        let (stopping, _) = watch::channel(*shutdown.borrow());
        let mut services = tokio::task::JoinSet::new();
        for q in queues {
            services.spawn(drive(q, stopping.subscribe()));
        }
        let mut shutdown = shutdown;
        let mut result = Ok(());
        tokio::select! {
            _=shutdown.wait_for(|stop|*stop)=>{},
            task=services.join_next()=>{
                result=match task{
                    Some(Ok(Err(fault)))=>Err(failed(fault)),
                    _=>Err(Error::outstanding()),
                }
            },
        }
        stopping.send_replace(true);
        while let Some(done) = services.join_next().await {
            if let Err(e) = done
                .map_err(|_| Error::outstanding())
                .and_then(|r| r.map_err(failed))
                && result.is_ok()
            {
                result = Err(e);
            }
        }
        result
    })
}
