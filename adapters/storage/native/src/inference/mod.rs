//! Transport authorization and reconciliation. The scheduler holds the model
//! semaphore, never the SQLite writer, while waiting for the provider.
pub mod context;
mod coordination;
pub(crate) mod direct;
pub use coordination::{COORDINATION_JOBS, coordinate};
mod gate;
pub(crate) use gate::routes;
mod jobs;
pub(crate) mod memory;
pub mod run;
mod title;
mod workflow;

use std::sync::Arc;

use crate::{
    Call, Error, Result,
    effects::{self, Owner},
    execution, providers,
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_kernel::{JobLease, Lease};
use zeekagent_models::{
    Binding, Usage,
    client::{Invocation, Outcome, Purpose, Receipt},
};

pub use jobs::{PROVIDER_JOBS, execute_job};

// Use only operator routing. Provider documents, workspaces and tool inputs
// cannot nominate a proxy. Recheck before resolving a key and before admission.
pub(crate) fn provider_route(
    target: &url::Url,
) -> std::result::Result<Option<url::Url>, zeekagent_models::client::Denied> {
    zeekagent_network::provider::proxy_for(target)
        .map_err(|_| zeekagent_models::client::Denied::ProxyUnavailable)
}

pub const SCHEMA: &str = concat!(
    include_str!("schema.sql"),
    "\n",
    include_str!("direct/schema.sql")
);

fn conflict() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The model selection, request or executor changed.",
    )
}

/// Metadata available to user interfaces. Unknown measurements remain absent.
pub fn usage(raw: &Usage) -> Value {
    let mut value = json!({"estimated":false,"source":"unavailable"});
    for (key, count) in [
        ("input_tokens", raw.input_tokens),
        ("output_tokens", raw.output_tokens),
        ("total_tokens", raw.total_tokens),
        ("cache_read_tokens", raw.cache_read_tokens),
        ("cache_creation_tokens", raw.cache_write_tokens),
        ("reasoning_tokens", raw.reasoning_tokens),
    ] {
        if let Some(n) = count {
            value[key] = json!(n);
            value["source"] = json!("provider");
        }
    }
    value
}

pub(crate) fn aggregate_usage(values: &[Usage]) -> Value {
    if values.is_empty() {
        return json!({"estimated":false,"source":"unavailable"});
    }
    let mut result = json!({"estimated":false,"source":"unavailable"});
    for name in [
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "cache_read_tokens",
        "cache_creation_tokens",
        "reasoning_tokens",
    ] {
        let sum = values
            .iter()
            .try_fold(0u64, |count, v| count.checked_add(usage(v)[name].as_u64()?));
        if let Some(value) = sum {
            result[name] = json!(value);
            result["source"] = json!("provider");
        }
    }
    result
}

#[derive(Clone)]
enum Scope {
    Job(Arc<JobLease>),
    Embedding(Arc<JobLease>, Arc<crate::memory::semantic::Batch>),
    Run {
        lease: Arc<Lease>,
        attempt_id: String,
        invocation_id: String,
        fallback: Option<Arc<run::Fallback>>,
        images: run::ToolImageGrants,
    },
}

impl Scope {
    fn owner(&self) -> Owner<'_> {
        match self {
            Self::Job(l) | Self::Embedding(l, _) => Owner::Job(l),
            Self::Run { lease, .. } => Owner::Run(lease),
        }
    }
    fn invocation(&self, op: &str) -> Result<Invocation> {
        let (session, generation) = match self {
            Self::Job(lease) | Self::Embedding(lease, _) => (lease.job_id.clone(), lease.attempt),
            Self::Run { lease, .. } => (lease.session_id.clone(), lease.generation),
        };
        Ok(Invocation {
            session_id: Some(session),
            workspace_id: match self {
                Self::Embedding(..) => None,
                _ => self.owner().workspace().map(String::from),
            },
            operation_id: op.into(),
            generation: generation.try_into().map_err(|_| conflict())?,
        })
    }
    fn retry_current(&self, db: &Connection) -> Result<()> {
        if let Self::Run {
            fallback: Some(proof),
            ..
        } = self
        {
            proof.verify(db)?;
        }
        Ok(())
    }
    fn verify(&self, db: &Connection, req: &Call) -> Result<()> {
        match self {
            Self::Embedding(_, batch) => batch.validate(db)?,
            Self::Job(l) => {
                execution::validate_job_lease(db, req, l)?;
                if matches!(
                    l.kind.as_str(),
                    "memory_extraction" | crate::memory::experience::KIND
                ) {
                    crate::memory::jobs::verify_binding(db, l)?;
                }
                if l.kind == "session_title" {
                    title::binding(db, l)?;
                }
                if l.kind == "workflow_conversion" {
                    workflow::binding(db, l)?;
                }
                if COORDINATION_JOBS.contains(&l.kind.as_str()) {
                    crate::hyper::jobs::binding(db, l)?;
                }
            }
            Self::Run {
                lease,
                invocation_id,
                attempt_id,
                images,
                ..
            } => {
                self.owner().validate(db, req, false)?;
                self.retry_current(db)?;
                if !db.prepare_cached(
                    "SELECT 1 FROM zeek_attempts a JOIN zeek_invocations i ON i.id=a.invocation_id
                     WHERE a.id=? AND a.run_id=? AND i.id=? AND i.generation=?
                       AND a.kind='model' AND a.status='running' AND i.status='running'"
                )?.exists(params![attempt_id,lease.run_id,invocation_id,lease.generation])?{return Err(conflict());}
                crate::delegations::verify_model(db, lease, invocation_id)?;
                images.verify(db, lease, invocation_id)?;
                crate::memory::verify_recall(db, lease, attempt_id)?;
                if lease.configuration["workflow"].is_object() {
                    run::actor_binding(db, lease, invocation_id)?;
                }
            }
        }
        Ok(())
    }
    fn register(
        &self,
        db: &Connection,
        req: &Call,
        binding: &Binding,
        purpose: Purpose,
    ) -> Result<Invocation> {
        self.register_keyed(db, req, binding, purpose, "provider/job")
    }
    fn handoff_route(&self, db: &Connection, binding: &Binding) -> Result<()> {
        use crate::hyper::handoffs;
        match self {
            Scope::Run { lease, .. } => direct::history::require_route(
                db,
                &lease.session_id,
                lease.configuration["context_epoch"]
                    .as_u64()
                    .ok_or_else(conflict)?,
                binding,
            ),
            Scope::Job(job)
                if matches!(
                    job.kind.as_str(),
                    "session_title" | "memory_extraction" | "workflow_conversion"
                ) =>
            {
                if let Some(session) = job
                    .session_id
                    .as_deref()
                    .or_else(|| job.payload["session_id"].as_str())
                {
                    if job.kind != "session_title" && handoffs::has_history(db, session)? {
                        return Err(conflict());
                    }
                    let epoch = job.payload["configuration"]["context_epoch"]
                        .as_u64()
                        .unwrap_or(db.query_row(
                            "SELECT context_epoch FROM zeek_sessions WHERE id=?",
                            [session],
                            |r| r.get::<_, u64>(0),
                        )?);
                    direct::history::require_route(db, session, epoch, binding)?;
                }
                Ok(())
            }
            _ => Ok(()),
        }
    }
    fn register_keyed(
        &self,
        db: &Connection,
        req: &Call,
        binding: &Binding,
        purpose: Purpose,
        key: &str,
    ) -> Result<Invocation> {
        self.verify(db, req)?;
        self.handoff_route(db, binding)?;
        let (key, invocation, context) = match self {
            Self::Job(_) | Self::Embedding(..) => {
                (key.to_string(), None, json!({"mode":"trusted_local"}))
            }
            Self::Run {
                lease,
                attempt_id,
                invocation_id,
                ..
            } => (
                format!("model/{attempt_id}"),
                Some(invocation_id.as_str()),
                json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id}),
            ),
        };
        let op = effects::register(
            db,
            req,
            self.owner(),
            effects::Plan {
                key: &key,
                invocation,
                action: json!({"tool":"model_request","purpose":purpose,"model_ref":binding.model_ref()}),
                target: json!({"provider_id":binding.source().id,"provider_version":binding.source().version,
                "binding_digest":format!("sha256:{}",hex::encode(binding.fingerprint()))}),
                context,
                permission_epoch: 0,
            },
        )?;
        if op["status"] != "not_started" {
            return Err(Error::outstanding());
        }
        self.invocation(op["id"].as_str().ok_or_else(conflict)?)
    }
}

/// Commit the receipt under the exact admitted request. A later request can
/// neither overwrite it nor count tokens from an earlier provider exchange.
fn save(db: &Connection, inv: &Invocation, receipts: &[Receipt]) -> Result<()> {
    if receipts.is_empty() {
        return Err(conflict());
    }
    let mut insert=db.prepare_cached(
        "UPDATE zeek_model_requests SET receipt_json=?
         WHERE operation_id=? AND ordinal=? AND provider_id=? AND provider_version=? AND request_digest=?
           AND purpose=? AND receipt_json IS NULL"
    )?;
    for r in receipts {
        if r.operation_id != inv.operation_id
            || r.generation != inv.generation
            || r.response_digest.is_empty()
            || insert.execute(params![
                serde_json::to_string(r)?,
                r.operation_id,
                r.ordinal,
                r.provider_id,
                r.provider_version,
                r.request_digest,
                purpose_name(r.purpose)
            ])? != 1
        {
            return Err(conflict());
        }
    }
    Ok(())
}

fn purpose_name(p: Purpose) -> &'static str {
    match p {
        Purpose::Inference => "inference",
        Purpose::Discovery => "discovery",
        Purpose::Embedding => "embedding",
    }
}

fn failure(
    db: &Connection,
    req: &Call,
    scope: &Scope,
    inv: &Invocation,
    reason: Outcome,
) -> Result<bool> {
    let row = effects::get(db, &inv.operation_id)?;
    if row["status"] == "not_started" && reason == Outcome::NotSent {
        return Ok(false);
    }
    if row["status"] != "running" {
        return Err(Error::outstanding());
    }
    let uncertain = reason == Outcome::Unknown;
    if reason == Outcome::Rejected {
        // A definitive negative receipt is not a missing receipt. Keep its
        // exact request identity, without synthesizing text or measured use.
        db.execute("UPDATE zeek_model_requests SET receipt_json=json_object(
            'disposition','rejected','request_digest',request_digest,'ordinal',ordinal,
            'operation_id',operation_id,'provider_id',provider_id,'provider_version',provider_version)
            WHERE operation_id=? AND receipt_json IS NULL",[&inv.operation_id])?;
    }
    effects::settle(
        db,
        req,
        scope.owner(),
        &inv.operation_id,
        if uncertain {
            effects::Outcome::Unknown
        } else {
            effects::Outcome::Failed
        },
        json!({"confirmed":!uncertain}),
    )?;
    Ok(uncertain)
}
