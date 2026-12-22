use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_models::{
    ProviderDefinition,
    catalog::{Catalog, Discovery, Integration, Restriction},
};

use super::{
    activation, changed, conflict, digest, expected, field, fields, invalid, publish, workspace,
    write_scope,
};
use crate::{Call, Error, Reply, Result, new_id, seal, unseal};

pub(super) struct Provider {
    pub id: String,
    pub root: String,
    pub owner: Option<String>,
    pub entry: Value,
    pub snapshot: Value,
}

fn definition(raw: &Value) -> Result<ProviderDefinition> {
    ProviderDefinition::parse(raw)
        .map_err(|_| invalid("Invalid provider configuration or model profile."))
}

pub(super) fn identity(owner: Option<&str>, entry: &Value) -> Result<String> {
    let key = entry["id"]
        .as_str()
        .unwrap_or(field(&entry["definition"], "name")?);
    let hash = digest(&json!({"workspace_id":owner,"identity":key}));
    Ok(format!("provider_{}", &hash[7..39]))
}

pub(super) fn root(db: &Connection, owner: Option<&str>, req: &Call) -> Result<String> {
    if let Some(owner) = owner {
        db.query_row(
            "SELECT canonical_root FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL",
            [owner],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(Error::missing)
    } else {
        Ok(req.prepared["profile_root"]
            .as_str()
            .unwrap_or_default()
            .to_string())
    }
}

pub(super) fn path(root: &str, owner: Option<&str>) -> Option<String> {
    if root.is_empty() {
        return None;
    }
    let mut base = Path::new(root).to_path_buf();
    if owner.is_some() {
        base.push(".zeek");
    }
    Some(base.join("config.yaml").to_string_lossy().into_owned())
}

impl Provider {
    pub fn load(db: &Connection, id: &str) -> Result<Self> {
        let (root,owner,entry,snapshot):(String,Option<String>,String,String)=db.query_row(
            "SELECT root,workspace_id,entry_json,snapshot_json FROM zeek_providers WHERE id=? AND deleted=0",
            [id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)),
        ).optional()?.ok_or_else(Error::missing)?;
        workspace(db, owner.as_deref(), false)?;
        let entry = serde_json::from_str(&entry)?;
        let snapshot = serde_json::from_str(&snapshot)?;
        if identity(owner.as_deref(), &entry)? != id {
            return Err(changed());
        }
        Ok(Self {
            id: id.to_owned(),
            root,
            owner,
            entry,
            snapshot,
        })
    }

    pub fn aliases(&self) -> Result<BTreeSet<&str>> {
        let mut keys =
            BTreeSet::from([self.id.as_str(), field(&self.entry["definition"], "name")?]);
        if let Some(key) = self.entry["id"].as_str() {
            keys.insert(key);
        }
        Ok(keys)
    }

    pub fn write(
        self,
        db: &Connection,
        req: &Call,
        deleted: bool,
        authorized: bool,
    ) -> Result<Value> {
        let owner = self.owner.as_deref();
        workspace(db, owner, true)?;
        let definition = definition(&self.entry["definition"])?;
        let raw = definition.as_json();
        let name = definition.name();
        if identity(owner, &self.entry)? != self.id {
            return Err(changed());
        }
        let aliases = self.aliases()?;
        let previous = db
            .query_row(
                "SELECT root,version,created_at,deleted FROM zeek_providers WHERE id=?",
                [&self.id],
                |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, i64>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, bool>(3)?,
                    ))
                },
            )
            .optional()?;
        let (version, created_at) = match previous {
            Some((root, prior, created, hidden)) => {
                if root != self.root || !hidden && self.snapshot["version"] != prior {
                    return Err(changed());
                }
                (prior.checked_add(1).ok_or_else(changed)?, created)
            }
            None if !deleted => (1, req.now.clone()),
            None => return Err(Error::missing()),
        };
        if !deleted {
            for alias in &aliases {
                if db.prepare_cached(
                    "SELECT 1 FROM zeek_providers WHERE workspace_id IS ?1 AND id<>?2 AND deleted=0
                     AND ?3 IN (id,source_key,json_extract(entry_json,'$.id'))"
                )?.exists(params![owner,self.id,alias])?{
                    return Err(conflict("The new provider name or alias is already in use."));
                }
            }
        }
        let mut entry = self.entry.clone();
        entry["definition"] = raw.clone();
        let requested = entry["enabled"] == true;
        let blocker = definition.restriction();
        let enabled = requested && !deleted && (authorized || owner.is_none()) && blocker.is_none();
        let activation = enabled.then(|| activation(raw, owner));
        let diagnostic = if let Some(reason) = blocker {
            json!([{"code":"model_capability_unsupported","message":reason.message(),"severity":"error"}])
        } else if requested && !deleted && !enabled {
            json!([{"code":"activation_required","message":"Enable this workspace provider explicitly before use.",
                "severity":"warning"}])
        } else {
            json!([])
        };
        let source_digest = digest(&entry);
        let qualified = owner.map_or_else(
            || format!("user:{name}"),
            |w| format!("workspace:{w}:{name}"),
        );
        let snapshot = json!({
            "id":self.id,"version":version,"created_at":created_at,"updated_at":req.now,
            "definition":raw,"enabled":enabled,"diagnostics":diagnostic,
            "source":{"scope":if owner.is_some() {"workspace_zeek"} else {"user_zeek"},"scope_id":owner,
                "path":path(&self.root,owner),"qualified_name":qualified,"writable":true,"digest":source_digest},
        });
        db.execute(
            "INSERT INTO zeek_providers(id,version,created_at,updated_at,root,workspace_id,source_key,entry_json,
                activation_digest,deleted,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)
             ON CONFLICT(id) DO UPDATE SET version=excluded.version,updated_at=excluded.updated_at,
                source_key=excluded.source_key,entry_json=excluded.entry_json,activation_digest=excluded.activation_digest,
                deleted=excluded.deleted,snapshot_json=excluded.snapshot_json",
            params![self.id,version,created_at,req.now,self.root,owner,name,entry.to_string(),
                activation,deleted,snapshot.to_string()],
        )?;
        db.execute(
            "INSERT INTO zeek_provider_versions(provider_id,version,deleted,snapshot_json) VALUES(?,?,?,?)",
            params![self.id,version,deleted,snapshot.to_string()],
        )?;
        self.replace_bindings(db, &definition, version, enabled, deleted)?;
        publish(db, req, "provider", &snapshot, &source_digest)?;
        Ok(snapshot)
    }

    pub(super) fn replace_bindings(
        &self,
        db: &Connection,
        definition: &ProviderDefinition,
        version: i64,
        enabled: bool,
        deleted: bool,
    ) -> Result<()> {
        let owner = self.owner.as_deref();
        let aliases = self.aliases()?;
        db.execute(
            "DELETE FROM zeek_model_bindings WHERE scope=? AND json_extract(binding_json,'$.provider_resource_id')=?",
            params![owner.unwrap_or_default(),self.id],
        )?;
        if !deleted {
            let mut insert=db.prepare_cached(
                "INSERT INTO zeek_model_bindings(scope,model_ref,version,enabled,binding_json) VALUES(?,?,?,?,?)"
            )?;
            for profile in definition.profiles() {
                for key in &aliases {
                    let reference = format!("{key}/{}", profile.name);
                    let binding = json!({"provider_resource_id":self.id,"model_ref":reference,"version":version});
                    insert.execute(params![
                        owner.unwrap_or_default(),
                        reference,
                        version,
                        enabled,
                        binding.to_string()
                    ])?;
                }
            }
        }
        Ok(())
    }
}

fn optional_enabled(body: &Value) -> Result<Option<bool>> {
    body.get("enabled")
        .map(|v| {
            v.as_bool()
                .ok_or_else(|| invalid("Expected an enabled flag."))
        })
        .transpose()
}

pub(super) fn mutate(db: &Connection, req: &Call) -> Result<Reply> {
    let (provider, authorized, created) = if req.operation == "createProvider" {
        fields(&req.body, &["definition", "enabled", "write_scope"])?;
        let owner = write_scope(&req.body)?;
        let root = root(db, owner, req)?;
        let source_id = req.prepared["provider_source_id"]
            .as_str()
            .map_or_else(|| new_id("source"), str::to_owned);
        let entry = json!({"id":source_id,"definition":req.body["definition"],
            "enabled":optional_enabled(&req.body)?.unwrap_or(false)});
        (
            Provider {
                id: identity(owner, &entry)?,
                root,
                owner: owner.map(String::from),
                entry,
                snapshot: Value::Null,
            },
            true,
            true,
        )
    } else {
        let mut provider =
            Provider::load(db, req.parameter("provider_id").ok_or_else(Error::missing)?)?;
        expected(req, &provider.snapshot)?;
        if req.operation == "deleteProvider" {
            super::references::require_unused(db, &provider)?;
            provider.write(db, req, true, false)?;
            return Ok(Reply::empty(204));
        }
        fields(&req.body, &["definition", "enabled"])?;
        let enabled = optional_enabled(&req.body)?;
        if let Some(raw) = req.body.get("definition") {
            let renamed = raw["name"] != provider.entry["definition"]["name"];
            if provider.entry["id"].is_null() && renamed {
                provider.entry["id"] = provider.entry["definition"]["name"].clone();
            }
            provider.entry["definition"] = raw.clone();
            if renamed {
                super::references::require_safe_rename(db, &provider)?;
            }
        }
        if let Some(enabled) = enabled {
            provider.entry["enabled"] = json!(enabled);
        }
        let authorized = enabled.unwrap_or(provider.snapshot["enabled"] == true);
        (provider, authorized, false)
    };
    let location = format!("/api/v1/providers/{}", provider.id);
    let snapshot = provider.write(db, req, false, authorized)?;
    let version = snapshot["version"].as_i64().ok_or_else(changed)?;
    Ok(Reply::json(if created { 201 } else { 200 }, snapshot)
        .version(version)
        .location(location))
}

fn native_entry(catalog: &Catalog, item: &Integration) -> Result<Value> {
    let mut wire = serde_json::to_value(item)?;
    // The source catalog retains historical package identifiers for saved
    // bindings. Its old installation notes do not describe the native host.
    let mut constraints = BTreeSet::new();
    let target = match item.id.as_str() {
        "azurechatopenai" => {
            Some("Set the Azure resource endpoint, API version and literal deployment name.")
        }
        "chatbedrock" => Some("Set the AWS region and each Bedrock model ID or ARN."),
        "chatvertexai" | "chatanthropicvertex" => {
            Some("Set the Google Cloud project, location and publisher model ID.")
        }
        "chatdatabricks" => Some("Use a serving endpoint in the configured Databricks workspace."),
        "chatwatsonx" => Some("Set the API version and exactly one IBM Cloud project or space ID."),
        "chatocigenerativeai" | "chatocimodeldeployment" => {
            Some("Set the OCI compartment, model ID and authentication source.")
        }
        "chatkalibr" => {
            Some("Bind each router path to a configured model in the same accessible scope.")
        }
        "chatcloudflareworkersai" => Some("Set the Cloudflare account ID."),
        "1claw" => Some("Set the agent ID and upstream provider."),
        "chatabso" => Some("Select both a fast model and a slow model."),
        "chatrunpod" => Some("Use literal Runpod endpoint IDs."),
        _ => None,
    };
    constraints.extend(target);
    if matches!(
        item.id.as_str(),
        "azurechatopenai" | "azureaichatcompletionsmodel"
    ) {
        constraints.insert(Restriction::AzureCli.message());
    }
    let mut available = Vec::new();
    for &protocol in &item.supported_protocols {
        let route = catalog
            .resolve(Some(&item.id), protocol)
            .map_err(|_| Error::unavailable())?;
        if let Some(reason) = route.restriction() {
            constraints.insert(reason.message());
            if let Some(urls) = wire["default_base_urls"].as_object_mut() {
                urls.remove(json!(protocol).as_str().ok_or_else(changed)?);
            }
        } else {
            match route.discovery {
                Discovery::ExplicitOnly => {
                    constraints.insert("Add model or deployment IDs explicitly. Discovery is unavailable for this route.");
                }
                Discovery::FoundationOnly => {
                    constraints.insert(
                        "Discovery lists foundation models only. Add deployment IDs explicitly.",
                    );
                }
                Discovery::List | Discovery::System => {}
            }
            available.push(protocol);
        }
    }
    wire["constraints"] = json!(constraints);
    if available.is_empty() {
        wire["implementation_status"] = json!("pending");
    }
    wire["supported_protocols"] = json!(available);
    Ok(wire)
}

fn integrations(req: &Call) -> Result<Reply> {
    let catalog = Catalog::builtin().map_err(|_| Error::unavailable())?;
    let definitions = catalog.definitions();
    if req.operation == "getProviderIntegration" {
        let id = req.parameter("integration_id").ok_or_else(Error::missing)?;
        let entry = definitions
            .items
            .iter()
            .find(|item| item.id == id)
            .ok_or_else(Error::missing)?;
        Ok(Reply::json(200, native_entry(catalog, entry)?))
    } else {
        let items = definitions
            .items
            .iter()
            .map(|item| native_entry(catalog, item))
            .collect::<Result<Vec<_>>>()?;
        Ok(Reply::json(
            200,
            json!({"items":items,"revision":definitions.revision,"source_url":definitions.source_url}),
        ))
    }
}

fn snapshot_expired() -> Error {
    Error::new(410, "snapshot_expired", "The page snapshot has expired.")
}

fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let models = req.operation == "listProviderModels";
    let owner = req.query.get("workspace_id").map(String::as_str);
    workspace(db, owner, false)?;
    let id = req.parameter("provider_id");
    let provider = if models {
        Some(Provider::load(db, id.ok_or_else(Error::missing)?)?)
    } else {
        None
    };
    let scope =
        json!({"operation":req.operation,"workspace_id":owner,"provider_id":id}).to_string();
    let limit = req
        .query
        .get("limit")
        .map(|v| {
            v.parse::<usize>()
                .ok()
                .filter(|v| (1..=200).contains(v))
                .ok_or_else(|| invalid("Invalid page limit."))
        })
        .transpose()?
        .unwrap_or(50);
    let after = req
        .query
        .get("cursor")
        .map(|s| unseal(db, &scope, s))
        .transpose()?;
    let pin = req
        .query
        .get("snapshot_cursor")
        .map(|s| unseal(db, &scope, s))
        .transpose()?;
    if after.as_ref().is_some_and(|v| !v["offset"].is_u64())
        || pin.as_ref().is_some_and(|v| v.get("offset").is_some())
        || matches!((&after,&pin),(Some(a),Some(b)) if a["snapshot"]!=b["snapshot"])
    {
        return Err(Error::invalid("The page cursor and snapshot do not match."));
    }
    let high: i64 = db.query_row(
        "SELECT ifnull(max(ordinal),0) FROM zeek_provider_versions",
        [],
        |r| r.get(0),
    )?;
    let snapshot = pin
        .as_ref()
        .or(after.as_ref())
        .map(|v| v["snapshot"].clone())
        .unwrap_or_else(|| json!(high));
    let selected = snapshot
        .as_i64()
        .filter(|v| *v >= 0 && *v <= high)
        .ok_or_else(snapshot_expired)?;
    let offset = after
        .as_ref()
        .and_then(|v| v["offset"].as_u64())
        .unwrap_or(0) as usize;
    let mut items = if let Some(provider) = provider {
        let raw:String=db.query_row(
            "SELECT snapshot_json FROM zeek_provider_versions WHERE provider_id=? AND ordinal<=?
             ORDER BY ordinal DESC LIMIT 1",
            params![provider.id,selected],|r|r.get(0),
        ).optional()?.ok_or_else(snapshot_expired)?;
        let snapshot: Value = serde_json::from_str(&raw)?;
        let profile = &snapshot["definition"];
        let mut models = profile["model_profiles"]
            .as_array()
            .cloned()
            .ok_or_else(changed)?;
        let observation:Option<String>=db.query_row(
            "SELECT result_json FROM zeek_model_discoveries WHERE provider_id=? AND target_digest=?",
            params![provider.id,activation(profile,provider.owner.as_deref())],|r|r.get(0),
        ).optional()?;
        if let Some(value) = observation {
            let payload: Value = serde_json::from_str(&value)?;
            let mut names = models
                .iter()
                .filter_map(|profile| profile["name"].as_str().map(String::from))
                .collect::<BTreeSet<_>>();
            for model in payload["models"].as_array().ok_or_else(changed)? {
                if names.insert(field(model, "name")?.to_owned()) {
                    models.push(model.clone());
                }
            }
        }
        models
    } else {
        let mut statement=db.prepare_cached(
            "SELECT v.snapshot_json FROM zeek_providers p JOIN zeek_provider_versions v
             ON v.provider_id=p.id AND v.ordinal=(
               SELECT max(h.ordinal) FROM zeek_provider_versions h WHERE h.provider_id=p.id AND h.ordinal<=?1)
             WHERE v.deleted=0 AND (p.workspace_id IS NULL OR p.workspace_id=?2)
             ORDER BY p.workspace_id IS NOT NULL"
        )?;
        let mut effective = BTreeMap::new();
        for item in statement.query_map(params![selected, owner], |r| r.get::<_, String>(0))? {
            let row: Value = serde_json::from_str(&item?)?;
            effective.insert(field(&row["definition"], "name")?.to_owned(), row);
        }
        effective.into_values().collect()
    };
    let end = offset.checked_add(limit).ok_or_else(snapshot_expired)?;
    let next = if items.len() > end {
        Some(seal(
            db,
            &scope,
            &json!({"snapshot":selected,"offset":end}),
        )?)
    } else {
        None
    };
    if offset > items.len() {
        return Err(snapshot_expired());
    }
    items.truncate(end);
    let snapshot = seal(db, &scope, &json!({"snapshot":selected}))?;
    Ok(Reply::json(
        200,
        json!({"items":&items[offset..],"next_cursor":next,"snapshot_cursor":snapshot}),
    ))
}

pub(super) fn read(db: &Connection, req: &Call) -> Result<Reply> {
    match req.operation.as_str() {
        "listProviderIntegrations" | "getProviderIntegration" => integrations(req),
        "listProviders" | "listProviderModels" => list(db, req),
        "getProvider" => {
            let record =
                Provider::load(db, req.parameter("provider_id").ok_or_else(Error::missing)?)?;
            let version = record.snapshot["version"].as_i64().ok_or_else(changed)?;
            Ok(Reply::json(200, record.snapshot).version(version))
        }
        _ => Err(Error::missing()),
    }
}
