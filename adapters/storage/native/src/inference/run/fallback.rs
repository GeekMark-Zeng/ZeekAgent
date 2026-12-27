//! A configured alternate is a possible destination, never a free-standing
//! permit. Only a terminal, provider-rejected first POST can select one.
//! Selection consumes the existing retry slot and preserves the entire input.
use std::collections::BTreeSet;

use super::*;
use rusqlite::OptionalExtension;
use zeekagent_models::payload;

fn key(binding: &Binding) -> Result<(String, String)> {
    Ok((
        binding.source().id.clone(),
        binding.model().ok_or_else(conflict)?.name.clone(),
    ))
}

fn eligible_scope(primary: &Binding, candidate: &Binding) -> bool {
    // A workspace alias cannot redirect a user-configured destination.
    // A project-controlled plan cannot enlist unrelated user credentials.
    let owner = primary.source().workspace_id.as_ref();
    std::iter::once(candidate)
        .chain(candidate.dependencies().values())
        .all(|leaf| leaf.source().workspace_id.as_ref() == owner)
}

pub(crate) fn freeze(
    db: &Connection,
    owner: Option<&str>,
    primary: &Binding,
    config: &mut Value,
) -> Result<()> {
    let Some(names) = primary.definition().as_json()["fallback_model_refs"]
        .as_array()
        .filter(|items| !items.is_empty())
    else {
        return Ok(());
    };
    let mut choices = Vec::new();
    let mut seen = BTreeSet::from([key(primary)?]);
    let mut references = BTreeSet::new();
    for name in names {
        let reference = name.as_str().ok_or_else(conflict)?;
        if !references.insert(reference) {
            continue;
        }
        let candidate = match providers::load_binding(db, owner, reference) {
            Ok(current) => current,
            // An unavailable alternate must neither invalidate the primary
            // nor become available to this run after a configuration change.
            Err(e) if e.status < 500 || e.code == "dependency_unavailable" => continue,
            Err(e) => return Err(e),
        };
        if !eligible_scope(primary, &candidate) || !seen.insert(key(&candidate)?) {
            continue;
        }
        choices.push(json!({
            "model_ref": reference,
            "model_revision": candidate.source().version,
            "model_source_id": candidate.source().id,
            "model_binding_digest": format!("sha256:{}", hex::encode(candidate.fingerprint())),
        }));
    }
    if !choices.is_empty() {
        config["fallback_bindings"] = Value::Array(choices);
    }
    Ok(())
}

fn alternate(db: &Connection, lease: &Lease, reference: &str) -> Result<Binding> {
    let cfg = &lease.configuration;
    // An old run or a replay has a separate source ceiling. Never acquire
    // additional model routes from a newer provider on its behalf.
    if cfg["historical_boundary"].is_object()
        || cfg["replay_preview_id"].is_string()
        || cfg["workflow"].is_object()
    {
        return Err(conflict());
    }
    let saved = cfg["fallback_bindings"]
        .as_array()
        .and_then(|items| items.iter().find(|v| v["model_ref"] == reference))
        .ok_or_else(conflict)?;
    let selected = providers::with_effort(
        configured_binding(db, lease, saved)?,
        &cfg["reasoning_effort"],
    )?;
    direct::history::require_route(
        db,
        &lease.session_id,
        cfg["context_epoch"].as_u64().ok_or_else(conflict)?,
        &selected,
    )?;
    Ok(selected)
}

struct Rejection {
    lease: Arc<Lease>,
    invocation: String,
    operation: String,
    attempt: String,
    key: String,
}

impl Rejection {
    fn primary(&self, db: &Connection) -> Result<Binding> {
        let primary = run_binding(db, &self.lease)?;
        let revision = db.prepare_cached(
            "SELECT r.credential_revision
             FROM zeek_model_requests r JOIN zeek_operations o ON o.id=r.operation_id
             JOIN zeek_attempts a ON a.id=?1 AND a.run_id=o.run_id
             JOIN zeek_invocations i ON i.id=a.invocation_id AND i.run_id=a.run_id
             WHERE r.operation_id=?2 AND o.run_id=?3 AND o.generation=?4 AND i.id=?5
               AND i.parent_id IS NULL AND i.generation=o.generation AND i.status='running'
               AND json_extract(i.snapshot_json,'$.kind')='main_agent'
               AND a.execution_key=?6 AND a.kind='model' AND a.status='failed'
               AND json_extract(a.snapshot_json,'$.model_ref')=?9 AND json_extract(i.snapshot_json,'$.model_ref')=?9
               AND json_extract(a.snapshot_json,'$.error.code')='rate_limited'
               AND o.status='failed' AND o.logical_key='model/'||a.id AND r.ordinal=0
               AND json_extract(o.snapshot_json,'$.invocation_id')=i.id
               AND json_extract(o.snapshot_json,'$.normalized_action.model_ref')=?9
               AND json_extract(o.snapshot_json,'$.target.binding_digest')=?10
               AND r.method='POST' AND r.purpose='inference' AND r.provider_id=?7 AND r.provider_version=?8
               AND json_extract(r.receipt_json,'$.disposition')='rejected'
               AND json_extract(r.receipt_json,'$.operation_id')=r.operation_id
               AND json_extract(r.receipt_json,'$.provider_id')=r.provider_id
               AND json_extract(r.receipt_json,'$.provider_version')=r.provider_version
               AND json_extract(r.receipt_json,'$.ordinal')=r.ordinal
               AND json_extract(r.receipt_json,'$.request_digest')=r.request_digest
               AND NOT EXISTS (SELECT 1 FROM zeek_model_requests extra
                               WHERE extra.operation_id=o.id AND extra.ordinal>0)
               AND NOT EXISTS (SELECT 1 FROM zeek_stream_fragments f WHERE f.attempt_id=a.id)
               AND NOT EXISTS (SELECT 1 FROM zeek_message_streams s WHERE s.attempt_id=a.id)"
        )?.query_row(params![self.attempt,self.operation,self.lease.run_id,self.lease.generation,
            self.invocation,self.key,primary.source().id,primary.source().version,
            primary.model_ref(),format!("sha256:{}",hex::encode(primary.fingerprint()))], |r|r.get::<_,u64>(0))
            .optional()?.ok_or_else(conflict)?;
        providers::verify_access(
            db,
            &primary,
            self.lease.workspace_id.as_deref(),
            Purpose::Inference,
            revision,
        )?;
        direct::history::require_route(
            db,
            &self.lease.session_id,
            self.lease.configuration["context_epoch"]
                .as_u64()
                .ok_or_else(conflict)?,
            &primary,
        )?;
        Ok(primary)
    }
}

/// A short-lived plan. Candidate identities are rechecked at the delayed
/// admission and again inside the transport gate.
pub struct RetryPlan {
    rejected: Rejection,
    candidates: Vec<Binding>,
    output: u64,
}

pub struct RateLimit(Rejection);

/// A non-serializable, single-use selection. The caller cannot select an
/// arbitrary destination, construct a proof, or change the invocation.
pub struct Fallback {
    rejected: Rejection,
    model: Binding,
}

impl RetryPlan {
    /// Check the entire projected input outside the writer. A model that would
    /// need a shorter transcript, smaller output cap, or dropped tools is skipped.
    pub fn choose(self, request: &ModelRequest, estimated_input: u64) -> Option<Fallback> {
        let output = request.max_output_tokens.unwrap_or(self.output);
        self.candidates
            .into_iter()
            .find(|candidate| {
                let Some(profile) = candidate.model() else {
                    return false;
                };
                let available = profile.input_capacity(
                    request
                        .max_output_tokens
                        .unwrap_or(profile.max_output_tokens),
                );
                profile.max_output_tokens >= output
                    && available.is_some_and(|size| size >= estimated_input)
                    && payload::prepare(candidate, request).is_ok()
            })
            .map(|model| Fallback {
                rejected: self.rejected,
                model,
            })
    }
}

impl Fallback {
    pub(crate) fn matches(&self, lease: &Lease, actor: &str, key: &str, actual: &str) -> bool {
        let old = &self.rejected;
        old.lease.run_id == lease.run_id
            && old.lease.generation == lease.generation
            && old.lease.token == lease.token
            && old.invocation == actor
            && key.strip_suffix("/after-429") == Some(old.key.as_str())
            && self.model.model_ref().as_deref() == Some(actual)
    }

    pub(crate) fn verify(&self, db: &Connection) -> Result<()> {
        let baseline = self.rejected.primary(db)?;
        let name = self.model.model_ref().ok_or_else(conflict)?;
        let current = alternate(db, &self.rejected.lease, &name)?;
        if !baseline.definition().as_json()["fallback_model_refs"]
            .as_array()
            .is_some_and(|names| names.iter().any(|v| v == &name))
            || self.model.fingerprint() != current.fingerprint()
            || !eligible_scope(&baseline, &current)
            || key(&current)? == key(&baseline)?
        {
            return Err(conflict());
        }
        Ok(())
    }

    pub(super) fn binding(&self) -> &Binding {
        &self.model
    }
}

impl Pending {
    /// Settle before any backoff. Do not allow an uncertain or partial first
    /// exchange to produce a route choice, even after cancellation or recovery.
    pub fn settle_rate_limit(self, db: &Connection, req: &Call) -> Result<Option<RateLimit>> {
        let Scope::Run {
            lease,
            attempt_id,
            invocation_id,
            fallback: None,
            ..
        } = &self.call.scope
        else {
            return Err(conflict());
        };
        if self.retry_delay().is_none() {
            return Err(conflict());
        }
        let configured = lease.configuration["fallback_bindings"]
            .as_array()
            .is_some_and(|v| !v.is_empty());
        let rejection = configured
            .then(|| -> Result<_> {
                Ok(Rejection {
                    lease: lease.clone(),
                    invocation: invocation_id.to_owned(),
                    operation: self.call.invocation.operation_id.clone(),
                    attempt: attempt_id.clone(),
                    key: db.query_row(
                        "SELECT execution_key FROM zeek_attempts WHERE id=?",
                        [attempt_id],
                        |r| r.get(0),
                    )?,
                })
            })
            .transpose()?;
        if !matches!(
            self.settle(db, req)?,
            Reply::Failed {
                uncertain: false,
                ..
            }
        ) {
            return Err(conflict());
        }
        Ok(rejection.map(RateLimit))
    }
}

impl RateLimit {
    /// A route change must never roll back an already received negative receipt.
    /// Read after the backoff and only after the first attempt has committed.
    pub fn plan(self, db: &Connection, req: &Call) -> Result<RetryPlan> {
        let rejected = self.0;
        execution::validate_lease(db, req, &rejected.lease)?;
        let baseline = rejected.primary(db)?;
        let output = baseline.model().ok_or_else(conflict)?.max_output_tokens;
        let mut candidates = Vec::new();
        for item in rejected.lease.configuration["fallback_bindings"]
            .as_array()
            .ok_or_else(conflict)?
        {
            let name = item["model_ref"].as_str().ok_or_else(conflict)?;
            match alternate(db, &rejected.lease, name) {
                Ok(binding) => candidates.push(binding),
                Err(e) if e.status < 500 || e.code == "dependency_unavailable" => continue,
                Err(e) => return Err(e),
            }
        }
        Ok(RetryPlan {
            rejected,
            candidates,
            output,
        })
    }
}

/// Reconstruct a sealed continuation using precisely its issuing route.
/// Selection for a later call happens separately, never by message content.
pub(in crate::inference) fn issuer(db: &Connection, lease: &Lease, name: &str) -> Result<Binding> {
    alternate(db, lease, name)
}
