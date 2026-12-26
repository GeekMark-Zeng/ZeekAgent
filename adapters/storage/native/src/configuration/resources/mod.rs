//! Versioned, layered Agent and skill publications. Declarations never grant
//! credentials, task permissions or exemptions from current tool authorization.
mod agents;
mod catalog;
mod completion;
pub(super) mod installations;
mod mcp;
pub(in crate::configuration) use mcp::recover_oauth;
mod mutations;
mod selection;
mod skills;
pub(super) mod transfer;

pub(super) use agents::identity as agent_identity;
pub use mcp::bind_mcp;
pub use mcp::install_address;
#[cfg(windows)]
pub use mcp::install_mcp_sandbox;
pub(crate) use mcp::request_close_session;
pub use mcp::rounds as mcp_rounds;
pub use mcp::watch_mcp;
pub use mcp::{McpInvocation, invoke_mcp, mcp_extensions, mcp_job, prepare_mcp};
pub(crate) use mcp::{McpSessions, freeze_mcp_catalog};
pub(super) use mcp::{prune as prune_mcp, recover as recover_mcp};
pub(crate) use selection::attach;
pub use selection::{allowed_tools, selected_skills, use_skill, verify_selection};

use super::{
    Change, Scope, conflict, files, forbidden, invalid, journal, too_large, validation, yaml,
};
use crate::{Call, Error, Reply, RequestKey, Result, Store, conversations::digest, utc_now};
use catalog::{Entries, Entry};
use rusqlite::Connection;
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::{Path, PathBuf},
};

pub(super) const WRITES: &[&str] = &[
    "createAgent",
    "patchAgent",
    "deleteAgent",
    "createSkill",
    "patchSkill",
    "deleteSkill",
    "createMcpServer",
    "patchMcpServer",
    "deleteMcpServer",
];

fn field<'a>(value: &'a Value, name: &str) -> Result<&'a str> {
    value[name]
        .as_str()
        .filter(|v| !v.trim().is_empty())
        .ok_or_else(|| invalid("Missing resource information."))
}

fn diagnostic(code: &str, severity: &str, message: &str, details: Value) -> Value {
    json!({"code":code,"severity":severity,"message":message,"path":null,"details":details})
}

fn managed(owner: Option<&str>) -> &'static str {
    if owner.is_some() {
        "workspace_zeek"
    } else {
        "user_zeek"
    }
}

pub(super) fn public_path(path: &Path) -> Result<String> {
    let raw = path.to_str().ok_or_else(forbidden)?;
    #[cfg(windows)]
    let raw = raw.strip_prefix(r"\\?\").unwrap_or(raw);
    Ok(raw.to_string())
}

struct Source<'a> {
    scope: Option<&'a Scope>,
    layer: &'a str,
    path: Option<String>,
    digest: String,
}

impl Source<'_> {
    fn owner(&self) -> Option<&str> {
        self.scope.and_then(|s| s.id.as_deref())
    }
    fn entry(self, kind: &str, id: &str, definition: Value) -> Result<Entry> {
        let owner = self.owner();
        let name = field(&definition, "name")?.to_owned();
        let path = match (self.scope, &self.path) {
            (Some(scope), Some(path)) => Some(public_path(&scope.root.join(path))?),
            (None, None) => None,
            _ => return Err(conflict()),
        };
        let qualified = if self.layer == "builtin" {
            format!("builtin:{name}")
        } else if let Some(ws) = owner {
            format!("workspace:{ws}:{name}")
        } else {
            format!("user:{name}")
        };
        let value = json!({"id":id,"definition":definition,"enabled":true,"diagnostics":[],
            "source":{"scope":self.layer,"scope_id":owner,"qualified_name":qualified,"path":path,
                "writable":self.layer==managed(owner),"digest":self.digest}});
        Ok(Entry {
            kind: kind.into(),
            owner: owner.unwrap_or_default().into(),
            layer: self.layer.into(),
            name,
            relative_path: self.path,
            enabled: None,
            blocked: false,
            deleted: false,
            value,
        })
    }
}

fn builtin(kind: &str) -> Result<Entries> {
    let mut result = Entries::new();
    if kind == "agent" {
        let main = agents::builtin()?;
        result.insert(main.id().to_owned(), main);
    } else if kind == "skill" {
        skills::builtin(&mut result)?
    }
    Ok(result)
}

pub(super) fn initialize(db: &Connection) -> Result<()> {
    let req = Call::new("initBuiltinResources");
    for kind in ["agent", "skill"] {
        for mut entry in builtin(kind)?.into_values() {
            entry.prepare(None, &req.now)?;
            entry.publish(db, &req)?;
        }
    }
    Ok(())
}

/// Project the same built-in revision that live discovery would publish.
/// Keep the previous catalog row in the immutable version history so a
/// reviewed continuation can verify its original actor before switching.
pub(super) fn import_builtin_agent(db: &Connection) -> Result<()> {
    let mut active = agents::builtin()?;
    let records = catalog::load(db, "agent", None)?;
    let prior = records.get(active.id()).ok_or_else(conflict)?;
    let req = Call::new("initBuiltinResources");
    if prior.active() && active.prepare(Some(prior), &req.now)? {
        active.publish(db, &req)?;
    }
    Ok(())
}

fn delta(material: Entries, old: &Entries) -> Result<Vec<Entry>> {
    let mut rebound = Entries::new();
    for mut item in material.into_values() {
        preserve_skill_identity(&mut item, old)?;
        if rebound.insert(item.id().to_owned(), item).is_some() {
            return Err(conflict());
        }
    }
    let material = rebound;
    let now = utc_now();
    let mut changes = vec![];
    for previous in old
        .values()
        .filter(|p| !p.deleted && !material.contains_key(p.id()) && p.layer != "plugin")
    {
        let mut item = previous.clone();
        item.deleted = true;
        item.prepare(Some(previous), &now)?;
        changes.push(item);
    }
    for (id, mut item) in material {
        if item.prepare(old.get(&id), &now)? {
            changes.push(item);
        }
    }
    Ok(changes)
}

/// Legacy skill IDs include the absolute source location. Relocating a signed
/// profile preserves the resource ID only within the exact same source layer.
fn preserve_skill_identity(item: &mut Entry, previous: &Entries) -> Result<()> {
    if item.kind != "skill" || item.layer != "user_zeek" || previous.contains_key(item.id()) {
        return Ok(());
    }
    let mut candidates = previous.values().filter(|p| {
        p.kind == item.kind
            && p.layer == item.layer
            && p.owner == item.owner
            && p.name == item.name
            && p.relative_path == item.relative_path
    });
    if let Some(existing) = candidates.next() {
        if candidates.next().is_some() {
            return Err(conflict());
        }
        item.value["id"] = json!(existing.id());
    }
    Ok(())
}

fn discover(
    scopes: &mut [Scope],
    home: Option<PathBuf>,
    kind: &str,
    prior: Entries,
) -> Result<Vec<Entry>> {
    let mut catalog = builtin(kind)?;
    let mut budget = 16 * 1024 * 1024usize;
    if kind == "skill"
        && let Some(root) = home
    {
        let mut common = Scope {
            id: None,
            root,
            identity: Value::Null,
            location_epoch: 0,
        };
        common.pin_identity()?;
        skills::scan(&common, "user_common", &mut catalog, &mut budget)?;
    }
    for scope in scopes {
        if scope.id.is_none() {
            scope.pin_identity()?;
        }
        if kind == "agent" {
            agents::scan(scope, &prior, &mut catalog)?;
        } else if kind == "mcp" {
            mcp::scan(scope, &prior, &mut catalog)?;
        } else {
            if scope.id.is_some() {
                skills::scan(scope, "workspace_common", &mut catalog, &mut budget)?;
            }
            skills::scan(
                scope,
                managed(scope.id.as_deref()),
                &mut catalog,
                &mut budget,
            )?;
        }
    }
    delta(catalog, &prior)
}

/// The optional home is supplied only by trusted host assembly. The default
/// never traverses a machine account outside the isolated service profile.
async fn refresh(
    store: &Store,
    workspace: Option<&str>,
    home: Option<&Path>,
    kind: &'static str,
) -> Result<()> {
    if matches!(kind, "skill" | "mcp") {
        installations::check_installed(store, workspace, Some(kind)).await?;
    }
    let owner = workspace.map(str::to_owned);
    let root = store.directory().to_owned();
    let user_home = home
        .map(Path::to_owned)
        .or_else(|| crate::settings::launch().user_home.clone());
    let (scopes, old) = store
        .read(move |db| {
            let mut scopes = vec![Scope::load(db, &root, None, false)?];
            if let Some(id) = owner.as_deref() {
                scopes.push(Scope::load(db, &root, Some(id), false)?);
            }
            Ok((scopes, catalog::load(db, kind, owner.as_deref())?))
        })
        .await?;
    publish_changes(store, scopes, old, user_home, kind).await
}

pub(super) async fn refresh_agent_sources(store: &Store, ids: &BTreeSet<String>) -> Result<()> {
    let projects = ids
        .iter()
        .filter(|id| !id.is_empty())
        .cloned()
        .collect::<Vec<_>>();
    if projects.len() <= 1 {
        return refresh(store, projects.first().map(String::as_str), None, "agent").await;
    }
    // Bound temporary catalogs independently of the number of workspaces.
    // Discovery still runs outside the writer and never loads skills or MCP.
    for chunk in projects.chunks(8) {
        let owners = chunk.to_vec();
        let root = store.directory().to_owned();
        let (scopes, old) = store
            .read(move |db| {
                let mut scopes = vec![Scope::load(db, &root, None, false)?];
                for id in &owners {
                    scopes.push(Scope::load(db, &root, Some(id), false)?);
                }
                Ok((scopes, catalog::agent_sources(db, &owners)?))
            })
            .await?;
        publish_changes(store, scopes, old, None, "agent").await?;
    }
    Ok(())
}

async fn publish_changes(
    store: &Store,
    mut scopes: Vec<Scope>,
    old: Entries,
    user_home: Option<PathBuf>,
    kind: &'static str,
) -> Result<()> {
    let (scopes, changes) = tokio::task::spawn_blocking(move || {
        let home = if kind != "skill" || user_home.is_some() {
            user_home
        } else if scopes[0].directory("home")? {
            Some(scopes[0].root.join("home"))
        } else {
            None
        };
        let changes = discover(&mut scopes, home, kind, old)?;
        Ok::<_, Error>((scopes, changes))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    if changes.is_empty() {
        return Ok(());
    }
    let root = store.directory().to_owned();
    let mut req = Call::new("refreshConfigurationResources");
    req.epoch = store.epoch().into();
    store
        .write(move |db| {
            for scope in scopes {
                super::unlocked(db, scope.key())?;
                scope.verify(db, &root, false)?;
            }
            for item in changes {
                item.publish(db, &req)?;
            }
            Ok(())
        })
        .await
}

pub async fn refresh_resources(
    store: &Store,
    workspace_id: Option<&str>,
    user_home: Option<&Path>,
) -> Result<()> {
    super::refresh(store, workspace_id).await?;
    refresh(store, workspace_id, user_home, "agent").await?;
    refresh(store, workspace_id, user_home, "skill").await
}

/// An unseen workspace declaration can mask a user's approved server.
/// Profiles with no approved tools need no MCP files to admit a conversation.
pub(crate) async fn refresh_mcp_catalog(store: &Store, workspace: Option<&str>) -> Result<()> {
    let owner = workspace.map(str::to_owned);
    let approved = store
        .read(move |db| {
            Ok(db.prepare_cached(
                "SELECT 1 FROM zeek_mcp_tools t JOIN zeek_config_resources r ON t.server_id=r.id
                 WHERE r.owner IN ('',?) AND r.version=t.server_version AND t.deleted=0
                   AND json_extract(t.snapshot_json,'$.enabled')=1
                   AND json_extract(t.snapshot_json,'$.catalog_approved')=1",
            )?.exists([owner])?)
        })
        .await?;
    if approved {
        refresh(store, workspace, None, "mcp").await?;
    }
    Ok(())
}

pub fn bind_agent(db: &Connection, workspace: Option<&str>, reference: &str) -> Result<Value> {
    agents::bind(&catalog::load(db, "agent", workspace)?, reference, "main")
}

pub fn bind_template(db: &Connection, workspace: Option<&str>, reference: &str) -> Result<Value> {
    agents::bind(&catalog::load(db, "agent", workspace)?, reference, "sub")
}

pub fn skills(db: &Connection, workspace: Option<&str>) -> Result<Vec<Value>> {
    Ok(
        catalog::effective(catalog::load(db, "skill", workspace)?.values())
            .into_iter()
            .filter(|item| item["enabled"] == true)
            .collect(),
    )
}

pub(super) fn publish(db: &Connection, req: &Call) -> Result<Reply> {
    mutations::publish(db, req)
}

pub(super) fn relocate(db: &Connection, req: &Call, workspace: &str) -> Result<()> {
    installations::retire_workspace(db, req, workspace)?;
    for kind in ["agent", "skill", "mcp"] {
        let entries = catalog::load(db, kind, Some(workspace))?;
        for old in entries
            .values()
            .filter(|entry| entry.owner == workspace && !entry.deleted)
        {
            let mut row = old.clone();
            row.deleted = true;
            row.enabled = Some(false);
            row.prepare(Some(old), &req.now)?;
            row.publish(db, req)?;
        }
    }
    Ok(())
}

pub(super) async fn dispatch(store: &Store, req: Call, key: Option<RequestKey>) -> Result<Reply> {
    if installations::handles(&req.operation) {
        return installations::dispatch(store, req, key).await;
    }
    if req.operation == "getCatalog" {
        return completion::dispatch(store, req).await;
    }
    if req.operation.contains("Authorization")
        || req.operation.contains("Mcp") && !req.operation.contains("McpServer")
    {
        return mcp::dispatch(store, req, key).await;
    }
    if req.operation == "validateSkill" {
        return skills::validate(&req);
    }
    let (kind, parameter) = if req.operation.contains("Agent") {
        ("agent", "agent_id")
    } else if req.operation.contains("McpServer") {
        ("mcp", "server_id")
    } else {
        ("skill", "skill_id")
    };
    let id = req.parameter(parameter).map(str::to_owned);
    let (key, replayed) = super::replay(store, key).await?;
    if let Some(reply) = replayed {
        return Ok(reply);
    }
    let list = req.operation.starts_with("list");
    let create = req.operation.starts_with("create");
    let owner = if list {
        req.query.get("workspace_id").cloned()
    } else if create {
        let scope = &req.body["write_scope"];
        match scope["scope"].as_str() {
            Some("user") if scope["workspace_id"].is_null() => None,
            Some("workspace") => Some(field(scope, "workspace_id")?.to_owned()),
            _ => return Err(invalid("Select a write scope.")),
        }
    } else {
        let lookup = id.clone().ok_or_else(Error::missing)?;
        store
            .read(move |db| catalog::owner(db, kind, &lookup))
            .await?
    };
    if !list || !req.query.contains_key("cursor") && !req.query.contains_key("snapshot_cursor") {
        refresh(store, owner.as_deref(), None, kind).await?;
    }
    if list {
        return store
            .read(move |db| {
                let mut reply = catalog::page(db, &req, kind, owner.as_deref())?;
                if kind == "mcp" {
                    for row in reply.body["items"].as_array_mut().ok_or_else(conflict)? {
                        mcp::oauth::decorate(db, row)?;
                    }
                }
                Ok(reply)
            })
            .await;
    }
    if req.operation.starts_with("get") {
        return store
            .read(move |db| {
                let id = id.ok_or_else(Error::missing)?;
                let item = catalog::load(db, kind, owner.as_deref())?
                    .remove(&id)
                    .filter(|row| row.exists())
                    .ok_or_else(Error::missing)?;
                let version = item.version();
                installations::require_current(db, &item)?;
                let mut item = item;
                if kind == "mcp" {
                    mcp::oauth::decorate(db, &mut item.value)?;
                }
                Ok(Reply::json(200, item.value).version(version))
            })
            .await;
    }
    mutations::write(store, req, key, kind, id, owner).await
}
