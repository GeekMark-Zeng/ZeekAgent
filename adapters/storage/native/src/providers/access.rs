use std::{borrow::Cow, collections::BTreeMap, sync::Arc};

use rusqlite::{Connection, params};
use serde_json::Value;
use zeekagent_credentials::Kind;
use zeekagent_models::{
    Binding, Protocol, ProviderDefinition, ProviderSource,
    catalog::AuthScheme,
    client::{Access, Material, Purpose},
};

use super::{
    activation, changed, conflict, forbidden, invalid, secrets::Credential, unsupported, workspace,
};
use crate::{Error, Result, Store, execution::Lease};

fn selector(value: &str) -> Result<String> {
    let mut output = Vec::with_capacity(value.len());
    let mut input = value.bytes();
    while let Some(byte) = input.next() {
        if byte != b'%' {
            output.push(byte);
            continue;
        }
        let mut digit = || {
            input
                .next()
                .and_then(|v| (v as char).to_digit(16))
                .ok_or_else(|| invalid("Invalid encoded provider reference."))
        };
        output.push((digit()? * 16 + digit()?) as u8);
    }
    String::from_utf8(output).map_err(|_| invalid("Invalid encoded provider reference."))
}

/// Decode the provider component exactly once. The remainder of a model
/// reference is opaque and must never be unescaped during a move.
pub(super) fn decoded(key: &str) -> Result<Cow<'_, str>> {
    if !key.contains('%') {
        return Ok(Cow::Borrowed(key));
    }
    let name = selector(key)?;
    if name.chars().any(|c| c == '/' || c.is_control())
        || name
            .as_bytes()
            .windows(3)
            .any(|w| w[0] == b'%' && w[1].is_ascii_hexdigit() && w[2].is_ascii_hexdigit())
    {
        return Err(invalid("Invalid encoded provider reference."));
    }
    Ok(Cow::Owned(name))
}

pub(super) fn id_collision(key: &str, first: &str, other: &str) -> bool {
    first != other && (key == first || key == other)
}

fn provider_key<'a>(db: &Connection, owner: Option<&str>, key: &'a str) -> Result<Cow<'a, str>> {
    let name = decoded(key)?;
    // A literal key in either visible layer must not become a route to
    // another service because a saved reference resembles a URI escape.
    if name != key && db.prepare_cached(
        "SELECT 1 FROM zeek_providers WHERE deleted=0 AND (workspace_id IS NULL OR workspace_id=?1)
           AND ?2 IN (id,source_key,json_extract(entry_json,'$.id'))"
    )?.exists(params![owner,key])? {
        return Err(conflict("The encoded provider reference is ambiguous."));
    }
    Ok(name)
}

/// The catalog indexes source aliases in their original spelling. Look up
/// that key while preserving the user's reference and the entire model ID.
pub(crate) fn model_index<'a>(
    db: &Connection,
    owner: Option<&str>,
    reference: &'a str,
) -> Result<Cow<'a, str>> {
    let Some((key, model)) = reference.split_once('/') else {
        return Ok(Cow::Borrowed(reference));
    };
    match provider_key(db, owner, key)? {
        Cow::Borrowed(_) => Ok(Cow::Borrowed(reference)),
        Cow::Owned(name) => Ok(Cow::Owned(format!("{name}/{model}"))),
    }
}

/// Resolve the provider before looking at the profile. A disabled or incomplete workspace
/// override cannot fall back to a like-named provider outside the workspace.
fn resolve(
    db: &Connection,
    owner: Option<&str>,
    key: &str,
    selected: Option<&str>,
    allow_wrapper: bool,
) -> Result<Binding> {
    crate::configuration::unlocked(db, "")?;
    if let Some(owner) = owner {
        crate::configuration::unlocked(db, owner)?;
    }
    let mut query = db.prepare_cached(
        "SELECT id,version,workspace_id,entry_json,activation_digest,snapshot_json
         FROM zeek_providers
         WHERE deleted=0 AND (workspace_id IS NULL OR workspace_id=?1)
           AND (id=?2 OR source_key=?2 OR json_extract(entry_json,'$.id')=?2)
         ORDER BY workspace_id IS NOT NULL",
    )?;
    let mut rows = query.query(params![owner, key])?;
    let mut found = None;
    while let Some(row) = rows.next()? {
        let workspace_id: Option<String> = row.get(2)?;
        let id: String = row.get(0)?;
        if matches!(&found,Some((ProviderSource{id:other,workspace_id:ws,..},_,_,_))
            if ws == &workspace_id || id_collision(key,other,&id))
        {
            return Err(conflict("The provider reference is ambiguous."));
        }
        found = Some((
            ProviderSource {
                id,
                version: row.get(1)?,
                workspace_id,
            },
            row.get::<_, String>(3)?,
            row.get::<_, Option<String>>(4)?,
            row.get::<_, String>(5)?,
        ));
    }
    let (source, entry, digest, snapshot) = found.ok_or_else(Error::missing)?;
    let entry: Value = serde_json::from_str(&entry)?;
    let snapshot: Value = serde_json::from_str(&snapshot)?;
    let raw = &entry["definition"];
    if snapshot["id"] != source.id
        || snapshot["version"] != source.version
        || snapshot["source"]["scope_id"].as_str() != source.workspace_id.as_deref()
        || snapshot["definition"] != *raw
    {
        return Err(changed());
    }
    let definition =
        ProviderDefinition::parse(raw).map_err(|_| invalid("Invalid provider configuration."))?;
    if let Some(reason) = definition.restriction() {
        return Err(unsupported(reason.message()));
    }
    if source.workspace_id.is_some()
        && digest != Some(activation(raw, source.workspace_id.as_deref()))
    {
        return Err(forbidden(
            "Enable this workspace provider explicitly for this target and credential.",
        ));
    }
    if entry["enabled"] != true || snapshot["enabled"] != true {
        return Err(Error::new(
            503,
            "dependency_unavailable",
            "Enable the selected provider first.",
        )
        .details(serde_json::json!({"reason":"provider_disabled"})));
    }
    if !allow_wrapper
        && matches!(
            definition.route().protocol,
            Protocol::Spendguard | Protocol::KalibrRouter
        )
    {
        return Err(conflict("Nested model wrappers are not supported."));
    }
    let name = selected
        .map(|reference| {
            reference
                .split_once('/')
                .map(|v| v.1)
                .ok_or_else(|| invalid("Use provider/model for a model reference."))
        })
        .transpose()?;
    let frozen = Binding::freeze(definition, source, name).map_err(|_| Error::missing())?;
    let Some(reference) = selected else {
        return Ok(frozen);
    };
    let mut dependencies = BTreeMap::new();
    if let Some(paths) = raw["kalibr"]["paths"].as_object() {
        for (label, target) in paths {
            let path = target.as_str().ok_or_else(changed)?;
            dependencies.insert(label.clone(), load_model(db, owner, path, false)?);
        }
    } else if let Some(target) = raw["spendguard"]["model_ref"].as_str() {
        dependencies.insert("inner".into(), load_model(db, owner, target, false)?);
    }
    frozen
        .selected(reference, dependencies)
        .map_err(|_| unsupported("The model wrapper exceeds its target capabilities."))
}

fn load_model(
    db: &Connection,
    owner: Option<&str>,
    reference: &str,
    wrappers: bool,
) -> Result<Binding> {
    let (key, _) = reference
        .split_once('/')
        .filter(|(key, name)| !key.is_empty() && !name.is_empty())
        .ok_or_else(|| invalid("Use provider/model for a model reference."))?;
    resolve(
        db,
        owner,
        &provider_key(db, owner, key)?,
        Some(reference),
        wrappers,
    )
}

pub fn load_binding(db: &Connection, owner: Option<&str>, reference: &str) -> Result<Binding> {
    workspace(db, owner, true)?;
    load_model(db, owner, reference, true)
}

/// The current alias resolution, enablement, scope and credential checks are
/// mandatory even when an admitted turn retains an older model profile.
pub(crate) fn admitted_binding(
    db: &Connection,
    owner: Option<&str>,
    cfg: &Value,
) -> Result<Binding> {
    let reference = cfg["model_ref"].as_str().ok_or_else(changed)?;
    // A missing workspace must not be mistaken for an unlisted model.
    workspace(db, owner, true)?;
    let live = load_model(db, owner, reference, true);
    if live
        .as_ref()
        .is_ok_and(|b| cfg["model_revision"] == b.source().version)
        || !super::profile_history::eligible(cfg, owner)
    {
        return live;
    }
    let current = match live {
        Ok(current) => current,
        Err(error) if error.status == 404 => {
            // The model may have been unlisted. Resolve the original reference
            // again without selecting a model. No fallback to another source.
            let (key, _) = reference.split_once('/').ok_or_else(changed)?;
            resolve(db, owner, &provider_key(db, owner, key)?, None, false)?
        }
        Err(error) => return Err(error),
    };
    super::profile_history::restore(db, &current, cfg, reference)
}

/// Apply one session's choice after resolving its versioned route. An omitted
/// or reset choice uses the provider profile, including its own default.
pub(crate) fn with_effort(binding: Binding, effort: &Value) -> Result<Binding> {
    if effort.is_null() {
        return Ok(binding);
    }
    let model = binding.model().ok_or_else(changed)?;
    effort
        .as_str()
        .and_then(|name| binding.with_reasoning_effort(name).ok())
        .ok_or_else(|| {
            invalid("The selected model does not support the requested reasoning effort.").details(
                serde_json::json!({"reason":"reasoning_effort_unsupported","field":"reasoning_effort",
                    "model_ref":binding.model_ref(),"reasoning":model.reasoning,
                    "allowed_levels":model.reasoning_effort_levels}),
            )
        })
}

/// Memory embeddings always use the user-selected provider. A project
/// cannot redirect private queries to a like-named workspace provider.
pub(crate) fn load_embedding(db: &Connection, reference: &str) -> Result<Binding> {
    let binding = resolve(db, None, &provider_key(db, None, reference)?, None, false)?;
    if binding.source().workspace_id.is_some() || binding.definition().embedding().is_none() {
        return Err(unsupported(
            "The selected user provider has no embedding profile.",
        ));
    }
    validate_credentials(db, &binding, Purpose::Embedding)?;
    Ok(binding)
}

pub(super) fn load_provider(db: &Connection, owner: Option<&str>, id: &str) -> Result<Binding> {
    workspace(db, owner, true)?;
    let target = resolve(db, owner, id, None, true)?;
    if target.source().id != id || target.source().workspace_id.as_deref() != owner {
        return Err(forbidden("The provider belongs to another source."));
    }
    Ok(target)
}

fn target(binding: &Binding, purpose: Purpose) -> Result<(Option<&str>, AuthScheme)> {
    let def = binding.definition();
    match purpose {
        Purpose::Embedding => {
            let profile = def
                .embedding()
                .ok_or_else(|| unsupported("No configured embedding profile."))?;
            Ok((
                profile.credential_ref.as_deref(),
                AuthScheme::AuthorizationBearer,
            ))
        }
        Purpose::Inference if binding.model().is_none() => Err(changed()),
        Purpose::Discovery if !super::jobs::discoverable(binding) => {
            Err(unsupported("Discovery requires separate access."))
        }
        Purpose::Inference | Purpose::Discovery => Ok((def.credential_ref(), def.route().auth)),
    }
}

pub(super) fn validate_credentials(
    db: &Connection,
    binding: &Binding,
    purpose: Purpose,
) -> Result<()> {
    let (reference, _) = target(binding, purpose)?;
    if let Some(id) = reference {
        Credential::require(
            db,
            id,
            Kind::ProviderApiKey,
            binding.source().workspace_id.as_deref(),
        )?;
    }
    for child in binding.dependencies().values() {
        validate_credentials(db, child, Purpose::Inference)?;
    }
    Ok(())
}

fn authorized(
    db: &Connection,
    binding: &Binding,
    owner: Option<&str>,
    purpose: Purpose,
    run: Option<&Lease>,
) -> Result<Option<Credential>> {
    let current = if let Some(run) = run
        && purpose == Purpose::Inference
        && run.workspace_id.as_deref() == owner
        && binding.model_ref().as_deref() == run.configuration["model_ref"].as_str()
    {
        admitted_binding(db, owner, &run.configuration)?
    } else if let Some(reference) = binding.model_ref() {
        load_binding(db, owner, &reference)?
    } else {
        load_provider(db, owner, &binding.source().id)?
    };
    if current.fingerprint() != binding.fingerprint() {
        return Err(changed());
    }
    let (reference, _) = target(&current, purpose)?;
    reference
        .map(|id| {
            Credential::require(
                db,
                id,
                Kind::ProviderApiKey,
                current.source().workspace_id.as_deref(),
            )
        })
        .transpose()
}

/// Recheck in the caller's admission transaction immediately before recording the attempt.
pub fn verify_access(
    db: &Connection,
    binding: &Binding,
    workspace_id: Option<&str>,
    purpose: Purpose,
    credential_revision: u64,
) -> Result<()> {
    verify_for_run(
        db,
        binding,
        workspace_id,
        purpose,
        credential_revision,
        None,
    )
}

pub(crate) fn verify_for_run(
    db: &Connection,
    binding: &Binding,
    workspace_id: Option<&str>,
    purpose: Purpose,
    credential_revision: u64,
    run: Option<&Lease>,
) -> Result<()> {
    match authorized(db, binding, workspace_id, purpose, run)? {
        Some(record) => record.check_revision(credential_revision),
        None if credential_revision == 0 => Ok(()),
        None => Err(changed()),
    }
}

/// Resolve outside the write transaction. A separately admitted attempt must still
/// compare the current provider, generation, run policy and credential revision.
pub async fn resolve_credential(store: &Store, access: &Access<'_>) -> Result<Material> {
    resolve_for_run(store, access, None).await
}

pub(crate) async fn resolve_for_run(
    store: &Store,
    access: &Access<'_>,
    run: Option<Arc<Lease>>,
) -> Result<Material> {
    let binding = access.binding.clone();
    let purpose = access.purpose;
    if target(&binding, purpose)? != (access.credential_ref, access.auth) {
        return Err(forbidden(
            "The request does not match its credential binding.",
        ));
    }
    let owner = access.invocation.workspace_id.clone();
    crate::configuration::refresh(store, owner.as_deref()).await?;
    let record = store
        .read(move |db| authorized(db, &binding, owner.as_deref(), purpose, run.as_deref()))
        .await?;
    let Some(record) = record else {
        if purpose == Purpose::Embedding {
            return Ok(Material::anonymous());
        }
        return super::profile::resolve(access.binding).await;
    };
    tokio::task::spawn_blocking(move || {
        let token = record
            .open()?
            .into_token()
            .map_err(super::secrets::credential_error)?;
        Ok(Material::protected(token, record.revision))
    })
    .await
    .map_err(|_| Error::unavailable())?
}
