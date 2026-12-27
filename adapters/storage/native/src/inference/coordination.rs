//! HyperAgent uses the same transport, request receipts and provider gate as
//! workspace agents. A plan is still untrusted until the host binds its quotations.
use super::*;
use crate::{Store, hyper};
use hyper::jobs::output::{self, Output};
use zeekagent_models::{
    Completion, Message, ModelRequest,
    client::{Cancellation, Client, ClientOptions, Continuation},
};

pub use crate::hyper::jobs::KINDS as COORDINATION_JOBS;

fn call(job: &JobLease, name: &str) -> Call {
    let mut req = Call::new(name);
    req.epoch = job.epoch.clone();
    req
}

// Each completed exchange retains its own usage. The job view sums the
// confirmed receipts exactly once, including responses fenced by a pause.
fn total_usage(db: &Connection, job: &JobLease) -> Result<Value> {
    let mut query=db.prepare_cached(
        "SELECT json_extract(snapshot_json,'$.result.usage') FROM zeek_operations
         WHERE job_id=? AND status='succeeded' AND json_extract(snapshot_json,'$.normalized_action.tool')='model_request'"
    )?;
    let mut rows = query.query([&job.job_id])?;
    let mut observations = vec![];
    while let Some(row) = rows.next()? {
        let mut value: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        value["cache_write_tokens"] = value["cache_creation_tokens"].take();
        observations.push(serde_json::from_value(value)?);
    }
    Ok(aggregate_usage(&observations))
}

struct Correction {
    original: Invocation,
    recipient: String,
    continuation: Option<Continuation>,
    document: Value,
}

enum Step {
    Done(Value),
    Correct(Box<(Invocation, ModelRequest, Correction)>),
}

pub async fn coordinate(store: Arc<Store>, task: JobLease, cancel: Cancellation) -> Result<Value> {
    let job = Arc::new(task);
    let scope = Scope::Job(job.clone());
    let original = job.clone();
    let admission = scope.clone();
    let setup = store
        .write(move |db| {
            let req = call(&original, "prepareCoordinator");
            execution::validate_job_lease(db, &req, &original)?;
            let (binding, request) = hyper::jobs::prepare(db, &req, &original)?;
            let key = match original.payload.get("restart_after") {
                Some(id) => format!("provider/reactivate/{}", id.as_str().ok_or_else(conflict)?),
                None => "provider/job".to_owned(),
            };
            let invocation =
                admission.register_keyed(db, &req, &binding, Purpose::Inference, &key)?;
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
                    if !unknown
                        && reason == "coordination_disabled"
                        && let Some(held) = execution::park_coordination(db, &req, &job, None)?
                    {
                        return Ok(held);
                    }
                    if unknown
                        || reason != "coordination_memory_changed"
                        || !hyper::jobs::refresh_plan(db, &req, &job)?
                    {
                        hyper::jobs::reject(db, &req, &job, reason)?;
                    }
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
    let mut pending = (inv, request, None);
    loop {
        match exchange(&store, &job, &binding, &cancel, pending).await? {
            Step::Done(result) => return Ok(result),
            Step::Correct(next) => {
                let (inv, request, correction) = *next;
                pending = (inv, request, Some(correction));
            }
        }
    }
}

async fn exchange(
    store: &Arc<Store>,
    job: &Arc<JobLease>,
    binding: &Binding,
    cancel: &Cancellation,
    (inv, mut request, correction): (Invocation, ModelRequest, Option<Correction>),
) -> Result<Step> {
    let scope = Scope::Job(job.clone());
    let receipts = correction
        .as_ref()
        .map_or_else(gate::Received::default, |prior| {
            gate::Received::correction(prior.original.clone(), prior.recipient.clone())
        });
    let provider = gate::Gate {
        store: store.clone(),
        scope: scope.clone(),
        binding: binding.clone(),
        purpose: Purpose::Inference,
        invocation: inv.clone(),
        pending: receipts.clone(),
    };
    let prior = correction
        .as_ref()
        .and_then(|p| p.continuation.as_ref())
        .into_iter()
        .collect::<Vec<_>>();
    let reply = match Client::open(binding.clone(), provider, ClientOptions::default()) {
        Ok(client) => client.generate(&inv, &request, &prior, None, cancel).await,
        Err(e) => Err(e),
    };
    let current = reply.is_err() || crate::configuration::refresh(store, None).await.is_ok();
    let (job, binding, cancel) = (job.clone(), binding.clone(), cancel.clone());
    store
        .write(move |db| {
            let req = call(&job, "settleCoordinator");
            match reply {
                Ok(out) => {
                    receipts.verify(db, &inv, std::slice::from_ref(&out.receipt))?;
                    let observed = &out.response.usage;
                    effects::settle(
                        db, &req, scope.owner(), &inv.operation_id, effects::Outcome::Succeeded,
                        json!({"response_digest":out.receipt.response_digest, "usage":usage(observed)}),
                    )?;
                    let confirmed = current && !cancel.cancelled()
                        && matches!(out.response.completion, Completion::Completed { .. })
                        && gate::authorized_at_delivery(db, &inv, &binding, Purpose::Inference)?;
                    if confirmed && let Some(held) =
                        execution::park_coordination(db, &req, &job, Some(&inv.operation_id))?
                    {
                        return Ok(Step::Done(held));
                    }
                    let decoded = if confirmed {
                        output::decode(db, &job, &request, &out.response, correction.as_ref().map(|c| &c.document))
                    } else {
                        Output::Rejected
                    };
                    match decoded {
                        Output::Document(text) => finish_reply(db, &req, &job, true, &text),
                        Output::Rejected => finish_reply(db, &req, &job, false, ""),
                        Output::MissingPlan(document) => {
                            // One real return call, one matching validation result, no fabricated turns.
                            let [call] = out.response.tool_calls() else {
                                return finish_reply(db, &req, &job, false, "").map(Step::Done);
                            };
                            let key = format!("provider/format/{}", inv.operation_id);
                            let Ok(next) = scope.register_keyed(db, &req, &binding, Purpose::Inference, &key) else {
                                return finish_reply(db, &req, &job, false, "").map(Step::Done);
                            };
                            request.messages.push(Message::Assistant {
                                text: out.response.text.clone(), calls: vec![call.clone()],
                            });
                            request.messages.push(Message::Tool {
                                call_id: call.call_id.clone(),
                                failed: true,
                                content: vec![concat!(
                                    "The delegated decision requires a plan. Return ConversationDecision ",
                                    "once, adding the missing plan and changing no other fields."
                                ).into()],
                            });
                            let follow_up = Correction {
                                original: inv, recipient: out.actual_model_ref,
                                continuation: out.continuation, document,
                            };
                            return Ok(Step::Correct(Box::new((next, request, follow_up))));
                        }
                    }.map(Step::Done)
                }
                Err(e) => {
                    receipts.flush(db, &inv)?;
                    let unknown = failure(db, &req, &scope, &inv, e.outcome)?;
                    if !unknown && e.outcome == Outcome::NotSent
                        && let Some(held) = execution::park_coordination(
                            db, &req, &job, correction.as_ref().map(|c| c.original.operation_id.as_str())
                        )?
                    {
                        return Ok(Step::Done(held));
                    }
                    let reason = if unknown { "operation_result_unknown" } else { jobs::conversation_reason(&e) };
                    hyper::jobs::reject(db, &req, &job, reason)?;
                    jobs::finish_failure(db, &req, &job, unknown, jobs::message(&e)).map(Step::Done)
                }
            }
        })
        .await
}

fn finish_reply(
    db: &Connection,
    req: &Call,
    job: &JobLease,
    confirmed: bool,
    text: &str,
) -> Result<Value> {
    let consumed = total_usage(db, job)?;
    let admitted = confirmed && execution::validate_job_lease(db, req, job).is_ok();
    let publication = if admitted {
        // Verify current bindings, sources and policy inside the transaction.
        // Rejection must not leave even the first assignment behind.
        db.execute_batch("SAVEPOINT coordinator_publication")?;
        let candidate = hyper::jobs::publish(db, req, job, text, consumed.clone());
        if candidate.is_err() {
            db.execute_batch("ROLLBACK TO coordinator_publication")?;
        }
        db.execute_batch("RELEASE coordinator_publication")?;
        candidate
    } else {
        Err(conflict())
    };
    let error = match publication {
        Ok(result) => return execution::complete_job(db, req, job, "succeeded", result, vec![]),
        Err(error) => error,
    };
    let reason = error.details["reason"]
        .as_str()
        .unwrap_or("coordination_response_invalid");
    let replaced = admitted
        && reason == "coordination_memory_changed"
        && hyper::jobs::refresh_plan(db, req, job)?;
    if !replaced {
        hyper::jobs::reject(db, req, job, reason)?;
    }
    let mut result = json!({
        "kind":job.kind, "model_ref":job.payload["model_ref"], "usage":consumed, "reason":reason
    });
    let ids: &[&str] = match job.kind.as_str() {
        "hyper_conversation" => &["turn_id"],
        "hyper_review" => &["objective_id", "review_id"],
        _ => &["objective_id", "input_revision"],
    };
    for key in ids {
        result[key] = job.payload[key].clone();
    }
    let diagnostic = json!({
        "code":"invalid_coordination_output", "severity":"error", "message":error.message,
        "details":{"reason":reason}
    });
    execution::complete_job(db, req, job, "failed", result, vec![diagnostic])
}
