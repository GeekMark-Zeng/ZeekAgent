//! Import only a verified offline transfer. The retained source rows are immutable.
//! This projection does not open a keyring, inspect environment values, contact a
//! provider, execute a helper or grant trust to an imported MCP connection.
use super::{document, files, resources, validation};
use crate::{Error, Result, providers, settings};
use base64::{Engine as _, engine::general_purpose::STANDARD};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{collections::BTreeSet, path::Path};
use zeekagent_domain::strict_json;

#[cfg(test)]
mod tests;

/// Rebind only current user-scope file locations after moving an offline
/// candidate. Never rewrite a workspace root, an approval or retained evidence.
pub(crate) fn relocate_profile(db: &Connection, profile: &Path) -> Result<()> {
    if db.is_autocommit()
        || !profile.is_absolute()
        || profile
            .components()
            .any(|v| matches!(v, std::path::Component::ParentDir))
        || db
            .prepare_cached("SELECT 1 FROM zeek_configuration_pending")?
            .exists([])?
    {
        return Err(bad());
    }
    resources::installations::history::relocate(db, profile)?;
    let root = profile.to_str().ok_or_else(bad)?;
    let config = profile.join("config.yaml");
    let source = config.to_str().ok_or_else(bad)?;
    db.execute(
        "UPDATE zeek_providers SET root=?1,snapshot_json=json_set(snapshot_json,'$.source.path',?2)
        WHERE workspace_id IS NULL AND json_extract(snapshot_json,'$.source.scope')='user_zeek'",
        params![root, source],
    )?;
    let mut query = db.prepare_cached(
        "SELECT id,layer,relative_path FROM zeek_config_resources
        WHERE owner='' AND layer IN ('user_common','user_zeek')",
    )?;
    let rows = query
        .query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
            ))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (id, scope, relative) in rows {
        for part in relative.split('/') {
            files::normal(part)?;
        }
        let directory = if scope == "user_common" {
            profile.join("home")
        } else {
            profile.to_owned()
        };
        let path = directory.join(relative);
        db.execute("UPDATE zeek_config_resources SET snapshot_json=json_set(snapshot_json,'$.source.path',?)
            WHERE id=?",params![resources::public_path(&path)?,id])?;
    }
    let mut query =
        db.prepare_cached("SELECT scope,layer_json,view_json FROM zeek_configuration_sources")?;
    let rows = query
        .query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
            ))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (scope, one, all) in rows {
        let mut layer: Value = serde_json::from_str(&one)?;
        let mut view: Value = serde_json::from_str(&all)?;
        let mut items = vec![&mut layer];
        items.extend(view["source_layers"].as_array_mut().ok_or_else(bad)?);
        for item in items {
            if item["scope"] == "user_zeek" && item["scope_id"].is_null() {
                item["path"] = json!(source)
            }
        }
        db.execute(
            "UPDATE zeek_configuration_sources SET layer_json=?,view_json=? WHERE scope=?",
            params![layer.to_string(), view.to_string(), scope],
        )?;
    }
    Ok(())
}

fn bad() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The historical configuration could not be verified.",
    )
}

fn text<'a>(item: &'a Value, key: &str) -> Result<&'a str> {
    item[key].as_str().filter(|s| !s.is_empty()).ok_or_else(bad)
}

fn integer(item: &Value, key: &str) -> Result<i64> {
    item[key].as_i64().filter(|v| *v > 0).ok_or_else(bad)
}

fn boolean(value: &Value) -> Result<bool> {
    match value {
        Value::Bool(v) => Ok(*v),
        v if v == 0 => Ok(false),
        v if v == 1 => Ok(true),
        _ => Err(bad()),
    }
}

fn payload(item: &Value, key: &str) -> Result<Value> {
    strict_json(text(item, key)?).map_err(|_| bad())
}

use crate::history::retained;

fn owner<'a>(db: &Connection, item: &'a Value, key: &str) -> Result<Option<&'a str>> {
    if item[key].is_null() {
        return Ok(None);
    }
    let value = text(item, key)?;
    if !db
        .prepare_cached("SELECT 1 FROM zeek_workspaces WHERE id=?")?
        .exists([value])?
    {
        return Err(bad());
    }
    Ok(Some(value))
}

fn identity(item: &Value, snapshot: &Value) -> Result<()> {
    if text(item, "id")? != text(snapshot, "id")?
        || integer(item, "version")? != integer(snapshot, "version")?
    {
        return Err(bad());
    }
    Ok(())
}

fn master(db: &Connection, issues: &mut BTreeSet<String>) -> Result<Option<String>> {
    let mut current = None;
    let mut initialized = false;
    retained(db, "zeek_service_meta", |row| {
        match row["key"].as_str() {
            Some("credential_master_key_id") => {
                let id = payload(&row, "value_json")?;
                let key = id.as_str().ok_or_else(bad)?;
                if !key
                    .strip_prefix("master_")
                    .is_some_and(|v| v.len() == 32 && v.bytes().all(|b| b.is_ascii_hexdigit()))
                    || current.replace(key.to_owned()).is_some()
                {
                    return Err(bad());
                }
            }
            Some("credential_master_key_initialized") => {
                initialized = boolean(&payload(&row, "value_json")?)?
            }
            _ => (),
        }
        Ok(())
    })?;
    if initialized {
        if let Some(key) = &current {
            db.execute(
                "INSERT INTO zeek_credential_vault(id,key_id,initialized) VALUES(1,?,1)",
                [key],
            )?;
            return Ok(current);
        }
        issues.insert("unresolved_credentials".into());
    }
    Ok(None)
}

fn credentials(db: &Connection, issues: &mut BTreeSet<String>) -> Result<()> {
    let key = master(db, issues)?;
    retained(db, "zeek_credentials", |row| {
        let body = payload(&row, "snapshot_json")?;
        identity(&row, &body)?;
        validation::check("Credential", &body)?;
        let workspace = owner(db, &row, "workspace_id")?;
        let scope = if workspace.is_some() {
            "workspace"
        } else {
            "user"
        };
        let revoked = row["revoked_at"].as_str();
        if row["scope"] != scope
            || row["source"] != body["source"]
            || row["kind"] != body["kind"]
            || row["env_var"] != body["env_var"]
            || row["format_version"] != 1
            || (!row["revoked_at"].is_null() && revoked.is_none())
            || revoked.is_some() != (body["status"] == "revoked")
        {
            return Err(bad());
        }
        let source = text(&row, "source")?;
        let env = row["env_var"].as_str();
        let source_key = row["key_id"].as_str();
        let encrypted = if source == "system_keyring" {
            if env.is_some() {
                return Err(bad());
            }
            if revoked.is_none() {
                if source_key.is_none() || source_key != key.as_deref() {
                    issues.insert("unresolved_credentials".into());
                    return Ok(());
                }
                let bytes = STANDARD
                    .decode(text(&row["ciphertext"], "$bytes")?)
                    .map_err(|_| bad())?;
                if bytes.is_empty() {
                    return Err(bad());
                }
                Some(bytes)
            } else {
                None
            }
        } else if source == "env"
            && row["ciphertext"].is_null()
            && source_key.is_none()
            && env.is_some_and(zeekagent_credentials::valid_variable)
        {
            None
        } else {
            return Err(bad());
        };
        db.execute(
            "INSERT INTO zeek_credentials(id,version,created_at,updated_at,source,kind,scope,workspace_id,
             env_var,key_id,format_version,ciphertext,snapshot_json,revoked_at) VALUES(?,?,?,?,?,?,?,?,?,?,1,?,?,?)",
            params![text(&row,"id")?,integer(&row,"version")?,text(&row,"created_at")?,text(&row,"updated_at")?,
                source,text(&row,"kind")?,scope,workspace,env,source_key,encrypted,body.to_string(),revoked]
        )?;
        Ok(())
    })
}

fn provider_integrity(
    db: &Connection,
    item: &Value,
    workspace: Option<&str>,
    issues: &mut BTreeSet<String>,
) -> Result<()> {
    for reference in ["/credential_ref", "/embedding_profile/credential_ref"] {
        if let Some(id) = item.pointer(reference).and_then(Value::as_str)
            && !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_credentials WHERE id=? AND kind='provider_api_key'
                AND revoked_at IS NULL AND (workspace_id IS NULL OR workspace_id=?)",
                )?
                .exists(params![id, workspace])?
        {
            issues.insert("unresolved_credentials".into());
        }
    }
    Ok(())
}

fn providers(db: &Connection, profile: &Path, issues: &mut BTreeSet<String>) -> Result<()> {
    retained(db, "zeek_providers", |row| {
        let workspace = owner(db, &row, "workspace_id")?;
        let mut root = profile.to_owned();
        if let Some(ws) = workspace {
            let registered: String = db.query_row(
                "SELECT canonical_root FROM zeek_workspaces WHERE id=?",
                [ws],
                |r| r.get(0),
            )?;
            if Path::new(&registered) != Path::new(text(&row, "root")?) {
                return Err(bad());
            }
            root = registered.into();
        }
        let deleted = boolean(&row["deleted"])?;
        let entry = payload(&row, "entry_json")?;
        let snapshot = payload(&row, "snapshot_json")?;
        identity(&row, &snapshot)?;
        if snapshot["enabled"] == true && !deleted {
            if workspace.is_none()
                && !db
                    .prepare_cached("SELECT 1 FROM zeek_history_objects WHERE path='config.yaml'")?
                    .exists([])?
            {
                issues.insert("missing_provider_source".into());
            }
            provider_integrity(db, &entry["definition"], workspace, issues)?;
        }
        if zeekagent_models::ProviderDefinition::parse(&entry["definition"]).is_err() {
            issues.insert("unsupported_provider_definition".into());
            return Ok(());
        }
        providers::restore_provider(db, &row, entry, snapshot, &root, deleted)
    })?;
    retained(db, "zeek_provider_versions", |row| {
        let id = text(&row, "provider_id")?;
        let version = integer(&row, "version")?;
        let snapshot = payload(&row, "snapshot_json")?;
        if snapshot["id"] != id || snapshot["version"] != version {
            return Err(bad());
        }
        let current: Option<(i64, Option<String>)> = db
            .query_row(
                "SELECT version,workspace_id FROM zeek_providers WHERE id=?",
                [id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        let Some((newest, scope)) = current else {
            issues.insert("missing_model_binding".into());
            return Ok(());
        };
        if newest < version || snapshot["source"]["scope_id"] != json!(scope) {
            return Err(bad());
        }
        if newest > version {
            db.execute("INSERT INTO zeek_provider_versions(provider_id,version,deleted,snapshot_json) VALUES(?,?,0,?)",
                params![id,version,snapshot.to_string()])?;
        }
        Ok(())
    })?;
    retained(db, "zeek_model_discoveries", |row| {
        let id = text(&row, "provider_id")?;
        let data = payload(&row, "result_json")?;
        if data["provider_id"] != id || !data["models"].is_array() {
            return Err(bad());
        }
        if db.execute(
            "INSERT INTO zeek_model_discoveries(provider_id,target_digest,job_ordinal,result_json)
            SELECT id,?,?,? FROM zeek_providers WHERE id=?",
            params![
                text(&row, "target_digest")?,
                integer(&row, "job_ordinal")?,
                data.to_string(),
                id
            ],
        )? == 0
        {
            issues.insert("missing_model_binding".into());
        }
        Ok(())
    })
}

fn resource_catalog(db: &Connection, profile: &Path, issues: &mut BTreeSet<String>) -> Result<()> {
    retained(db, "zeek_resource_catalog", |row| {
        let kind = text(&row, "kind")?;
        if kind == "workflow" {
            return Ok(());
        }
        if !matches!(kind, "agent" | "skill" | "mcp") {
            issues.insert("unsupported_resource_kind".into());
            return Ok(());
        }
        let id = text(&row, "id")?;
        let name = text(&row, "source_key")?;
        let workspace = owner(db, &row, "workspace_id")?;
        let scope = text(&row, "source_scope")?;
        let deleted = boolean(&row["deleted"])?;
        let enabled = if row["enabled_override"].is_null() {
            None
        } else {
            Some(boolean(&row["enabled_override"])?)
        };
        let mut snapshot = payload(&row, "snapshot_json")?;
        identity(&row, &snapshot)?;
        if snapshot["source"]["scope"] != scope
            || snapshot["source"]["scope_id"] != row["workspace_id"]
            || snapshot["source"]["digest"] != row["source_digest"]
            || !matches!(
                scope,
                "builtin"
                    | "plugin"
                    | "user_zeek"
                    | "user_common"
                    | "workspace_zeek"
                    | "workspace_common"
            )
            || scope.starts_with("workspace_") != workspace.is_some() && scope != "plugin"
            || scope != "plugin" && kind != "mcp" && snapshot["definition"]["name"] != name
            || kind == "mcp" && snapshot["name"] != name
            || snapshot["enabled"] == true && (deleted || enabled == Some(false))
        {
            return Err(bad());
        }
        if kind == "agent" && resources::agent_identity(name, scope, workspace)? != id {
            return Err(bad());
        }
        let mut relative = row["relative_path"].as_str().map(str::to_owned);
        if scope == "builtin" {
            if !db.prepare_cached("SELECT 1 FROM zeek_config_resources WHERE id=? AND kind=? AND layer='builtin' AND name=?")?
                .exists(params![id,kind,name])?{
                issues.insert("missing_builtin_resource".into());return Ok(())
            }
            db.execute("DELETE FROM zeek_resource_versions WHERE id=?", [id])?;
            db.execute("DELETE FROM zeek_config_resources WHERE id=?", [id])?;
            relative = None;
            snapshot["source"]["path"] = Value::Null;
        } else if scope != "plugin" {
            let mut root = profile.to_path_buf();
            if let Some(ws) = workspace {
                root = db
                    .query_row(
                        "SELECT canonical_root FROM zeek_workspaces WHERE id=?",
                        [ws],
                        |r| r.get::<_, String>(0),
                    )?
                    .into();
            } else if scope == "user_common" {
                root.push("home");
            }
            let raw = relative.as_deref().ok_or_else(bad)?;
            for part in raw.split('/') {
                files::normal(part)?;
            }
            let expected = if kind == "skill" {
                let prefix = if scope.ends_with("_common") {
                    ".agents/skills"
                } else if workspace.is_some() {
                    ".zeek/skills"
                } else {
                    "skills"
                };
                if raw != format!("{name}/SKILL.md") {
                    return Err(bad());
                }
                format!("{prefix}/{raw}")
            } else {
                let source = if workspace.is_some() { ".zeek/" } else { "" };
                if kind == "agent"
                    && (!raw.starts_with(&format!("{source}agents/"))
                        || !matches!(raw.rsplit('.').next(), Some("yaml" | "yml")))
                    || kind == "mcp" && raw != format!("{source}mcp.json")
                {
                    return Err(bad());
                }
                raw.to_owned()
            };
            // Use the same display path as live discovery. A different
            // Windows prefix alone must not supersede the recovered actor.
            snapshot["source"]["path"] = json!(resources::public_path(&root.join(&expected))?);
            relative = Some(expected);
        }
        let blocked = kind == "mcp" || scope == "plugin" || scope == "user_common";
        if blocked {
            snapshot["enabled"] = json!(false);
        }
        db.execute("INSERT INTO zeek_config_resources(id,kind,owner,layer,name,relative_path,enabled_override,
            deleted,blocked,version,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            params![id,kind,workspace.unwrap_or(""),scope,name,relative,enabled,deleted,blocked,
                integer(&row,"version")?,snapshot.to_string()])?;
        db.execute("INSERT INTO zeek_resource_versions(id,version,deleted,blocked,snapshot_json) VALUES(?,?,?,?,?)",
            params![id,integer(&row,"version")?,deleted,blocked,snapshot.to_string()])?;
        Ok(())
    })?;
    retained(db, "zeek_resource_versions", |row| {
        let id = text(&row, "resource_id")?;
        let current: Option<(i64, String, String)> = db
            .query_row(
                "SELECT version,owner,layer FROM zeek_config_resources WHERE id=?",
                [id],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )
            .optional()?;
        let Some((newest, scope, layer)) = current else {
            return Ok(());
        };
        let version = integer(&row, "version")?;
        let snapshot = payload(&row, "snapshot_json")?;
        if snapshot["id"] != id
            || snapshot["version"] != version
            || version > newest
            || snapshot["source"]["scope_id"].as_str().unwrap_or_default() != scope
            || snapshot["source"]["scope"] != layer
        {
            return Err(bad());
        }
        if version < newest {
            db.execute("INSERT INTO zeek_resource_versions(id,version,deleted,blocked,snapshot_json) VALUES(?,?,0,0,?)",
                params![id,version,snapshot.to_string()])?;
        }
        Ok(())
    })?;
    retained(db, "zeek_oauth_credentials", |row| {
        let server = text(&row, "server_id")?;
        let supported = db
            .prepare_cached("SELECT 1 FROM zeek_config_resources WHERE kind='mcp' AND id=?")?
            .exists([server])?;
        if !supported
            || !row["token_credential_id"].is_null()
            || !row["client_credential_id"].is_null()
        {
            issues.insert("oauth_reauthorization_required".into());
        }
        Ok(())
    })
}

/// Legacy versions carry provider_id, not workspace_id. Only a verified
/// project owner can exclude a version from the user catalog. An orphan
/// must never become permission to repopulate a missing user provider.
fn user_index(db: &Connection) -> Result<bool> {
    Ok(db
        .prepare_cached(
            "SELECT 1 FROM zeek_providers WHERE workspace_id IS NULL
         UNION ALL SELECT 1 FROM zeek_history_rows WHERE table_name='zeek_providers'
           AND json_extract(entity_json,'$.workspace_id') IS NULL
         UNION ALL SELECT 1 FROM zeek_history_rows h WHERE table_name='zeek_provider_versions'
           AND NOT EXISTS (SELECT 1 FROM zeek_providers p
             WHERE p.id=json_extract(h.entity_json,'$.provider_id') AND p.workspace_id IS NOT NULL)
         LIMIT 1",
        )?
        .exists([])?)
}

fn archived_models(db: &Connection, root: &Path) -> Result<Option<Value>> {
    let Some((size, hash)) = db
        .prepare_cached("SELECT size,sha256 FROM zeek_history_objects WHERE path='config.yaml'")?
        .query_row([], |r| Ok((r.get::<_, u64>(0)?, r.get::<_, String>(1)?)))
        .optional()?
    else {
        return Ok(None);
    };
    let scope = files::Scope::load(db, root, None, false)?;
    let raw = scope.read("config.yaml")?.ok_or_else(bad)?;
    if raw.len() as u64 != size || files::hash(Some(&raw)) != format!("sha256:{hash}") {
        return Err(bad());
    }
    let mut revision = document::Revision::parse(scope, Some(raw))?;
    Ok(Some(revision.doc["providers"].take()))
}

fn stale_selection(db: &Connection, entries: &Value) -> Result<bool> {
    // Reusing a name in the old service creates a new source ID. A real
    // replacement has a live row of its own. A stale file has no such grant.
    let mut guarded = db.prepare_cached(
        "SELECT 1 FROM zeek_providers WHERE workspace_id IS NULL
           AND (id=?1 OR source_key=?2)
           AND (deleted=1 OR json_extract(entry_json,'$.enabled')=0)
           AND NOT EXISTS (
             SELECT 1 FROM zeek_providers live WHERE live.id=?1 AND live.source_key=?2
               AND live.workspace_id IS NULL AND live.deleted=0 AND json_extract(live.entry_json,'$.enabled')=1
           )",
    )?;
    for (name, entry) in entries.as_object().ok_or_else(bad)? {
        if entry["enabled"] == true
            && guarded.exists(params![providers::provider_identity(None, entry)?, name])?
        {
            return Ok(true);
        }
    }
    Ok(false)
}

enum UserCatalog {
    Current,
    FileOnly(Value),
    Conflict,
}

fn user_catalog(db: &Connection, root: &Path) -> Result<UserCatalog> {
    let indexed = user_index(db)?;
    if indexed
        && !db
            .prepare_cached(
                "SELECT 1 FROM zeek_providers WHERE workspace_id IS NULL
         AND (deleted=1 OR json_extract(entry_json,'$.enabled')=0)",
            )?
            .exists([])?
    {
        return Ok(UserCatalog::Current);
    }
    let Some(entries) = archived_models(db, root)? else {
        return Ok(UserCatalog::Current);
    };
    if !indexed
        && entries
            .as_object()
            .is_some_and(|entries| !entries.is_empty())
    {
        return Ok(UserCatalog::FileOnly(entries));
    }
    if indexed && stale_selection(db, &entries)? {
        return Ok(UserCatalog::Conflict);
    }
    Ok(UserCatalog::Current)
}

/// A prior reviewed projection may be internally consistent yet have
/// missed the user's models. Never repair it while opening the service.
pub(crate) fn verify_user_catalog(db: &Connection, root: &Path) -> Result<()> {
    if !matches!(user_catalog(db, root)?, UserCatalog::Current) {
        return Err(Error::new(
            409,
            "dependency_conflict",
            "Reimport the original user provider catalog into a fresh profile.",
        )
        .details(json!({"check":"provider_catalog_reimport_required"})));
    }
    Ok(())
}

/// Older clients could execute directly from the user settings file before
/// the user catalog had ever been populated. A retained deletion or disable
/// must not be reversed by the first refresh of an older file.
fn uncached_user_models(db: &Connection, root: &Path, issues: &mut BTreeSet<String>) -> Result<()> {
    let entries = match user_catalog(db, root)? {
        UserCatalog::Current => return Ok(()),
        UserCatalog::Conflict => {
            issues.insert("provider_source_conflict".into());
            return Ok(());
        }
        UserCatalog::FileOnly(entries) => entries,
    };
    for entry in entries.as_object().ok_or_else(bad)?.values() {
        if entry["enabled"] == true {
            provider_integrity(db, &entry["definition"], None, issues)?;
        }
    }
    let mut req = crate::Call::new("projectUserProviderCatalog");
    req.epoch = db.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
        r.get(0)
    })?;
    providers::synchronize(db, &req, root, None, &entries)
}

fn views(db: &Connection) -> Result<()> {
    retained(db, "zeek_settings_views", |row| {
        let user = owner(db, &row, "scope_id")?;
        let snapshot = payload(&row, "snapshot_json")?;
        identity(&row, &snapshot)?;
        let version = integer(&row, "version")?;
        if snapshot["scope_id"] != row["scope_id"] {
            return Err(bad());
        }
        if let Some(id) = user {
            if snapshot["id"] != format!("settings-{id}") {
                return Err(bad());
            }
            let overrides = if let Some(raw) = snapshot.get("overrides") {
                document::selected(raw, true)?
            } else {
                json!({})
            };
            db.execute(
                "INSERT INTO zeek_workspace_settings(workspace_id,version,body) VALUES(?,?,?)",
                params![id, version, overrides.to_string()],
            )?;
        } else {
            if snapshot["id"] != "settings-service" {
                return Err(bad());
            }
            let mut service = settings::read(db)?;
            settings::merge(
                &mut service,
                &document::selected(&snapshot["effective"], false)?,
            );
            service["version"] = json!(version);
            service["created_at"] = snapshot["created_at"].clone();
            service["updated_at"] = snapshot["updated_at"].clone();
            db.execute(
                "UPDATE zeek_settings SET version=?,body=? WHERE id=1",
                params![version, service.to_string()],
            )?;
        }
        Ok(())
    })
}

pub(crate) fn import_history(db: &Connection, root: &Path) -> Result<Vec<String>> {
    if db.is_autocommit()
        || !root.is_absolute()
        || root.parent().is_none()
        || !db
            .prepare_cached("SELECT 1 FROM zeek_history_transfer WHERE stage='loading'")?
            .exists([])?
    {
        return Err(bad());
    }
    let mut issues = BTreeSet::new();
    credentials(db, &mut issues)?;
    providers(db, root, &mut issues)?;
    uncached_user_models(db, root, &mut issues)?;
    views(db)?;
    resource_catalog(db, root, &mut issues)?;
    resources::import_builtin_agent(db)?;
    resources::installations::history::project(db, root, &mut issues)?;
    Ok(issues.into_iter().collect())
}
