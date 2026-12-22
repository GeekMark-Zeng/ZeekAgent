//! Memory jobs use the normal authority, per-exchange receipts and effect ledger.
//! A refused publication must not discard a completed provider receipt.
use super::*;
use crate::{
    Store, configuration,
    memory::{experience, jobs as work, semantic::Batch},
};
use zeekagent_models::{
    Completion, ModelRequest,
    client::{Cancellation, Client, ClientOptions},
};

enum Prepared {
    Index(Arc<Batch>, usize),
    Extract(ModelRequest),
}

pub(crate) async fn embed(
    store: Arc<Store>,
    batch: Batch,
    ordinal: usize,
    size: usize,
    cancel: &Cancellation,
) -> Result<()> {
    let job = batch.job.clone().ok_or_else(conflict)?;
    exchange(
        store,
        job,
        ordinal,
        Prepared::Index(Arc::new(batch), size),
        cancel,
    )
    .await
}

pub(crate) async fn extract(
    store: Arc<Store>,
    job: Arc<JobLease>,
    ordinal: usize,
    request: ModelRequest,
    cancel: &Cancellation,
) -> Result<()> {
    exchange(store, job, ordinal, Prepared::Extract(request), cancel).await
}

enum Delivery {
    Vectors(Arc<Batch>, usize, Vec<Vec<f64>>),
    Text(String),
    Refused,
}

impl Delivery {
    fn publish(self, db: &Connection, task: &JobLease, ordinal: usize, usage: Value) -> Result<()> {
        match self {
            Self::Vectors(batch, len, vectors) => {
                batch.persist(db, &vectors)?;
                work::record(
                    db,
                    task,
                    ordinal,
                    vectors.len(),
                    len.checked_sub(vectors.len()).ok_or_else(conflict)?,
                    usage,
                )
            }
            Self::Text(text) if task.kind == experience::KIND => {
                experience::prepare(db, task, ordinal, &text)
            }
            Self::Text(text) => crate::memory::extraction::prepare(db, task, ordinal, &text, usage),
            Self::Refused => Err(conflict()),
        }
    }
}

async fn exchange(
    store: Arc<Store>,
    job: Arc<JobLease>,
    ordinal: usize,
    workload: Prepared,
    cancel: &Cancellation,
) -> Result<()> {
    let (scope, purpose) = match &workload {
        Prepared::Index(batch, _) => (
            Scope::Embedding(job.clone(), batch.clone()),
            Purpose::Embedding,
        ),
        Prepared::Extract(_) => (Scope::Job(job.clone()), Purpose::Inference),
    };
    let admission = scope.clone();
    let task = job.clone();
    let (binding, inv) = store
        .write(move |db| {
            let req = work::request(&task);
            let binding = work::verify_binding(db, &task)?;
            let key = format!("memory/{}/{ordinal}", task.kind);
            let inv = admission.register_keyed(db, &req, &binding, purpose, &key)?;
            Ok((binding, inv))
        })
        .await?;
    let pending = gate::Received::default();
    let provider = gate::Gate {
        store: store.clone(),
        scope: scope.clone(),
        binding: binding.clone(),
        purpose,
        invocation: inv.clone(),
        pending: pending.clone(),
    };
    let timeout = job.payload["timeout_seconds"]
        .as_u64()
        .filter(|s| *s > 0)
        .map(std::time::Duration::from_secs);
    let mut options = ClientOptions::default();
    if let Some(timeout) = timeout {
        options.timeout = timeout
    }
    let result=match Client::open(binding.clone(),provider,options){
        Ok(client)=>match workload{
            Prepared::Index(batch,len)=>{
                client.embed(&inv,&batch.texts(),cancel).await.map(|out|(
                    out.receipt,out.usage,Delivery::Vectors(batch,len,out.vectors)
                ))
            }
            Prepared::Extract(request)=>client.generate(&inv,&request,&[],None,cancel).await.map(|out|{
                let delivery=if matches!(out.response.completion,Completion::Completed{ref tool_calls} if tool_calls.is_empty()){
                    Delivery::Text(out.response.text)
                }else{Delivery::Refused};
                (out.receipt,out.response.usage,delivery)
            }),
        },
        Err(e)=>Err(e),
    };
    let source = if job.kind == experience::KIND {
        job.payload["source_workspace"].as_str()
    } else {
        inv.workspace_id.as_deref()
    };
    let current = result.is_err() || configuration::refresh(&store, source).await.is_ok();
    let stop = cancel.clone();
    store
        .write(move |db| {
            let req = work::request(&job);
            match result {
                Ok((receipt, raw, delivery)) => {
                    pending.verify(db, &inv, std::slice::from_ref(&receipt))?;
                    let usage = usage(&raw);
                    effects::settle(
                        db,
                        &req,
                        scope.owner(),
                        &inv.operation_id,
                        effects::Outcome::Succeeded,
                        json!({"response_digest":receipt.response_digest,"usage":usage}),
                    )?;
                    // Keep metering a physical response even if authorization changed in flight.
                    // A null draft records a rejected response, never permission to call again.
                    if job.kind == experience::KIND
                        && let Err(error) = work::record(db, &job, ordinal, 0, 1, usage.clone())
                    {
                        return Ok(Err(error));
                    }
                    if !current
                        || stop.cancelled()
                        || scope.verify(db, &req).is_err()
                        || !gate::authorized_at_delivery(db, &inv, &binding, purpose)
                            .unwrap_or(false)
                    {
                        return Ok(Err(conflict()));
                    }
                    db.execute_batch("SAVEPOINT memory_publish")?;
                    let result = delivery.publish(db, &job, ordinal, usage);
                    if result.is_err() {
                        db.execute_batch("ROLLBACK TO memory_publish")?;
                    }
                    db.execute_batch("RELEASE memory_publish")?;
                    Ok(result)
                }
                Err(e) => {
                    pending.flush(db, &inv)?;
                    let outstanding = failure(db, &req, &scope, &inv, e.outcome)?;
                    Ok(Err(if outstanding {
                        Error::outstanding()
                    } else {
                        conflict()
                    }))
                }
            }
        })
        .await?
}
