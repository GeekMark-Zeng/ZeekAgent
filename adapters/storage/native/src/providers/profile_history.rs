//! Recover an admitted profile only across a continuous series of edits
//! that left the enabled provider and every non-profile field unchanged.
use std::collections::BTreeMap;

use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_models::{Binding, Protocol, ProviderDefinition};

use super::{catalog::Provider, changed, digest};
use crate::Result;

pub(super) fn eligible(cfg: &Value, owner: Option<&str>) -> bool {
    cfg["format"] == "zeek.native-run/1"
        && cfg.get("workspace_id") == Some(&json!(owner))
        && cfg["workflow"].is_null()
        && cfg["historical_boundary"].is_null()
        && cfg["replay_preview_id"].is_null()
        && cfg["parent_agent_binding"].is_null()
        && cfg["mandate"].is_null()
}

pub(super) fn restore(
    db: &Connection,
    live: &Binding,
    cfg: &Value,
    reference: &str,
) -> Result<Binding> {
    let source = live.source();
    let version = cfg["model_revision"]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or_else(changed)?;
    if version >= source.version
        || cfg["model_source_id"] != source.id
        || cfg["model_scope"] != source.workspace_id.as_deref().unwrap_or("")
        || !live.dependencies().is_empty()
        || matches!(
            live.definition().route().protocol,
            Protocol::KalibrRouter | Protocol::Spendguard
        )
    {
        return Err(changed());
    }
    let current = Provider::load(db, &source.id)?;
    let path = super::catalog::path(&current.root, current.owner.as_deref()).ok_or_else(changed)?;
    if current.snapshot["enabled"] != true
        || current.snapshot["version"] != source.version
        || !std::path::Path::new(&path).is_absolute()
        || current.snapshot["source"]["path"] != path
        || current.snapshot["definition"] != *live.definition().as_json()
    {
        return Err(changed());
    }
    let mut statement = db.prepare_cached(
        "SELECT version,deleted,snapshot_json FROM zeek_provider_versions
         WHERE provider_id=? AND version BETWEEN ? AND ? ORDER BY version",
    )?;
    let mut rows = statement.query(params![source.id, version, source.version])?;
    let mut next = version;
    let mut original = None;
    while let Some(row) = rows.next()? {
        if row.get::<_, u64>(0)? != next || row.get::<_, bool>(1)? {
            return Err(changed());
        }
        let raw: String = row.get(2)?;
        let stored: Value = serde_json::from_str(&raw)?;
        let mut expected = current.snapshot.clone();
        expected["version"] = json!(next);
        expected["updated_at"] = stored["updated_at"].clone();
        expected["definition"]["model_profiles"] = stored["definition"]["model_profiles"].clone();
        // Recompute the source digest using the *current* entry identity.
        // This also rejects a changed file alias, even if later restored.
        let mut entry = current.entry.clone();
        entry["definition"] = expected["definition"].clone();
        expected["source"]["digest"] = json!(digest(&entry));
        if stored != expected || (next == source.version && stored != current.snapshot) {
            return Err(changed());
        }
        let definition = ProviderDefinition::parse(&stored["definition"]).map_err(|_| changed())?;
        if next == version {
            original = Some(definition);
        }
        next = next.checked_add(1).ok_or_else(changed)?;
    }
    if next.checked_sub(1) != Some(source.version) {
        return Err(changed());
    }
    let mut admitted = source.clone();
    admitted.version = version;
    let (_, name) = reference.split_once('/').ok_or_else(changed)?;
    let binding = Binding::freeze(original.ok_or_else(changed)?, admitted, Some(name))
        .and_then(|b| b.selected(reference, BTreeMap::new()))
        .map_err(|_| changed())?;
    if cfg["model_binding_digest"] != format!("sha256:{}", hex::encode(binding.fingerprint())) {
        return Err(changed());
    }
    Ok(binding)
}
