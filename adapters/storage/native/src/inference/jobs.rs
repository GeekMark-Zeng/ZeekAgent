use super::*;
use crate::Store;
use std::time::Duration;
use zeekagent_models::client::{Cancellation, Client, ClientOptions, Failure, RequestError};

pub const PROVIDER_JOBS: &[&str] = &[
    "provider_test",
    "model_discovery",
    "session_title",
    "workflow_conversion",
];

pub(super) fn finish_failure(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    unknown: bool,
    reason: &str,
) -> Result<Value> {
    let (status, code) = if unknown {
        ("recovery_required", "operation_result_unknown")
    } else {
        ("failed", "model_failed")
    };
    execution::complete_job(
        db,
        req,
        lease,
        status,
        Value::Null,
        vec![json!({
            "severity":"error","code":code,"message":reason,"details":{}
        })],
    )
}

fn setup(
    db: &Connection,
    req: &Call,
    scope: &Scope,
    lease: &JobLease,
) -> Result<(Binding, Purpose, Invocation)> {
    scope.verify(db, req)?;
    let target = providers::load_job_binding(db, &lease.payload)?;
    let purpose = match (lease.kind.as_str(), lease.payload["test_kind"].as_str()) {
        ("provider_test", Some("chat")) => Purpose::Inference,
        ("provider_test", Some("embedding")) => Purpose::Embedding,
        ("model_discovery", None) => Purpose::Discovery,
        _ => return Err(conflict()),
    };
    let invocation = scope.register(db, req, &target, purpose)?;
    Ok((target, purpose, invocation))
}

struct ResultSet {
    receipts: Vec<Receipt>,
    result: Value,
}

fn discovery_diagnostics(models: &[Value]) -> Vec<Value> {
    let fields = [
        "context_window_tokens",
        "max_output_tokens",
        "vision",
        "tool_calling",
        "structured_output",
    ];
    let unknown = models
        .iter()
        .filter(|model| fields.iter().any(|key| model[*key].is_null()))
        .count();
    if unknown == 0 {
        return Vec::new();
    }
    vec![json!({
        "code":"model_capabilities_incomplete","severity":"info","details":{"model_count":unknown},
        "message":"Create explicit execution profiles for discovered models with unknown capabilities."
    })]
}

async fn request(
    gate: gate::Gate,
    cancel: &Cancellation,
    timeout: Duration,
) -> std::result::Result<ResultSet, RequestError> {
    let purpose = gate.purpose;
    let invocation = gate.invocation.clone();
    let provider = gate.binding.source().id.clone();
    let client = Client::open(
        gate.binding.clone(),
        gate,
        ClientOptions {
            timeout,
            ..Default::default()
        },
    )?;
    if purpose == Purpose::Discovery {
        let listing = client.discover(&invocation, cancel).await?;
        Ok(ResultSet {
            receipts: listing.receipts,
            result: json!({"kind":"model_discovery","provider_id":provider,
            "models":listing.models,"diagnostics":discovery_diagnostics(&listing.models)}),
        })
    } else {
        let embedding = purpose == Purpose::Embedding;
        let probe = client.test(&invocation, embedding, cancel).await?;
        Ok(ResultSet {
            receipts: probe.receipts,
            result: json!({"kind":"provider_test","provider_id":provider,
            "test_kind":if embedding{"embedding"}else{"chat"},"valid":probe.valid,
            "usage":usage(&probe.usage),"diagnostics":probe.diagnostics}),
        })
    }
}

pub(super) fn conversation_reason(error: &RequestError) -> &'static str {
    if error.outcome == Outcome::Unknown {
        return "operation_result_unknown";
    }
    match error.reason {
        Failure::SchemaRejected => "model_schema_rejected",
        Failure::ParameterRejected => "model_parameter_rejected",
        Failure::Http(401) => "model_authentication_failed",
        Failure::Http(403) => "model_permission_denied",
        Failure::Http(404) => "model_not_found",
        Failure::Http(429) => "model_rate_limited",
        Failure::Http(400..=499) => "model_request_rejected",
        Failure::Http(500..=599) => "model_service_unavailable",
        Failure::Timeout => "model_timeout",
        Failure::Network | Failure::DiscoveryConnection => "model_connection_failed",
        Failure::Config(_) => "model_not_configured",
        Failure::Protocol(_) | Failure::InvalidResponse => "model_response_invalid",
        _ => "model_failed",
    }
}

pub(super) fn message(error: &RequestError) -> &'static str {
    match error.reason {
        _ if error.outcome == Outcome::Unknown => {
            "Model request outcome unknown. Reconcile it before retrying."
        }
        Failure::Authority(zeekagent_models::client::Denied::ProxyUnavailable) => {
            "Check the service proxy and bypass settings. No valid route is available."
        }
        Failure::DiscoveryConnection => {
            "Could not connect to the model provider. Check the endpoint and network settings."
        }
        Failure::SchemaRejected => "The provider rejected the requested response format.",
        Failure::ParameterRejected => "The provider rejected an output or reasoning option.",
        Failure::Http(400 | 422) => "The provider rejected the request parameters.",
        Failure::Http(401 | 403) => "The provider rejected this credential or model permission.",
        Failure::Http(429) => "The provider is rate limiting this request.",
        Failure::Http(404) => "The configured endpoint or model was not found.",
        Failure::Authority(_) => {
            "The current provider, credential or scope does not authorize this request."
        }
        Failure::Config(_) => "The provider configuration cannot perform this operation.",
        Failure::Cancelled => "The operation was cancelled.",
        Failure::Protocol(_) | Failure::InvalidResponse => {
            "The model response did not satisfy the provider protocol."
        }
        _ => "The model operation failed.",
    }
}

/// The result, discovery list and job become visible together, after the last lease check.
pub async fn execute_job(
    store: Arc<Store>,
    lease: JobLease,
    cancel: Cancellation,
) -> Result<Value> {
    if !PROVIDER_JOBS.contains(&lease.kind.as_str()) {
        return Err(conflict());
    }
    if lease.kind == "session_title" {
        return super::title::execute(store, lease, cancel).await;
    }
    if lease.kind == "workflow_conversion" {
        return super::workflow::execute(store, lease, cancel).await;
    }
    let lease = Arc::new(lease);
    let scope = Scope::Job(lease.clone());
    let job = lease.clone();
    let initial = scope.clone();
    let prepared = store
        .write(move |db| {
            let mut req = Call::new("prepareModelJob");
            req.epoch = job.epoch.clone();
            setup(db, &req, &initial, &job)
        })
        .await;
    let (binding, purpose, inv) = match prepared {
        Ok(v) => v,
        Err(e) if e.status < 500 => {
            return store
                .write(move |db| {
                    let mut req = Call::new("rejectModelJob");
                    req.epoch = lease.epoch.clone();
                    finish_failure(
                        db,
                        &req,
                        &lease,
                        false,
                        "The requested model is no longer available in this scope.",
                    )
                })
                .await;
        }
        Err(e) => return Err(e),
    };
    let pending = gate::Received::default();
    let gate = gate::Gate {
        pending: pending.clone(),
        store: store.clone(),
        scope: scope.clone(),
        binding: binding.clone(),
        purpose,
        invocation: inv.clone(),
    };
    let seconds = lease.payload["timeout_seconds"]
        .as_u64()
        .filter(|v| *v > 0)
        .unwrap_or(20);
    let limit = Duration::from_secs(if purpose == Purpose::Discovery {
        seconds
    } else {
        seconds.min(20)
    });
    let work = request(gate, &cancel, limit);
    tokio::pin!(work);
    // Stop the entire multi-request probe. Preserve its admission transaction
    // and let the transport report whether the last request could have arrived.
    let (reply, expired) = tokio::select! {
        biased;
        item=&mut work=>(item,false),
        _=tokio::time::sleep(limit),if purpose!=Purpose::Discovery=>{
            cancel.cancel();
            (work.await,true)
        }
    };
    let sources_valid = reply.is_err()
        || crate::configuration::refresh(&store, inv.workspace_id.as_deref())
            .await
            .is_ok();
    store
        .write(move |db| {
            let mut req = Call::new("settleModelJob");
            req.epoch = lease.epoch.clone();
            match reply {
                Ok(out) => {
                    pending.verify(db,&inv,&out.receipts)?;
                    effects::settle(
                        db,
                        &req,
                        scope.owner(),
                        &inv.operation_id,
                        effects::Outcome::Succeeded,
                        json!({"exchanges":out.receipts.len()}),
                    )?;
                    if !sources_valid || providers::load_job_binding(db, &lease.payload).is_err()
                        || !gate::authorized_at_delivery(db,&inv,&binding,purpose)? {
                        return finish_failure(
                            db,
                            &req,
                            &lease,
                            false,
                            "The provider changed before the result was delivered.",
                        );
                    }
                    if purpose == Purpose::Discovery {
                        providers::publish_discovery(
                            db,
                            &lease.job_id,
                            &lease.payload,
                            &out.result,
                        )?;
                    }
                    execution::complete_job(db, &req, &lease, "succeeded", out.result, vec![])
                }
                Err(e) => {
                    pending.flush(db,&inv)?;
                    let unknown = failure(db, &req, &scope, &inv, e.outcome)?;
                    if purpose!=Purpose::Discovery && (expired || e.reason==Failure::Timeout){
                        let report=json!({
                            "kind":"provider_test","test_kind":lease.payload["test_kind"],
                            "provider_id":lease.payload["provider_id"],"valid":false,"usage":usage(&Usage::default()),
                            "diagnostics":[{"severity":"error","code":"provider_test_timeout",
                                "message":"The model availability test timed out.",
                                "details":{"timeout_seconds":limit.as_secs()}}]
                        });
                        let status=if unknown{"recovery_required"}else{"succeeded"};
                        return execution::complete_job(db,&req,&lease,status,report,vec![]);
                    }
                    finish_failure(db, &req, &lease, unknown, message(&e))
                }
            }
        })
        .await
}
