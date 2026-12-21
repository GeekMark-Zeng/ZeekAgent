//! HyperAgent uses the same transport, request receipts and provider gate as
//! workspace agents. A plan is still untrusted until the host binds its quotations.
use super::*;
use crate::{Store, hyper};
use zeekagent_models::{
    Completion,
    client::{Cancellation, Client, ClientOptions},
};

pub use crate::hyper::jobs::KINDS as COORDINATION_JOBS;

fn call(job: &JobLease, name: &str) -> Call {
    let mut req = Call::new(name);
    req.epoch = job.epoch.clone();
    req
}

pub async fn coordinate(store: Arc<Store>, task: JobLease, cancel: Cancellation) -> Result<Value> {
    let job = Arc::new(task);
    let scope = Scope::Job(job.clone());
    let original = job.clone();
    let admission = scope.clone();
    let setup = store
        .write(move |db| {
            let req = call(&original, "prepareCoordinator");
            admission.verify(db, &req)?;
            let binding = hyper::jobs::binding(db, &original)?;
            let request = hyper::jobs::request(db, &original)?;
            let invocation = admission.register(db, &req, &binding, Purpose::Inference)?;
            Ok((binding, invocation, request))
        })
        .await;
    let (binding, inv, request) = match setup {
        Ok(selected) => selected,
        Err(error) => {
            return store
                .write(move |db| {
                    let req = call(&job, "rejectCoordinator");
                    let unknown =
                        crate::effects::ensure_settled(db, None, Some(&job.job_id)).is_err();
                    let reason = error.details["reason"]
                        .as_str()
                        .unwrap_or("coordination_unavailable");
                    hyper::jobs::reject(db, &req, &job, reason)?;
                    jobs::finish_failure(
                        db,
                        &req,
                        &job,
                        unknown,
                        "The accepted coordination settings are no longer valid.",
                    )
                })
                .await;
        }
    };
    let receipts = gate::Received::default();
    let provider = gate::Gate {
        store: store.clone(),
        scope: scope.clone(),
        binding: binding.clone(),
        purpose: Purpose::Inference,
        invocation: inv.clone(),
        pending: receipts.clone(),
    };
    let reply = match Client::open(binding.clone(), provider, ClientOptions::default()) {
        Ok(client) => client.generate(&inv, &request, &[], None, &cancel).await,
        Err(e) => Err(e),
    };
    let current = reply.is_err() || crate::configuration::refresh(&store, None).await.is_ok();
    store.write(move|db|{
        let req=call(&job,"settleCoordinator");
        match reply{
            Ok(out)=>{
                receipts.verify(db,&inv,std::slice::from_ref(&out.receipt))?;
                let consumed=usage(&out.response.usage);
                effects::settle(db,&req,scope.owner(),&inv.operation_id,effects::Outcome::Succeeded,
                   json!({"response_digest":out.receipt.response_digest,"usage":consumed}))?;
                let released=current && !cancel.cancelled() && matches!(out.response.completion,
                   Completion::Completed{ref tool_calls} if tool_calls.is_empty())
                   && gate::authorized_at_delivery(db,&inv,&binding,Purpose::Inference)?
                   && scope.verify(db,&req).is_ok();
                let body=if released{
                    // A rejected graph cannot leave a first assignment behind.
                    db.execute_batch("SAVEPOINT coordinator_publication")?;
                    let candidate=hyper::jobs::publish(db,&req,&job,&out.response.text,consumed.clone());
                    if candidate.is_ok(){db.execute_batch("RELEASE coordinator_publication")?;}
                    else{db.execute_batch("ROLLBACK TO coordinator_publication; RELEASE coordinator_publication")?;}
                    candidate
                }else{Err(conflict())};
                match body{
                    Ok(result)=>execution::complete_job(db,&req,&job,"succeeded",result,vec![]),
                    Err(error)=>{
                        let reason=error.details["reason"].as_str().unwrap_or("coordination_response_invalid");
                        hyper::jobs::reject(db,&req,&job,reason)?;
                        let mut result=json!({"kind":job.kind,"model_ref":job.payload["model_ref"],"usage":consumed,
                            "reason":reason});
                        let ids:&[&str]=match job.kind.as_str(){
                            "hyper_conversation"=>&["turn_id"],
                            "hyper_review"=>&["objective_id","review_id"],
                            _=>&["objective_id","input_revision"],
                        };
                        for key in ids{
                            result[key]=job.payload[key].clone();
                        }
                        execution::complete_job(db,&req,&job,"failed",result,vec![json!({
                            "code":"invalid_coordination_output","severity":"error","message":error.message,
                            "details":{"reason":reason}
                        })])
                    }
                }
            }
            Err(e)=>{
                receipts.flush(db,&inv)?;
                let unknown=failure(db,&req,&scope,&inv,e.outcome)?;
                hyper::jobs::reject(db,&req,&job,if unknown{"operation_result_unknown"}else{"model_failed"})?;
                jobs::finish_failure(db,&req,&job,unknown,jobs::message(&e))
            }
        }
    }).await
}
