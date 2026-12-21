use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_models::{Binding, catalog::Discovery, client::Purpose};

use crate::{Call, Error, Reply, Result, execution::enqueue_job};

use super::{
    access::{load_provider, validate_credentials},
    activation, changed, field, invalid, load_binding, unsupported,
};

pub(super) fn discoverable(binding: &Binding) -> bool {
    match binding.definition().route().discovery {
        Discovery::ExplicitOnly => false,
        Discovery::FoundationOnly => {
            binding.definition().as_json()["watsonx"]["mode"] != "deployment"
        }
        Discovery::List | Discovery::System => true,
    }
}

fn probe(
    db: &Connection,
    provider: Binding,
    kind: Option<&str>,
    reference: Option<&str>,
) -> Result<Binding> {
    let source = provider.source();
    let (target, purpose) = match kind {
        Some("chat") => {
            let default_ref;
            let model = if let Some(requested) = reference {
                requested
            } else {
                let [profile] = provider.definition().profiles() else {
                    return Err(invalid("Select one of the configured model profiles."));
                };
                default_ref = format!("{}/{}", source.id, profile.name);
                &default_ref
            };
            let binding = load_binding(db, source.workspace_id.as_deref(), model)?;
            if binding.source() != source {
                return Err(invalid(
                    "The selected model belongs to a different provider.",
                ));
            }
            (binding, Purpose::Inference)
        }
        Some("embedding") if reference.is_none() => {
            if provider.definition().embedding().is_none() {
                return Err(Error::new(
                    503,
                    "dependency_unavailable",
                    "Configure an embedding profile first.",
                ));
            }
            (provider, Purpose::Embedding)
        }
        None if reference.is_none() => {
            if !discoverable(&provider) {
                return Err(unsupported(
                    "Model discovery is unavailable for this target. Configure models explicitly.",
                ));
            }
            (provider, Purpose::Discovery)
        }
        _ => return Err(invalid("Invalid provider test kind or model reference.")),
    };
    validate_credentials(db, &target, purpose)?;
    Ok(target)
}

/// Freeze the exact route and owner, and enqueue only the reference plus its immutable digest.
pub(super) fn enqueue(db: &Connection, req: &Call) -> Result<Reply> {
    let id = req.parameter("provider_id").ok_or_else(Error::missing)?;
    let owner: Option<String> = db
        .query_row(
            "SELECT workspace_id FROM zeek_providers WHERE id=? AND deleted=0",
            [id],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    let provider = load_provider(db, owner.as_deref(), id)?;
    let body = req
        .body
        .as_object()
        .ok_or_else(|| invalid("Expected a provider job request."))?;
    let (job, recovery, kind, model) = match req.operation.as_str() {
        "testProvider"
            if body
                .keys()
                .all(|key| matches!(key.as_str(), "test_kind" | "model_ref")) =>
        {
            let kind = body
                .get("test_kind")
                .map(|_| field(&req.body, "test_kind"))
                .transpose()?
                .unwrap_or("chat");
            let reference = body
                .get("model_ref")
                .map(|_| field(&req.body, "model_ref"))
                .transpose()?;
            ("provider_test", "reconcile", Some(kind), reference)
        }
        "discoverProviderModels" if body.is_empty() => ("model_discovery", "restart", None, None),
        _ => return Err(invalid("Invalid provider job request.")),
    };
    let binding = probe(db, provider, kind, model)?;
    let seconds = if req.prepared["service_limits"].is_null() {
        crate::settings::read(db)?["limits"]["tool_timeout_seconds"].as_u64()
    } else {
        req.prepared["service_limits"]["tool_timeout_seconds"].as_u64()
    }
    .filter(|seconds| *seconds > 0)
    .ok_or_else(changed)?;
    let payload = json!({
        "provider_id":id,"provider_version":binding.source().version,"workspace_id":owner,
        "timeout_seconds":if kind.is_some(){seconds.min(20)}else{seconds},
        "test_kind":kind,"model_ref":binding.model_ref(),"binding_fingerprint":hex::encode(binding.fingerprint()),
    });
    let accepted = enqueue_job(db, req, job, payload, recovery, None)?;
    let location = field(&accepted["links"], "job")?.to_owned();
    Ok(Reply::json(202, accepted).location(location))
}

/// A durable probe cannot be silently retargeted after an edit, scope transfer or restore.
pub fn load_job_binding(db: &Connection, payload: &Value) -> Result<Binding> {
    check_frozen(db, payload).map_err(|error| {
        if error.code == "credential_unavailable" || error.details["reason"] == "provider_disabled"
        {
            changed()
        } else {
            error
        }
    })
}

fn check_frozen(db: &Connection, payload: &Value) -> Result<Binding> {
    let owner = payload["workspace_id"].as_str();
    let provider = load_provider(db, owner, field(payload, "provider_id")?)?;
    if payload["provider_version"] != provider.source().version
        || !payload["timeout_seconds"]
            .as_u64()
            .is_some_and(|seconds| seconds > 0 && (payload["test_kind"].is_null() || seconds <= 20))
        || !payload["test_kind"].is_null() && !payload["test_kind"].is_string()
        || !payload["model_ref"].is_null() && !payload["model_ref"].is_string()
        || !payload["workspace_id"].is_null() && !payload["workspace_id"].is_string()
    {
        return Err(changed());
    }
    let binding = probe(
        db,
        provider,
        payload["test_kind"].as_str(),
        payload["model_ref"].as_str(),
    )?;
    if payload["binding_fingerprint"] != hex::encode(binding.fingerprint())
        || payload["model_ref"].as_str() != binding.model_ref().as_deref()
    {
        return Err(changed());
    }
    Ok(binding)
}

/// Publish observations in the same lease-checked transaction as the job result.
/// A late older observation must never replace a newer one.
pub fn publish_discovery(
    db: &Connection,
    job_id: &str,
    payload: &Value,
    result: &Value,
) -> Result<()> {
    if db.is_autocommit()
        || !payload["test_kind"].is_null()
        || result["provider_id"] != payload["provider_id"]
        || !result["models"].is_array()
    {
        return Err(changed());
    }
    let (ordinal, expected): (i64, String) = db
        .query_row(
            "SELECT ordinal,payload_json FROM zeek_jobs WHERE id=? AND kind='model_discovery'",
            [job_id],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    if serde_json::from_str::<Value>(&expected)? != *payload {
        return Err(changed());
    }
    let target = load_job_binding(db, payload)?;
    let digest = activation(
        target.definition().as_json(),
        target.source().workspace_id.as_deref(),
    );
    db.execute(
        "INSERT INTO zeek_model_discoveries(provider_id,target_digest,job_ordinal,result_json)
         VALUES(?,?,?,?) ON CONFLICT(provider_id) DO UPDATE SET
         target_digest=excluded.target_digest,job_ordinal=excluded.job_ordinal,result_json=excluded.result_json
         WHERE zeek_model_discoveries.job_ordinal<excluded.job_ordinal",
        params![target.source().id,digest,ordinal,result.to_string()],
    )?;
    Ok(())
}
