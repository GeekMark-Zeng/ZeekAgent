use super::{
    conflict,
    files::{Change, Scope, hash},
    invalid, validation, yaml,
};
use crate::{Call, Error, Reply, Result, Store, conversations::digest, emit, providers, settings};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};

const USER: &str = "SettingsPatch";
const WORKSPACE: &str = "WorkspaceConfigurationPatch";
const NAME: &str = "config.yaml";

#[derive(serde::Deserialize, serde::Serialize)]
#[serde(default, deny_unknown_fields)]
pub(super) struct OAuthLimits {
    pub(super) authorization_ttl_seconds: i64,
    pub(super) pending_authorizations: usize,
}

impl Default for OAuthLimits {
    fn default() -> Self {
        Self {
            authorization_ttl_seconds: 600,
            pending_authorizations: 20,
        }
    }
}

impl OAuthLimits {
    fn parse(raw: Option<&Value>) -> Result<Self> {
        let Some(raw) = raw else {
            return Ok(Self::default());
        };
        let deny = || {
            invalid(
                "Choose an OAuth lifetime of 1 to 86400 seconds and 1 to 1000 pending authorizations.",
            )
        };
        let limits: Self = serde_json::from_value(raw.clone()).map_err(|_| deny())?;
        if !(1..=86400).contains(&limits.authorization_ttl_seconds)
            || !(1..=1000).contains(&limits.pending_authorizations)
        {
            return Err(deny());
        }
        Ok(limits)
    }
}

pub(super) fn oauth_limits(db: &Connection) -> Result<OAuthLimits> {
    OAuthLimits::parse(user_runtime(db)?.get("oauth"))
}

/// Runtime-only configuration belongs to the user source. Never add its
/// values to the public settings response or to a workspace's inherited view.
fn runtime(settings: &Value) -> Result<Value> {
    let web = crate::effects::web::configured(settings.get("web"))?;
    let sandbox = &settings["sandbox"];
    let valid = zeekagent_containers::Settings::parse(sandbox).is_ok();
    let oauth = OAuthLimits::parse(settings.get("oauth"))?;
    Ok(
        json!({"web":web,"oauth":oauth,"sandbox_digest":digest(sandbox)?,"sandbox":valid.then_some(sandbox)}),
    )
}

fn user_runtime(db: &Connection) -> Result<Value> {
    super::unlocked(db, "")?;
    let raw: Option<String> = db.prepare_cached(
        "SELECT json_extract(view_json,'$.runtime') FROM zeek_configuration_sources WHERE scope=''"
    )?.query_row([], |row| row.get(0)).optional()?.flatten();
    match raw {
        Some(raw) => Ok(serde_json::from_str(&raw)?),
        None => runtime(&Value::Null),
    }
}

pub(crate) fn admission_runtime(db: &Connection) -> Result<(zeekagent_network::Limits, String)> {
    let current = user_runtime(db)?;
    let web = crate::effects::web::configured(current.get("web"))?;
    let fingerprint = current["sandbox_digest"].as_str().ok_or_else(conflict)?;
    Ok((web, fingerprint.to_owned()))
}

/// Public status can inspect a published selection but cannot obtain the
/// underlying settings or use this value to authorize a command.
#[derive(PartialEq)]
pub struct CommandImage {
    scope: Scope,
    source_digest: String,
    settings: zeekagent_containers::Settings,
}

impl CommandImage {
    pub async fn selected(store: &Store) -> Result<Option<Self>> {
        let profile = store.directory().to_owned();
        store
            .read(move |db| {
                let row: Option<(String, String)> = db
                    .prepare_cached(
                        "SELECT digest,json_extract(view_json,'$.runtime.sandbox')
                   FROM zeek_configuration_sources WHERE scope=''
                    AND json_extract(view_json,'$.runtime.sandbox.enabled')=1
                    AND NOT EXISTS(SELECT 1 FROM zeek_configuration_claims WHERE scope='')",
                    )?
                    .query_row([], |r| Ok((r.get(0)?, r.get(1)?)))
                    .optional()?;
                let Some((source_digest, raw)) = row else {
                    return Ok(None);
                };
                let settings = zeekagent_containers::Settings::parse(&serde_json::from_str(&raw)?)
                    .map_err(|_| Error::unavailable())?;
                Ok(Some(Self {
                    scope: Scope::load(db, &profile, None, false)?,
                    source_digest,
                    settings,
                }))
            })
            .await
    }

    /// A manual edit may precede the next settings refresh. Cached engine
    /// results must never bypass this check of the actual local source.
    pub async fn current(&self) -> bool {
        if self.settings.image().is_err() {
            return false;
        }
        let mut scope = self.scope.clone();
        let source = tokio::task::spawn_blocking(move || {
            scope.pin_identity()?;
            Ok::<_, Error>(hash(scope.read(NAME)?.as_deref()))
        })
        .await;
        matches!(source, Ok(Ok(digest)) if digest == self.source_digest)
    }

    /// Only the Windows workspace adapter can currently publish isolated output.
    pub async fn available(&self) -> bool {
        cfg!(windows) && self.inspect(&zeekagent_containers::Engine::local()).await
    }

    async fn inspect(&self, engine: &zeekagent_containers::Engine) -> bool {
        self.current().await
            && engine.command_image(&self.settings, false).await.is_ok()
            && self.current().await
    }
}

#[cfg(test)]
#[tokio::test]
async fn the_command_image_probe_only_reads_local_engine_metadata() -> Result<()> {
    use std::sync::{Arc, Mutex};
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
    use zeekagent_containers::{Connector, Engine, Pending, Pipe};

    struct Peer(Arc<Mutex<Vec<String>>>, String);
    impl Connector for Peer {
        fn open(&self) -> Pending<'_, Box<dyn Pipe>> {
            let log = self.0.clone();
            let id = self.1.clone();
            Box::pin(async move {
                let (client, server) = tokio::io::duplex(4096);
                tokio::spawn(async move {
                    let mut io = BufReader::new(server);
                    let mut line = String::new();
                    io.read_line(&mut line).await.unwrap();
                    log.lock().unwrap().push(line.trim_end().to_owned());
                    let data = if line.contains("/info ") {
                        json!({"OSType":"linux"})
                    } else {
                        json!({"Id":id,"Os":"linux","Config":{"Labels":{
                            "org.zeekagent.mcp.guard":"1","org.zeekagent.command.guard":"1"}}})
                    }
                    .to_string();
                    let response = format!(
                        "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n{data}",
                        data.len()
                    );
                    io.get_mut().write_all(response.as_bytes()).await.unwrap();
                });
                Ok(Box::new(client) as Box<dyn Pipe>)
            })
        }
    }

    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path().join("profile")).await?;
    let image = format!("sha256:{}", "e".repeat(64));
    let settings = json!({"settings":{"sandbox":{"enabled":true,"image":image}}});
    std::fs::write(store.directory().join(NAME), settings.to_string()).unwrap();
    super::startup(&store).await?;
    let selected = CommandImage::selected(&store).await?.unwrap();
    let requests = Arc::new(Mutex::new(Vec::new()));
    let engine = Engine::with_connector(Arc::new(Peer(requests.clone(), image.clone())));
    let ready = selected.inspect(&engine).await;
    store.shutdown().await?;
    assert!(ready);
    assert_eq!(
        *requests.lock().unwrap(),
        [
            "GET /v1.43/info HTTP/1.1".to_owned(),
            format!("GET /v1.43/images/{image}/json HTTP/1.1")
        ]
    );
    Ok(())
}

/// A recovered legacy snapshot cannot prove the original user declaration.
/// Only an active native run may select its own unchanged local image.
pub fn container_settings(
    db: &Connection,
    lease: &zeekagent_kernel::Lease,
) -> Result<zeekagent_containers::Settings> {
    let frozen = &lease.configuration;
    let current = user_runtime(db)?;
    let sandbox = &current["sandbox"];
    if frozen["format"] != "zeek.native-run/1"
        || frozen["execution_mode"] != "isolated"
        || !frozen["historical_boundary"].is_null()
        || !frozen["replay_preview_id"].is_null()
        || sandbox["enabled"] != true
        || current["sandbox_digest"] != digest(sandbox)?
        || frozen["sandbox_digest"] != current["sandbox_digest"]
    {
        return Err(super::forbidden());
    }
    crate::execution::live_permission(db, lease)?;
    let parsed = zeekagent_containers::Settings::parse(sandbox).map_err(|_| super::forbidden())?;
    parsed.image().map_err(|_| super::forbidden())?;
    Ok(parsed)
}

/// For use from a read transaction immediately before a side effect.
/// The profile must be the Store's own directory, never a request value.
pub fn container_settings_on_disk(
    db: &Connection,
    lease: &zeekagent_kernel::Lease,
    profile: &Path,
) -> Result<zeekagent_containers::Settings> {
    let selected = container_settings(db, lease)?;
    let mut scope = Scope::load(db, profile, None, false)?;
    scope.pin_identity()?;
    let bytes = scope.read(NAME)?.ok_or_else(super::forbidden)?;
    let revision = Revision::parse(scope, Some(bytes))?;
    let sandbox = &revision.doc["settings"]["sandbox"];
    if digest(sandbox)? != lease.configuration["sandbox_digest"]
        || zeekagent_containers::Settings::parse(sandbox).map_err(|_| super::forbidden())?
            != selected
    {
        return Err(super::forbidden());
    }
    Ok(selected)
}

pub(super) struct Revision {
    pub scope: Scope,
    pub digest: String,
    pub doc: Value,
    pub bytes: Option<Vec<u8>>,
}

pub(super) fn selected(value: &Value, workspace: bool) -> Result<Value> {
    let mut subset = value.clone();
    let fields = subset
        .as_object_mut()
        .ok_or_else(|| invalid("Expected a settings object."))?;
    let schema = if workspace { WORKSPACE } else { USER };
    fields.retain(|k, _| k != "reset_fields" && validation::known(schema, k));
    if let Some(context) = fields.get_mut("context").and_then(Value::as_object_mut) {
        for old in ["fact_boundary_turns", "recent_turns"] {
            context.remove(old);
        }
    }
    if !fields.is_empty() {
        validation::check(schema, &subset)?
    }
    if let Some(origins) = subset
        .get_mut("allowed_origins")
        .and_then(Value::as_array_mut)
    {
        if origins
            .iter()
            .any(|s| !s.as_str().is_some_and(validation::origin))
        {
            return Err(invalid("Expected exact local HTTP or HTTPS origins."));
        }
        let mut seen = BTreeSet::new();
        origins.retain(|s| seen.insert(s.to_string()));
    }
    Ok(subset)
}

fn reset(fields: &mut Value, patch: &mut Value) -> Result<()> {
    let resets = patch
        .as_object_mut()
        .and_then(|o| o.remove("reset_fields"))
        .unwrap_or(json!([]));
    let mut paths = BTreeSet::new();
    for raw in resets.as_array().ok_or_else(Error::unavailable)? {
        let path = raw.as_str().ok_or_else(Error::unavailable)?;
        let (key, field) = path
            .split_once('.')
            .map_or((path, None), |(k, v)| (k, Some(v)));
        let schema = match key {
            "search" => "SearchSettings",
            "memory" => "MemorySettings",
            "context" => "ContextSettings",
            _ => "",
        };
        if !validation::known(WORKSPACE, key)
            || key == "reset_fields"
            || !paths.insert(path)
            || field.is_some_and(|name| {
                schema.is_empty()
                    || !validation::known(schema, name)
                    || name == "embedding_provider_ref"
            })
            || patch
                .get(key)
                .is_some_and(|v| field.is_none_or(|k| v.get(k).is_some()))
        {
            return Err(invalid(
                "Choose distinct workspace reset fields that are not being updated.",
            ));
        }
        if let Some(field) = field
            && let Some(inner) = fields.get_mut(key).and_then(Value::as_object_mut)
        {
            inner.remove(field);
            if !inner.is_empty() {
                continue;
            }
        }
        if let Some(map) = fields.as_object_mut() {
            map.remove(key);
        }
    }
    Ok(())
}

impl Revision {
    pub fn parse(scope: Scope, bytes: Option<Vec<u8>>) -> Result<Self> {
        let mut doc = match bytes.as_deref() {
            Some(raw) => yaml::parse(raw)?,
            None => Value::Null,
        };
        if doc.is_null() {
            doc = json!({})
        }
        let map = doc
            .as_object_mut()
            .ok_or_else(|| invalid("Expected a configuration mapping."))?;
        if map
            .keys()
            .any(|key| !matches!(key.as_str(), "schema_version" | "settings" | "providers"))
            || map.entry("schema_version").or_insert(json!("1.0")) != "1.0"
        {
            return Err(invalid("Unsupported configuration schema."));
        }
        selected(
            map.entry("settings").or_insert(json!({})),
            scope.id.is_some(),
        )?;
        let entries = map
            .entry("providers")
            .or_insert(json!({}))
            .as_object_mut()
            .ok_or_else(|| invalid("Expected a provider mapping."))?;
        let mut ids = BTreeSet::new();
        for (name, entry) in entries {
            let obj = entry
                .as_object_mut()
                .ok_or_else(|| invalid("Invalid provider entry."))?;
            if obj
                .keys()
                .any(|k| !matches!(k.as_str(), "id" | "definition" | "enabled"))
                || !obj.entry("enabled").or_insert(json!(false)).is_boolean()
            {
                return Err(invalid("Invalid provider file fields."));
            }
            let source = obj.entry("id").or_insert(Value::Null);
            if !source.is_null()
                && !source
                    .as_str()
                    .is_some_and(|s| !s.trim().is_empty() && ids.insert(s.to_owned()))
            {
                return Err(invalid("Provider IDs must be unique within a source."));
            }
            let def = zeekagent_models::ProviderDefinition::parse(&entry["definition"])
                .map_err(|_| invalid("Invalid provider definition in the configuration file."))?;
            if name != def.name() {
                return Err(invalid(
                    "Provider keys must match the corresponding definitions.",
                ));
            }
            entry["definition"] = def.as_json().clone();
        }
        Ok(Self {
            scope,
            digest: hash(bytes.as_deref()),
            doc,
            bytes,
        })
    }

    pub fn write(self, doc: &Value) -> Result<Change> {
        let after = yaml::encode(doc)?;
        let path = self.scope.file(NAME);
        Change::from_bytes(self.scope, path, self.bytes, Some(after))
    }

    fn layer(&self) -> Result<Value> {
        let workspace = self.scope.id.is_some();
        Ok(json!({
            "scope":if workspace{"workspace_zeek"}else{"user_zeek"},
            "scope_id":self.scope.id,"path":self.scope.root.join(self.scope.file(NAME)),
            "qualified_name":if workspace{"workspace:settings"}else{"user:settings"},
            "writable":true,"digest":digest(&self.doc)?,
        }))
    }
}

pub(super) fn read_revision(change: &Change) -> Result<Option<Revision>> {
    if change.path != change.scope.file(NAME) {
        return Ok(None);
    }
    Revision::parse(
        change.scope.clone(),
        change.after.as_ref().map(|s| s.as_bytes().to_vec()),
    )
    .map(Some)
}

pub(super) fn validate_patch(req: &Call) -> Result<()> {
    validation::check(
        if req.operation == "patchServiceSettings" {
            USER
        } else {
            WORKSPACE
        },
        &req.body,
    )
}

pub(super) fn check_version(db: &Connection, req: &Call) -> Result<()> {
    let id = req.parameter("workspace_id");
    let version: i64 = if let Some(id) = id {
        db.query_row(
            "SELECT version FROM zeek_workspace_settings WHERE workspace_id=?",
            [id],
            |r| r.get(0),
        )?
    } else {
        db.query_row("SELECT version FROM zeek_settings WHERE id=1", [], |r| {
            r.get(0)
        })?
    };
    if req.version != Some(version) {
        return Err(
            Error::new(412, "version_conflict", "The resource version changed.")
                .details(json!({"expected_version":req.version,"current_version":version})),
        );
    }
    Ok(())
}

pub(super) fn patch(req: &Call, revision: Revision) -> Result<Change> {
    validate_patch(req)?;
    let mut doc = revision.doc.clone();
    let mut update = req.body.clone();
    if revision.scope.id.is_some() {
        reset(&mut doc["settings"], &mut update)?;
    }
    settings::merge(&mut doc["settings"], &update);
    selected(&doc["settings"], revision.scope.id.is_some())?;
    if doc == revision.doc {
        let path = revision.scope.file(NAME);
        return Change::from_bytes(revision.scope, path, revision.bytes.clone(), revision.bytes);
    }
    revision.write(&doc)
}

fn baseline(db: &Connection) -> Result<Value> {
    let raw: String = db.query_row(
        "SELECT settings FROM zeek_configuration_defaults WHERE id=1",
        [],
        |r| r.get(0),
    )?;
    selected(&serde_json::from_str(&raw)?, false)
}

fn prior(db: &Connection, key: &str) -> Result<Option<(i64, String, String)>> {
    Ok(db.query_row("SELECT location_epoch,digest,inherited_digest FROM zeek_configuration_sources WHERE scope=?",
        [key],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?)
}

fn parent_digest(db: &Connection) -> Result<String> {
    prior(db, "")?.map(|v| v.1).ok_or_else(conflict)
}

fn layer(db: &Connection, key: &str) -> Result<Value> {
    let raw: String = db.query_row(
        "SELECT layer_json FROM zeek_configuration_sources WHERE scope=?",
        [key],
        |r| r.get(0),
    )?;
    Ok(serde_json::from_str(&raw)?)
}

/// A caller may change many files at once. Publish the user source first so
/// workspace projections inherit that same committed configuration revision.
pub(super) fn publish(
    db: &Connection,
    req: &Call,
    revision: &Revision,
    from_file: bool,
) -> Result<()> {
    let source = &revision.scope;
    let key = source.key();
    let previous = prior(db, key)?;
    let inherited_hash = if source.id.is_some() {
        parent_digest(db)?
    } else {
        String::new()
    };
    let state = (
        source.location_epoch,
        revision.digest.clone(),
        inherited_hash.clone(),
    );
    if previous.as_ref() == Some(&state) {
        return Ok(());
    }
    if from_file && (previous.is_some() || revision.bytes.is_some()
        || db.prepare_cached("SELECT 1 FROM zeek_providers WHERE workspace_id IS ? AND deleted=0 AND root<>''")?
            .exists([source.id.as_deref()])?) {
        providers::synchronize(
            db,
            req,
            &source.root,
            source.id.as_deref(),
            &revision.doc["providers"],
        )?;
    }
    let defaults = baseline(db)?;
    let snapshot = revision.layer()?;
    let mut layers = vec![
        json!({"scope":"builtin","qualified_name":"builtin:settings",
        "writable":false,"digest":digest(&defaults)?}),
    ];
    let overrides = selected(&revision.doc["settings"], source.id.is_some())?;
    let mut service = settings::read(db)?;
    let (inherited, mut effective) = if source.id.is_some() {
        layers.push(layer(db, "")?);
        let mut input = selected(&service, false)?;
        input["model_ref"] = input["default_model_ref"].clone();
        input["execution_mode"] = json!("trusted_local");
        (input.clone(), input)
    } else {
        (json!({}), defaults)
    };
    layers.push(snapshot.clone());
    settings::merge(&mut effective, &overrides);
    let hashes = if source.id.is_some() {
        json!([inherited_hash, revision.digest])
    } else {
        json!([revision.digest, null])
    };
    let fingerprint = digest(&json!({"effective":effective,"sources":hashes}))?;
    let version = if let Some(id) = source.id.as_deref() {
        let current: i64 = db.query_row(
            "SELECT configuration_version FROM zeek_workspaces WHERE id=?",
            [id],
            |r| r.get(0),
        )?;
        let version = current
            .checked_add(i64::from(previous.is_some()))
            .ok_or_else(conflict)?;
        db.execute(
            "INSERT INTO zeek_workspace_settings(workspace_id,version,body) VALUES(?,?,?)
            ON CONFLICT(workspace_id) DO UPDATE SET version=excluded.version,body=excluded.body",
            params![id, version, overrides.to_string()],
        )?;
        if version != current {
            db.execute("UPDATE zeek_workspaces SET configuration_version=?,version=version+1,updated_at=? WHERE id=?",
                params![version,req.now,id])?;
        }
        version
    } else {
        let current = service["version"].as_i64().ok_or_else(Error::unavailable)?;
        let version = current
            .checked_add(i64::from(previous.is_some()))
            .ok_or_else(conflict)?;
        settings::merge(&mut service, &effective);
        service["version"] = json!(version);
        if previous.is_some() {
            service["updated_at"] = json!(req.now);
        }
        db.execute(
            "UPDATE zeek_settings SET version=?1,body=?2 WHERE id=1 AND (version<>?1 OR body<>?2)",
            params![version, service.to_string()],
        )?;
        version
    };
    let mut view = json!({"version":version,"config_digest":fingerprint,"source_layers":layers,"effective":effective,
        "overrides":overrides,"inherited":inherited,"diagnostics":[]});
    if source.id.is_none() {
        view["runtime"] = runtime(&revision.doc["settings"])?;
    }
    db.execute("INSERT INTO zeek_configuration_sources(scope,location_epoch,digest,inherited_digest,layer_json,view_json)
        VALUES(?,?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET location_epoch=excluded.location_epoch,
        digest=excluded.digest,inherited_digest=excluded.inherited_digest,layer_json=excluded.layer_json,
        view_json=excluded.view_json",params![key,source.location_epoch,revision.digest,inherited_hash,
            snapshot.to_string(),view.to_string()])?;
    if previous.is_some() || revision.bytes.is_some() {
        let resource = source
            .id
            .as_ref()
            .map_or_else(|| "settings-service".into(), |id| format!("settings-{id}"));
        emit(
            db,
            req,
            "configuration.changed",
            json!({"resource_kind":"settings","resource_id":resource,
            "version":version,"config_digest":fingerprint}),
            json!({}),
        )?;
    }
    Ok(())
}

pub(super) fn read(db: &Connection, req: &Call) -> Result<Reply> {
    if let Some(id) = req.parameter("workspace_id") {
        let raw: String = db
            .query_row(
                "SELECT view_json FROM zeek_configuration_sources WHERE scope=?",
                [id],
                |r| r.get(0),
            )
            .optional()?
            .ok_or_else(Error::missing)?;
        let view: Value = serde_json::from_str(&raw)?;
        let version = view["version"].as_i64().ok_or_else(conflict)?;
        Ok(Reply::json(200, view).version(version))
    } else {
        let running = &req.prepared["running_settings"];
        settings::response(db, running)
    }
}

pub(super) type Sources = BTreeMap<String, Revision>;

struct Candidate {
    scope: Scope,
    prior: Option<(i64, String, String)>,
    backfill: bool,
}

/// Read hashes outside the writer. An unchanged source never enters the shared
/// write queue, even when several callers refresh the same workspace at once.
pub(super) async fn refresh(store: &Store, ids: BTreeSet<String>, force: bool) -> Result<Sources> {
    let root = store.directory().to_path_buf();
    let candidates = store
        .read(move |db| {
            let mut targets = Vec::new();
            for key in ids {
                super::unlocked(db, &key)?;
                let scope =
                    Scope::load(db, &root, (!key.is_empty()).then_some(key.as_str()), false)?;
                targets.push(Candidate {
                    scope,
                    prior: prior(db, &key)?,
                    backfill: key.is_empty()
                        && db
                            .prepare_cached(
                                "SELECT 1 FROM zeek_configuration_sources WHERE scope=''
                         AND json_type(view_json,'$.runtime.oauth') IS NULL",
                            )?
                            .exists([])?,
                });
            }
            Ok(targets)
        })
        .await?;
    let (revisions, pins) = tokio::task::spawn_blocking(move || {
        let mut result = BTreeMap::new();
        let mut pins = Vec::new();
        let mut inheritance = String::new();
        for Candidate {
            mut scope,
            prior,
            backfill,
        } in candidates
        {
            if scope.id.is_none() {
                scope.pin_identity()?;
            }
            let bytes = scope.read(&scope.file(NAME))?;
            let digest = hash(bytes.as_deref());
            let state = (scope.location_epoch, digest.clone(), inheritance.clone());
            if scope.id.is_none() {
                inheritance = digest;
            }
            let changed = prior.as_ref() != Some(&state) || backfill;
            if changed || force {
                let key = scope.key().to_owned();
                if changed {
                    pins.push((key.clone(), prior, state));
                }
                result.insert(key, Revision::parse(scope, bytes)?);
            }
        }
        Ok::<_, Error>((result, pins))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    if pins.is_empty() {
        return Ok(revisions);
    }
    let mut req = Call::new("refreshConfiguration");
    req.epoch = store.epoch().to_owned();
    let root = store.directory().to_path_buf();
    store
        .write(move |db| {
            for (key, expected, next) in pins {
                super::unlocked(db, &key)?;
                let revision = revisions.get(&key).ok_or_else(conflict)?;
                revision.scope.verify(db, Path::new(&root), false)?;
                let current = prior(db, &key)?;
                if current.as_ref() == Some(&next) {
                    if key.is_empty() {
                        // Upgrade the projection of an unchanged source without
                        // changing its public version or emitting a mutation.
                        let limits = runtime(&revision.doc["settings"])?;
                        db.execute(
                            "UPDATE zeek_configuration_sources SET view_json=json_set(view_json,'$.runtime',json(?))
                             WHERE scope='' AND json_type(view_json,'$.runtime.oauth') IS NULL",
                            [limits.to_string()],
                        )?;
                    }
                    continue;
                }
                if current != expected || !key.is_empty() && parent_digest(db)? != next.2 {
                    return Err(conflict());
                }
                publish(db, &req, revision, true)?;
            }
            Ok(revisions)
        })
        .await
}
