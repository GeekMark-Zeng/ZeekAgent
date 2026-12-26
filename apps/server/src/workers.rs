//! Trusted assembly for the local worker queues. No external operation is
//! admitted before startup recovery completes.
use std::sync::Arc;

use tokio::sync::{Semaphore, watch};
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
    models: Arc<Semaphore>,
    capacity: usize,
    changes: watch::Receiver<u64>,
    kinds: &'static [&'static str],
}

pub(crate) struct Signals(pub(crate) CommitSignal);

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
        let mut req = call(&self.store, "claimModelJob");
        let priority = if kinds.contains(&"working_copy") {
            zeekagent_storage::Priority::Ready
        } else {
            zeekagent_storage::Priority::Normal
        };
        self.store
            .schedule(priority, move |db| {
                req.now = zeekagent_storage::utc_now();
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
        if lease.kind == "working_copy"
            || (lease.kind == "fork" && lease.payload["working_copy_id"].is_string())
        {
            return super::copies::execute(self.store.clone(), lease, stop).await;
        }
        let cancel = Cancellation::new();
        let owner = lease.clone();
        let check = self.watch_job(owner, &mut stop);
        let work = async {
            if zeekagent_storage::conversations::JOB_KINDS.contains(&lease.kind.as_str()) {
                let req = call(&self.store, "runSessionJob");
                return zeekagent_storage::conversations::run_job(&self.store, req, lease, &cancel)
                    .await;
            }
            if lease.kind == "mcp_connection" {
                let req = call(&self.store, "runMcpConnection");
                return zeekagent_storage::configuration::mcp_job(&self.store, req, lease, &cancel)
                    .await;
            }
            if lease.kind == "installation" {
                return zeekagent_storage::configuration::installation_job(
                    self.store.clone(),
                    lease,
                    cancel.clone(),
                )
                .await
                .map(|_| ());
            }
            if zeekagent_storage::memory::JOB_KINDS.contains(&lease.kind.as_str()) {
                let _slot = if lease.kind == "index_rebuild"
                    && lease.payload["index_name"] == "memory_keyword"
                {
                    None
                } else {
                    Some(
                        self.models
                            .acquire()
                            .await
                            .map_err(|_| Error::unavailable())?,
                    )
                };
                return zeekagent_storage::memory::execute_job(
                    self.store.clone(),
                    lease,
                    cancel.clone(),
                )
                .await
                .map(|_| ());
            }
            let _slot = self
                .models
                .acquire()
                .await
                .map_err(|_| Error::unavailable())?;
            if inference::COORDINATION_JOBS.contains(&lease.kind.as_str()) {
                inference::coordinate(self.store.clone(), lease, cancel.clone())
                    .await
                    .map(|_| ())
            } else {
                Box::pin(inference::execute_job(
                    self.store.clone(),
                    lease,
                    cancel.clone(),
                ))
                .await
                .map(|_| ())
            }
        };
        tokio::pin!(work);
        tokio::select! {
            biased;
            _=check=>{cancel.cancel();work.await},
            result=&mut work=>result
        }
    }
}

impl Jobs {
    async fn watch_job(&self, owner: JobLease, shutdown: &mut watch::Receiver<bool>) {
        let mut changes = self.changes.clone();
        loop {
            changes.borrow_and_update();
            let req = call(&self.store, "checkJob");
            let lease = owner.clone();
            if *shutdown.borrow()
                || self
                    .store
                    .read(move |db| execution::validate_job_lease(db, &req, &lease))
                    .await
                    .is_err()
            {
                return;
            }
            tokio::select! {
                _=async{let _=shutdown.wait_for(|s|*s).await;}=>return,
                result=changes.changed()=>if result.is_err(){return;}
            }
        }
    }
}

fn failed(fault: Fault<Error>) -> Error {
    match fault {
        Fault::Store(e) => e,
        Fault::ExcessClaims | Fault::WorkerLost => Error::outstanding(),
    }
}

#[cfg(windows)]
async fn reclaim_commands(
    store: Arc<Store>,
    signal: Arc<tokio::sync::Notify>,
    mut close: watch::Receiver<bool>,
) -> std::result::Result<(), Fault<Error>> {
    use std::time::Duration;
    let client = zeekagent_containers::Engine::local();
    let worker = async {
        loop {
            // Scan at startup and when an engine loses a live command. Retry
            // only outstanding cleanup, without polling a healthy profile.
            let retry = !matches!(effects::isolation::reclaim(&store, &client).await, Ok(0));
            tokio::select! {
                _=signal.notified()=>{},
                _=tokio::time::sleep(Duration::from_secs(30)), if retry=>{},
            }
        }
    };
    tokio::select! {
        _=close.wait_for(|v|*v)=>Ok(()),
        _=worker=>Err(Fault::WorkerLost)
    }
}

pub async fn open(
    resources: Resources,
) -> Result<impl Future<Output = Result<()>> + Send + 'static> {
    let Resources {
        store,
        settings,
        shutdown,
        controls,
        browser,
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
    let models = Arc::new(Semaphore::new(capacity));
    zeekagent_storage::memory::install_model_limiter(&store, models.clone())?;
    let run_capacity = settings["limits"]["concurrent_runs"]
        .as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .filter(|n| *n > 0)
        .ok_or_else(Error::unavailable)?;
    let runs = super::runtime::Runs::new(
        store.clone(),
        models.clone(),
        run_capacity,
        controls.clone(),
        browser,
    )?;
    #[cfg(windows)]
    runs.install_mcp().await?;
    let mut queues = vec![Arc::new(Jobs {
        changes: controls.clone(),
        models: models.clone(),
        store: store.clone(),
        capacity,
        kinds: PROVIDER_JOBS,
    })];
    queues.push(Arc::new(Jobs {
        store: store.clone(),
        models: models.clone(),
        changes: controls.clone(),
        capacity,
        kinds: inference::COORDINATION_JOBS,
    }));
    queues.push(Arc::new(Jobs {
        store: store.clone(),
        models: models.clone(),
        changes: controls.clone(),
        capacity,
        kinds: zeekagent_storage::memory::JOB_KINDS,
    }));
    queues.push(Arc::new(Jobs {
        changes: controls.clone(),
        store: store.clone(),
        models: models.clone(),
        capacity: run_capacity,
        kinds: &["mcp_connection", "installation"],
    }));
    queues.push(Arc::new(Jobs {
        changes: controls.clone(),
        store: store.clone(),
        models: models.clone(),
        capacity: run_capacity,
        kinds: zeekagent_storage::conversations::JOB_KINDS,
    }));
    #[cfg(windows)]
    queues.push(Arc::new(Jobs {
        changes: controls.clone(),
        store: store.clone(),
        models,
        capacity: run_capacity,
        kinds: &["working_copy"],
    }));
    Ok(async move {
        let (stopping, _) = watch::channel(*shutdown.borrow());
        let mut services = tokio::task::JoinSet::new();
        #[cfg(windows)]
        services.spawn(reclaim_commands(
            store.clone(),
            runs.container_cleanup.clone(),
            stopping.subscribe(),
        ));
        let service = store.clone();
        let close = stopping.subscribe();
        services.spawn(async move {
            zeekagent_storage::hyper::drive(service, close)
                .await
                .map_err(Fault::Store)
        });
        let close = stopping.subscribe();
        services.spawn(async move {
            zeekagent_storage::configuration::watch_mcp(store, close)
                .await
                .map_err(Fault::Store)
        });
        services.spawn(drive(Arc::new(runs), stopping.subscribe()));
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
