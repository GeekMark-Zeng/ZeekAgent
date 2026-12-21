//! Offline projection of source-bound provider definitions. Credentials remain
//! encrypted and neither adapter routes nor network calls run during migration.
use super::{
    activation,
    catalog::{Provider, identity, path},
    changed, digest, field,
};
use crate::Result;
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::path::Path;
use zeekagent_models::ProviderDefinition;

pub(crate) fn restore_provider(
    db: &Connection,
    retained: &Value,
    mut entry: Value,
    mut snapshot: Value,
    root: &Path,
    deleted: bool,
) -> Result<()> {
    let owner = retained["workspace_id"].as_str();
    let id = field(retained, "id")?;
    let version = retained["version"]
        .as_i64()
        .filter(|v| *v > 0)
        .ok_or_else(changed)?;
    let name = field(retained, "source_key")?;
    let old = &entry["definition"];
    let scope = if owner.is_some() {
        "workspace_zeek"
    } else {
        "user_zeek"
    };
    let authorized = snapshot["enabled"].as_bool().ok_or_else(changed)?;
    if identity(owner, &entry)? != id
        || snapshot["id"] != id
        || snapshot["version"] != version
        || snapshot["definition"] != *old
        || old["name"] != name
        || snapshot["source"]["scope"] != scope
        || snapshot["source"]["scope_id"] != retained["workspace_id"]
        || !entry["enabled"].is_boolean()
        || !entry.as_object().is_some_and(|fields| {
            fields
                .keys()
                .all(|name| matches!(name.as_str(), "id" | "definition" | "enabled"))
        })
        || authorized && (entry["enabled"] != true || deleted)
        || authorized && owner.is_some() && retained["activation_digest"] != activation(old, owner)
    {
        return Err(changed());
    }
    let root = root.to_str().ok_or_else(changed)?;
    let definition = ProviderDefinition::parse(old).map_err(|_| changed())?;
    let normalized = definition.as_json();
    if authorized && owner.is_some() && activation(old, owner) != activation(normalized, owner) {
        return Err(changed());
    }
    let blocker = definition.restriction();
    let enabled = authorized && blocker.is_none();
    if let Some(reason) = blocker {
        snapshot["diagnostics"] = json!([{"code":"model_capability_unsupported","message":reason.message(),"severity":"error"}]);
    }
    let grant = enabled.then(|| activation(normalized, owner));
    entry["definition"] = normalized.clone();
    snapshot["enabled"] = json!(enabled);
    snapshot["source"]["path"] = json!(path(root, owner));
    snapshot["source"]["digest"] = json!(digest(&entry));
    snapshot["definition"] = normalized.clone();
    let record = Provider {
        id: id.into(),
        root: root.into(),
        owner: owner.map(str::to_owned),
        entry,
        snapshot,
    };
    if !deleted {
        for alias in record.aliases()? {
            if db
                .prepare_cached(
                    "SELECT 1 FROM zeek_providers WHERE deleted=0 AND workspace_id IS ?
                AND ? IN (id,source_key,json_extract(entry_json,'$.id'))",
                )?
                .exists(params![owner, alias])?
            {
                return Err(changed());
            }
        }
    }
    db.execute(
        "INSERT INTO zeek_providers(id,version,created_at,updated_at,root,workspace_id,source_key,entry_json,
         activation_digest,deleted,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        params![id,version,field(retained,"created_at")?,field(retained,"updated_at")?,root,owner,name,
            record.entry.to_string(),grant,deleted,record.snapshot.to_string()]
    )?;
    record.replace_bindings(db, &definition, version, enabled, deleted)?;
    db.execute(
        "INSERT INTO zeek_provider_versions(provider_id,version,deleted,snapshot_json) VALUES(?,?,?,?)",
        params![id,version,deleted,record.snapshot.to_string()]
    )?;
    Ok(())
}
