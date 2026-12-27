//! A run's model call cannot be re-bound to a different provider, attempt,
//! turn or credential. User-visible output follows the validated terminal event.
mod fallback;
mod images;
pub(crate) use fallback::freeze as freeze_fallbacks;
pub(super) use fallback::issuer;
pub use fallback::{Fallback, RateLimit, RetryPlan};
pub use images::{ToolImageGrants, project_tool_images};

use super::*;
use crate::{
    Store,
    execution::{AttemptSpec, begin_bound_attempt, finish_attempt},
};
use std::sync::Arc;
use tokio::sync::mpsc::Sender;
use zeekagent_models::{
    Completion, ModelEvent, ModelRequest, ModelResponse,
    client::{Cancellation, Client, ClientOptions, Continuation, Exchange, Failure, RequestError},
};

/// Unforgeable within the application. This is a one-use outbound capability.
/// The request body and the client never enter the public operation.
pub struct Prepared {
    scope: Scope,
    binding: Binding,
    invocation: Invocation,
}

pub struct Pending {
    call: Prepared,
    sources_valid: bool,
    received: gate::Received,
    response: std::result::Result<Exchange, RequestError>,
}

/// A read-only projection of one admitted model call. It can publish only
/// that attempt's deltas and cannot issue or replay a transport request.
pub struct StreamPreview {
    scope: Scope,
    binding: Binding,
    invocation: Invocation,
}

impl StreamPreview {
    pub fn append(
        &self,
        db: &Connection,
        req: &Call,
        fragments: &[execution::Delta],
    ) -> Result<()> {
        let Scope::Run {
            lease, attempt_id, ..
        } = &self.scope
        else {
            return Err(conflict());
        };
        if fragments.iter().any(|f| f.attempt_id != *attempt_id) {
            return Err(conflict());
        }
        // The primary, any fallback and every live input grant must still
        // authorize delivery in the same transaction that publishes the batch.
        self.scope.verify(db, req)?;
        self.scope.handoff_route(db, &self.binding)?;
        if !gate::authorized_run_output(db, &self.invocation, &self.binding, &self.scope, true)? {
            return Err(conflict());
        }
        execution::append_deltas(db, req, lease, fragments).map(|_| ())
    }
}

pub enum Reply {
    Completed(Box<ModelResponse>),
    Failed { diagnostic: Value, uncertain: bool },
}

pub fn run_binding(db: &Connection, lease: &Lease) -> Result<Binding> {
    configured_binding(db, lease, &lease.configuration)
}

pub(super) fn actor_binding(db: &Connection, lease: &Lease, actor: &str) -> Result<Binding> {
    let pinned = crate::workflows::actor_binding(db, lease, actor)?;
    if lease.configuration["workflow"].is_object() && pinned.is_none() {
        return Err(conflict());
    }
    configured_binding(db, lease, pinned.as_ref().unwrap_or(&lease.configuration))
}

fn configured_binding(db: &Connection, lease: &Lease, cfg: &Value) -> Result<Binding> {
    let binding = providers::admitted_binding(db, lease.workspace_id.as_deref(), cfg)?;
    if cfg["model_source_id"] != binding.source().id
        || cfg["model_revision"] != binding.source().version
        || cfg["model_binding_digest"] != format!("sha256:{}", hex::encode(binding.fingerprint()))
    {
        return Err(conflict());
    }
    providers::with_effort(binding, &cfg["reasoning_effort"])
}

pub fn prepare_run(
    db: &Connection,
    req: &Call,
    lease: Arc<Lease>,
    invocation_id: &str,
    key: &str,
) -> Result<Prepared> {
    prepare_bound(db, req, lease, invocation_id, key, None)
}

pub fn prepare_bound(
    db: &Connection,
    req: &Call,
    lease: Arc<Lease>,
    invocation_id: &str,
    key: &str,
    fallback: Option<Fallback>,
) -> Result<Prepared> {
    execution::validate_lease(db, req, &lease)?;
    let binding = match &fallback {
        Some(choice) => choice.binding().clone(),
        None => actor_binding(db, &lease, invocation_id)?,
    };
    let model_ref = binding.model_ref().ok_or_else(conflict)?;
    let registration = begin_bound_attempt(
        db,
        req,
        &lease,
        &AttemptSpec::model(invocation_id, key, &model_ref),
        fallback.as_ref(),
    )?;
    if !registration.created && registration.snapshot["status"] != "running" {
        return Err(Error::outstanding());
    }
    let attempt_id = registration.snapshot["id"]
        .as_str()
        .ok_or_else(conflict)?
        .into();
    let scope = Scope::Run {
        lease,
        attempt_id,
        invocation_id: invocation_id.into(),
        fallback: fallback.map(Arc::new),
        images: ToolImageGrants::default(),
    };
    let invocation = scope.register(db, req, &binding, Purpose::Inference)?;
    Ok(Prepared {
        scope,
        binding,
        invocation,
    })
}

impl Prepared {
    pub fn attempt_id(&self) -> &str {
        match &self.scope {
            Scope::Run { attempt_id, .. } => attempt_id,
            Scope::Job(_) | Scope::Embedding(..) => unreachable!(),
        }
    }

    pub fn model(&self) -> &Binding {
        &self.binding
    }

    pub fn stream_preview(&self) -> Arc<StreamPreview> {
        Arc::new(StreamPreview {
            scope: self.scope.clone(),
            binding: self.binding.clone(),
            invocation: self.invocation.clone(),
        })
    }

    pub async fn generate(
        self,
        store: Arc<Store>,
        request: &ModelRequest,
        continuation: &[&Continuation],
        events: Option<&Sender<ModelEvent>>,
        cancel: &Cancellation,
    ) -> Pending {
        let received = gate::Received::default();
        let gate = gate::Gate {
            store: store.clone(),
            scope: self.scope.clone(),
            binding: self.binding.clone(),
            invocation: self.invocation.clone(),
            purpose: Purpose::Inference,
            pending: received.clone(),
        };
        let response = match Client::open(self.binding.clone(), gate, ClientOptions::default()) {
            Ok(transport) => {
                transport
                    .generate(&self.invocation, request, continuation, events, cancel)
                    .await
            }
            Err(e) => Err(e),
        };
        Pending {
            sources_valid: response.is_err()
                || crate::configuration::refresh_resources(
                    &store,
                    self.invocation.workspace_id.as_deref(),
                    None,
                )
                .await
                .is_ok(),
            call: self,
            received,
            response,
        }
    }
}

fn failed(why: &str, code: &str) -> Value {
    json!({"severity":"error","code":code,"message":why,"details":{}})
}

// An unconfirmed POST must remain unreplayable. Retain only local categories
// and the status line, never provider text, identifiers or the partial body.
fn unconfirmed(e: &RequestError) -> Value {
    let invalid =
        "The model response was invalid or incomplete. Check the request before continuing.";
    let limit =
        "The model response exceeded the transfer limit. Check the request before continuing.";
    let (kind, message) = match e.reason {
        Failure::Network => (
            "model_network",
            "The connection was interrupted. Check the model request before continuing.",
        ),
        Failure::Timeout => (
            "model_timeout",
            "The model request timed out. Check its outcome before continuing.",
        ),
        Failure::Http(_) => (
            "model_http",
            "The provider returned an HTTP error. Check the model request before continuing.",
        ),
        Failure::Cancelled => (
            "model_interrupted",
            "The model request was interrupted. Check its outcome before continuing.",
        ),
        Failure::Limit | Failure::Protocol(zeekagent_models::DecodeError::Limit) => {
            ("model_limit", limit)
        }
        Failure::Protocol(_) => ("model_protocol", invalid),
        Failure::InvalidResponse => ("model_invalid_response", invalid),
        Failure::Redirect => ("model_redirect", invalid),
        _ => (
            "model_unconfirmed",
            "Reconcile the model request before continuing.",
        ),
    };
    let mut diagnostic = failed(message, "operation_result_unknown");
    diagnostic["details"]["failure_kind"] = json!(kind);
    if let Some(status) = e.status {
        diagnostic["details"]["http_status"] = json!(status);
    }
    diagnostic
}

fn error_detail(e: &RequestError) -> Value {
    if e.outcome == Outcome::Unknown {
        return unconfirmed(e);
    }
    let (code, why) = match e.reason {
        Failure::Cancelled => ("cancelled", "The request was cancelled."),
        Failure::Http(401 | 403) => (
            "credential_unavailable",
            "Verify the model permission and credential.",
        ),
        Failure::Http(429) => ("rate_limited", "The provider is rate limiting requests."),
        Failure::Authority(zeekagent_models::client::Denied::ProxyUnavailable) => {
            ("model_failed", super::jobs::message(e))
        }
        Failure::Authority(_) => (
            "permission_denied",
            "The model binding or authorization changed.",
        ),
        Failure::Protocol(_) | Failure::InvalidResponse => {
            ("invalid_model_output", "The response was invalid.")
        }
        _ => (
            "model_failed",
            "The selected model could not complete the request.",
        ),
    };
    failed(why, code)
}

impl Pending {
    pub fn retry_delay(&self) -> Option<std::time::Duration> {
        let err = self.response.as_ref().err()?;
        if err.outcome != Outcome::Rejected || err.status != Some(429) {
            return None;
        }
        err.retry_after
    }
    pub fn attempt_id(&self) -> &str {
        self.call.attempt_id()
    }

    /// The caller commits message, usage, next action and checkpoint together
    /// with this settlement. No response fragment can create tool authority.
    pub fn settle(self, db: &Connection, req: &Call) -> Result<Reply> {
        let attempt = self.call.attempt_id();
        let scope = &self.call.scope;
        let inv = &self.call.invocation;
        let Scope::Run { lease, .. } = scope else {
            return Err(conflict());
        };
        scope.owner().validate(db, req, true)?;
        let (error, uncertain, measured) = match self.response {
            Ok(exchange) => {
                self.received
                    .verify(db, inv, std::slice::from_ref(&exchange.receipt))?;
                let measured = usage(&exchange.response.usage);
                let complete = matches!(exchange.response.completion, Completion::Completed { .. });
                effects::settle(
                    db,
                    req,
                    scope.owner(),
                    &inv.operation_id,
                    effects::Outcome::Succeeded,
                    json!({"completed":complete,"response_digest":exchange.receipt.response_digest,
                        "actual_model_ref":exchange.actual_model_ref}),
                )?;
                let error = if !self.sources_valid
                    || scope.retry_current(db).is_err()
                    || scope.handoff_route(db, &self.call.binding).is_err()
                    || crate::memory::verify_recall(db, lease, attempt).is_err()
                    || execution::validate_lease(db, req, lease).is_err()
                    || crate::configuration::verify_selection(db, &lease.configuration).is_err()
                    || !gate::authorized_run_output(db, inv, &self.call.binding, scope, false)?
                {
                    failed(
                        "The execution authority changed during the request.",
                        "permission_denied",
                    )
                } else {
                    match &exchange.response.completion {
                        Completion::Completed { .. } => {
                            if let Some(ref value) = exchange.continuation {
                                let key = context::profile_key(db)?;
                                let sealed = value
                                    .seal_for_checkpoint(
                                        &self.call.binding,
                                        inv,
                                        exchange.response.tool_calls(),
                                        &key,
                                    )
                                    .map_err(|_| conflict())?;
                                db.execute(
                                    "INSERT INTO zeek_provider_continuations
                                    (attempt_id,run_id,operation_id,generation,sealed) VALUES(?,?,?,?,?)",
                                    params![attempt,lease.run_id,inv.operation_id,inv.generation,sealed]
                                )?;
                            }
                            finish_attempt(
                                db,
                                req,
                                lease,
                                attempt,
                                "succeeded",
                                Some(measured),
                                None,
                            )?;
                            return Ok(Reply::Completed(Box::new(exchange.response)));
                        }
                        Completion::Incomplete { reason } => {
                            let mut failure = failed(
                                "The model response is incomplete.",
                                "incomplete_model_output",
                            );
                            // Only controlled protocol labels are suitable for a public diagnostic.
                            if let Some(reason) = reason.as_deref().filter(|s| {
                                matches!(
                                    *s,
                                    "length"
                                        | "max_output_tokens"
                                        | "max_tokens"
                                        | "refusal"
                                        | "empty_output"
                                        | "content_filter"
                                        | "MAX_TOKENS"
                                        | "safety"
                                        | "SAFETY"
                                )
                            }) {
                                failure["details"] = json!({"reason":reason});
                            }
                            failure
                        }
                        Completion::Failed { .. } => failed(
                            "The model did not supply a valid response.",
                            "invalid_model_output",
                        ),
                    }
                };
                (error, false, Some(measured))
            }
            Err(e) => {
                self.received.flush(db, inv)?;
                let uncertain = failure(db, req, scope, inv, e.outcome)?;
                (error_detail(&e), uncertain, None)
            }
        };
        finish_attempt(
            db,
            req,
            lease,
            attempt,
            "failed",
            measured,
            Some(error.clone()),
        )?;
        Ok(Reply::Failed {
            diagnostic: error,
            uncertain,
        })
    }
}
