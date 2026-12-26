//! Transactional catalog and live authorization for model routes.
mod access;
mod catalog;
mod credentials;
mod files;
mod jobs;
mod legacy;
mod migration;
mod oauth;
pub(crate) use oauth::OAuthVault;
mod profile;
mod profile_history;
mod references;
mod secrets;

use rusqlite::{Connection, OptionalExtension};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::{Call, Error, Reply, RequestKey, Result, Store};

pub(crate) use access::{
    admitted_binding, load_embedding, model_index, resolve_for_run, verify_for_run, with_effort,
};
pub use access::{load_binding, resolve_credential, verify_access};
pub(crate) use catalog::identity as provider_identity;
pub(crate) use files::{exported, relocate, synchronize};
pub use jobs::{load_job_binding, publish_discovery};
pub(crate) use legacy::restore_provider;
pub(crate) use migration::{rewrites, stage_migration};
pub(crate) use secrets::{McpCredential, verify_history_credentials};
pub(crate) use secrets::{github_credential, resolve_github_token};
pub(crate) use secrets::{search_identity, search_token};

pub const SCHEMA: &str = include_str!("schema.sql");

pub const OPERATIONS: &[&str] = &[
    "listProviderIntegrations",
    "getProviderIntegration",
    "listProviders",
    "createProvider",
    "getProvider",
    "patchProvider",
    "deleteProvider",
    "listProviderModels",
    "discoverProviderModels",
    "testProvider",
    "createCredential",
    "getCredential",
    "deleteCredential",
    "previewProviderScopeMigration",
    "migrateProviderScope",
];

pub fn prepare(db: &Connection, req: &mut Call) -> Result<()> {
    if req.operation == "createProvider" {
        workspace(db, write_scope(&req.body)?, true)?;
    }
    Ok(())
}

/// Called within a short, owned transaction. External credential operations use dispatch.
pub fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    if db.is_autocommit() {
        return Err(Error::unavailable());
    }
    match req.operation.as_str() {
        "createProvider" | "patchProvider" | "deleteProvider" => catalog::mutate(db, req),
        "migrateProviderScope" => migration::commit(db, req),
        "deleteCredential" => credentials::revoke(db, req),
        "testProvider" | "discoverProviderModels" => jobs::enqueue(db, req),
        "previewProviderScopeMigration" => migration::preview(db, req),
        _ => catalog::read(db, req),
    }
}

pub async fn dispatch(store: &Store, mut req: Call, key: Option<RequestKey>) -> Result<Reply> {
    if !req.epoch.is_empty() && req.epoch != store.epoch() {
        return Err(changed());
    }
    req.epoch = store.epoch().to_owned();
    req.prepared = json!({"profile_root":store.directory().to_string_lossy(),
        "service_limits":req.prepared["service_limits"]});
    match req.operation.as_str() {
        "createCredential" => {
            return credentials::create(store, req, key.ok_or_else(key_required)?).await;
        }
        "getCredential" => return credentials::get(store, req).await,
        "deleteCredential" => return store.write(move |db| handle(db, &req)).await,
        "getProviderIntegration" | "listProviderIntegrations" => {
            return store.read(move |db| handle(db, &req)).await;
        }
        _ => (),
    }
    let (key, saved) = crate::configuration::replay(store, key).await?;
    if let Some(reply) = saved {
        return Ok(reply);
    }
    let (req, ids) = crate::configuration::provider_sources(store, req).await?;
    if matches!(
        req.operation.as_str(),
        "createProvider" | "migrateProviderScope"
    ) && key.is_none()
    {
        return Err(key_required());
    }
    if matches!(
        req.operation.as_str(),
        "createProvider" | "patchProvider" | "deleteProvider" | "migrateProviderScope"
    ) {
        return crate::configuration::provider_write(store, req, key, ids).await;
    }
    crate::configuration::refresh_provider_sources(store, ids).await?;
    match req.operation.as_str() {
        "testProvider" | "discoverProviderModels" => {
            store
                .mutate(req, key.ok_or_else(key_required)?, prepare, handle)
                .await
        }
        _ => store.read(move |db| handle(db, &req)).await,
    }
}

fn key_required() -> Error {
    Error::invalid("An Idempotency-Key is required.")
}

fn invalid(message: &str) -> Error {
    Error::new(422, "invalid_request", message)
}

fn conflict(message: &str) -> Error {
    Error::new(409, "dependency_conflict", message)
}

fn forbidden(message: &str) -> Error {
    Error::new(403, "permission_denied", message)
}

fn unsupported(message: &str) -> Error {
    Error::new(422, "model_capability_unsupported", message)
}

fn digest(value: &Value) -> String {
    let mut canonical = value.clone();
    canonical.sort_all_objects();
    format!(
        "sha256:{}",
        hex::encode(Sha256::digest(canonical.to_string().as_bytes()))
    )
}

fn field<'a>(value: &'a Value, key: &str) -> Result<&'a str> {
    value[key]
        .as_str()
        .filter(|v| !v.is_empty())
        .ok_or_else(|| invalid("A required field is missing."))
}

fn workspace(db: &Connection, id: Option<&str>, active: bool) -> Result<()> {
    let Some(id) = id else {
        return Ok(());
    };
    let archived = db
        .query_row(
            "SELECT archived_at IS NOT NULL FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL",
            [id],
            |r| r.get::<_, bool>(0),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    if active && archived {
        return Err(forbidden(
            "Restore the workspace before using this provider.",
        ));
    }
    Ok(())
}

fn changed() -> Error {
    conflict("The selected provider, credential or configuration changed.")
}

fn fields(value: &Value, allowed: &[&str]) -> Result<()> {
    if !value
        .as_object()
        .is_some_and(|map| !map.is_empty() && map.keys().all(|k| allowed.contains(&k.as_str())))
    {
        return Err(invalid("Supply an object with supported fields."));
    }
    Ok(())
}

fn write_scope(value: &Value) -> Result<Option<&str>> {
    let scope = &value["write_scope"];
    fields(scope, &["scope", "workspace_id"])?;
    match scope["scope"].as_str() {
        Some("user") if scope["workspace_id"].is_null() => Ok(None),
        Some("workspace") => field(scope, "workspace_id").map(Some),
        _ => Err(invalid("Select a valid write scope.")),
    }
}

fn expected(req: &Call, record: &Value) -> Result<i64> {
    let expected = req.version.ok_or_else(|| {
        Error::new(
            428,
            "version_required",
            "A valid If-Match version is required.",
        )
    })?;
    if expected <= 0 || record["version"] != expected {
        return Err(
            Error::new(412, "version_conflict", "The resource version changed.")
                .details(json!({"expected_version":expected,"current_version":record["version"]})),
        );
    }
    Ok(expected)
}

fn publish(
    db: &Connection,
    req: &Call,
    kind: &str,
    resource: &Value,
    version_digest: &str,
) -> Result<()> {
    crate::emit(
        db,
        req,
        "configuration.changed",
        json!({
            "resource_kind":kind, "resource_id":resource["id"],"version":resource["version"],
            "config_digest":version_digest,
        }),
        json!({}),
    )?;
    Ok(())
}

pub(crate) fn activation(definition: &Value, workspace_id: Option<&str>) -> String {
    let mut target = json!({
        "workspace_id":workspace_id,
        "protocol":definition["protocol"],
        "base_url":definition["base_url"],
        "credential_ref":definition["credential_ref"],
        "embedding_base_url":definition["embedding_profile"]["base_url"],
        "embedding_credential_ref":definition["embedding_profile"]["credential_ref"],
    });
    for key in [
        "cloud_identity",
        "kalibr",
        "spendguard",
        "oci",
        "watsonx",
        "bedrock",
        "vertex",
        "abso",
        "azure_openai",
        "shroud",
        "cloudflare",
        "integration_id",
        "sdk_runtime_ref",
    ] {
        if !definition[key].is_null() {
            target[key] = definition[key].clone();
        }
    }
    digest(&target)
}
