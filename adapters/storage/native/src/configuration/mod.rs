//! Configuration publication binds immutable provider and settings snapshots to
//! their actual source files. Only an already authorized request may write them.
mod document;
pub(crate) use document::admission_runtime;
pub use document::{CommandImage, container_settings, container_settings_on_disk};
mod files;
mod history;
mod journal;
mod resources;
mod validation;
pub(crate) use validation::{check as validate_api, schema as api_schema};
mod yaml;

use crate::{Call, Error, Reply, RequestKey, Result, Store, providers, settings};
use rusqlite::{Connection, OptionalExtension};
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};

pub(crate) use files::{Change, Scope};
pub(crate) use history::{import_history, relocate_profile, verify_user_catalog};
pub(crate) use resources::attach;
pub use resources::install_address;
#[cfg(windows)]
pub use resources::install_mcp_sandbox;
pub(crate) use resources::installations::cancel_installation;
pub(crate) use resources::installations::history::verify_plugins_at;
pub use resources::installations::installation_job;
pub(crate) use resources::installations::{capture_package, decode_package};
pub use resources::mcp_rounds;
pub(crate) use resources::request_close_session;
pub(crate) use resources::transfer::{export_workspace, import_workspace, preview_import};
pub use resources::watch_mcp;
pub use resources::{McpInvocation, invoke_mcp, mcp_extensions, mcp_job, prepare_mcp};
pub(crate) use resources::{McpSessions, freeze_mcp_catalog, refresh_mcp_catalog};
pub use resources::{
    allowed_tools, bind_agent, bind_mcp, bind_template, refresh_resources, selected_skills, skills,
    use_skill, verify_selection,
};
pub(crate) use yaml::{encode as encode_yaml, parse as decode_yaml};

/// Parse one inert, bounded document with the same rules as native profile
/// admission. The offline exporter must never expand aliases or execute tags.
pub fn parse_document(bytes: &[u8]) -> Result<serde_json::Value> {
    yaml::parse(bytes)
}

pub const SCHEMA: &str = concat!(
    include_str!("schema.sql"),
    "\n",
    include_str!("resources/schema.sql"),
    "\n",
    include_str!("resources/mcp/schema.sql"),
    "\n",
    include_str!("resources/mcp/oauth/schema.sql"),
    "\n",
    include_str!("resources/installations/schema.sql")
);
pub(crate) fn initialize(db: &Connection) -> Result<()> {
    db.execute_batch(SCHEMA)?;
    resources::initialize(db)
}
pub const OPERATIONS: &[&str] = &[
    "getServiceSettings",
    "patchServiceSettings",
    "getWorkspaceConfiguration",
    "patchWorkspaceConfiguration",
    "listAgents",
    "getAgent",
    "createAgent",
    "patchAgent",
    "deleteAgent",
    "listSkills",
    "getSkill",
    "createSkill",
    "patchSkill",
    "deleteSkill",
    "validateSkill",
    "getCatalog",
    "listPlugins",
    "getPlugin",
    "patchPlugin",
    "deletePlugin",
    "planSkillImport",
    "planPluginImport",
    "getInstallationPlan",
    "executeInstallationPlan",
    "listMcpServers",
    "getMcpServer",
    "createMcpServer",
    "patchMcpServer",
    "deleteMcpServer",
    "createMcpConnection",
    "closeMcpConnection",
    "listMcpConnections",
    "listMcpTools",
    "patchMcpTool",
    "createMcpAuthorization",
    "getAuthorization",
    "completeAuthorizationCallback",
];

fn invalid(reason: &str) -> Error {
    Error::new(422, "invalid_request", reason)
}
fn forbidden() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The managed source is unavailable or outside the authorized scope.",
    )
}
fn conflict() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The configuration changed. Read its current version before saving.",
    )
}
fn too_large() -> Error {
    Error::new(
        413,
        "payload_too_large",
        "The managed resource exceeds the safe document size.",
    )
}

fn writable(name: &str) -> bool {
    if name == "importWorkspaceDeclarations" {
        return true;
    }
    if resources::WRITES.contains(&name) || crate::workflows::WRITES.contains(&name) {
        return true;
    }
    matches!(
        name,
        "patchServiceSettings"
            | "patchWorkspaceConfiguration"
            | "createProvider"
            | "patchProvider"
            | "deleteProvider"
            | "migrateProviderScope"
    )
}

pub(crate) fn unlocked(db: &Connection, scope: &str) -> Result<()> {
    if db
        .prepare_cached("SELECT 1 FROM zeek_configuration_claims WHERE scope=?")?
        .exists([scope])?
    {
        return Err(conflict().retryable());
    }
    Ok(())
}

pub(crate) fn relocate_workspace(
    db: &Connection,
    req: &Call,
    workspace: &str,
    previous_identity: &serde_json::Value,
) -> Result<()> {
    if db.is_autocommit()
        || !db
            .prepare_cached("SELECT 1 FROM native_profile WHERE id=1 AND epoch=?")?
            .exists([&req.epoch])?
    {
        return Err(conflict());
    }
    unlocked(db, workspace)?;
    let (root,identity,epoch):(String,String,i64)=db.query_row(
        "SELECT canonical_root,root_identity,location_epoch FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL",
        [workspace],|row|Ok((row.get(0)?,row.get(1)?,row.get(2)?)))?;
    let changed = serde_json::from_str::<serde_json::Value>(&identity)? != *previous_identity;
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_mcp_connections c JOIN zeek_sessions s ON s.id=c.session_id
        WHERE s.workspace_id=? AND c.status NOT IN ('disconnected','failed')",
        )?
        .exists([workspace])?
    {
        return Err(conflict());
    }
    providers::relocate(db, req, workspace, &root, epoch, changed)?;
    resources::relocate(db, req, workspace)?;
    db.execute(
        "DELETE FROM zeek_workspace_settings WHERE workspace_id=?",
        [workspace],
    )?;
    db.execute(
        "DELETE FROM zeek_configuration_sources WHERE scope=?",
        [workspace],
    )?;
    db.execute(
        "UPDATE zeek_workspaces SET configuration_version=configuration_version+1 WHERE id=?",
        [workspace],
    )?;
    Ok(())
}

fn scopes(id: Option<&str>) -> BTreeSet<String> {
    std::iter::once(String::new())
        .chain(id.map(str::to_owned))
        .collect()
}

pub async fn startup(store: &Store) -> Result<()> {
    journal::recover(store).await?;
    resources::recover_oauth(store).await?;
    resources::recover_mcp(store).await?;
    refresh(store, None).await
}

pub(crate) async fn publish_workflow(
    store: &Store,
    mut req: Call,
    key: Option<RequestKey>,
    changes: Vec<Change>,
) -> Result<Reply> {
    if !crate::workflows::WRITES.contains(&req.operation.as_str())
        || !req.epoch.is_empty() && req.epoch != store.epoch()
        || changes.is_empty()
    {
        return Err(conflict());
    }
    req.epoch = store.epoch().to_owned();
    for item in &changes {
        let folder = item.scope.file("workflows/");
        let file = item.path.strip_prefix(&folder).ok_or_else(forbidden)?;
        if file.contains(['/', '\\', ':'])
            || !file.ends_with(".yaml") && !file.ends_with(".yml")
            || item.scope.id != changes[0].scope.id
        {
            return Err(forbidden());
        }
    }
    journal::commit(store, req, key, changes).await
}

pub async fn refresh(store: &Store, workspace_id: Option<&str>) -> Result<()> {
    document::refresh(store, scopes(workspace_id), false)
        .await
        .map(|_| ())
}

pub(crate) async fn refresh_provider_sources(store: &Store, ids: BTreeSet<String>) -> Result<()> {
    document::refresh(store, ids, false).await.map(|_| ())
}

fn apply(db: &Connection, req: &Call, revisions: &[document::Revision]) -> Result<Reply> {
    if req.operation == "importWorkspaceDeclarations" {
        return resources::transfer::publish(db, req, revisions);
    }
    if crate::workflows::WRITES.contains(&req.operation.as_str()) {
        return crate::workflows::publish(db, req);
    }
    if resources::WRITES.contains(&req.operation.as_str()) {
        return resources::publish(db, req);
    }
    let settings = OPERATIONS.contains(&req.operation.as_str());
    let reply = if settings {
        document::check_version(db, req)?;
        None
    } else {
        Some(providers::handle(db, req)?)
    };
    if revisions.is_empty() {
        return Err(conflict());
    }
    for revision in revisions {
        if !settings
            && providers::exported(db, revision.scope.id.as_deref())? != revision.doc["providers"]
        {
            return Err(conflict());
        }
        document::publish(db, req, revision, false)?;
    }
    if let Some(reply) = reply {
        Ok(reply)
    } else {
        document::read(db, req)
    }
}

pub(super) async fn replay(
    store: &Store,
    key: Option<RequestKey>,
) -> Result<(Option<RequestKey>, Option<Reply>)> {
    if let Some(key) = key {
        store
            .read(move |db| {
                let saved = key.saved(db)?;
                Ok((Some(key), saved))
            })
            .await
    } else {
        Ok((None, None))
    }
}

pub async fn dispatch(store: &Store, mut req: Call, key: Option<RequestKey>) -> Result<Reply> {
    if !req.epoch.is_empty() && req.epoch != store.epoch() {
        return Err(conflict());
    }
    if !OPERATIONS.contains(&req.operation.as_str()) {
        return Err(Error::missing());
    }
    req.epoch = store.epoch().to_owned();
    req.prepared = json!({"running_settings":req.prepared["running_settings"],"service_limits":req.prepared["service_limits"]});
    if req.operation == "getCatalog"
        || req.operation.contains("Authorization")
        || resources::installations::handles(&req.operation)
        || req.operation.contains("Agent")
        || req.operation.contains("Skill")
        || req.operation.contains("Mcp")
    {
        let mcp = req.operation.contains("Mcp");
        let result = resources::dispatch(store, req, key).await;
        if mcp {
            resources::prune_mcp(store, None).await?;
        }
        return result;
    }
    let id = req.parameter("workspace_id").map(str::to_owned);
    if req.operation.contains("Workspace") != id.is_some() {
        return Err(invalid("Missing or unexpected workspace."));
    }
    let (key, saved) = replay(store, key).await?;
    if let Some(reply) = saved {
        return Ok(reply);
    }
    if writable(&req.operation) {
        let key = key.ok_or_else(|| Error::invalid("An Idempotency-Key is required."))?;
        let mut sources = document::refresh(store, scopes(id.as_deref()), true).await?;
        let source = sources
            .remove(id.as_deref().unwrap_or_default())
            .ok_or_else(conflict)?;
        let req = store
            .read(move |db| {
                document::check_version(db, &req)?;
                Ok(req)
            })
            .await?;
        let (req, change) = tokio::task::spawn_blocking(move || {
            let change = document::patch(&req, source)?;
            Ok::<_, Error>((req, change))
        })
        .await
        .map_err(|_| Error::unavailable())??;
        journal::commit(store, req, Some(key), vec![change]).await
    } else {
        refresh(store, id.as_deref()).await?;
        store.read(move |db| document::read(db, &req)).await
    }
}

pub(crate) async fn provider_sources(store: &Store, req: Call) -> Result<(Call, BTreeSet<String>)> {
    let (req,ids,check_consumers) = store.read(move|db|{
        let mut ids=scopes(req.query.get("workspace_id").map(String::as_str));
        let migration = matches!(req.operation.as_str(),"previewProviderScopeMigration"|"migrateProviderScope");
        let mut check_consumers = migration;
        let mut all = migration;
        if let Some(target)=req.body["write_scope"]["workspace_id"].as_str(){ids.insert(target.to_owned());}
        if let Some(id)=req.parameter("provider_id")
            && let Some((owner,name)) = db.query_row(
                "SELECT workspace_id,source_key FROM zeek_providers WHERE id=? AND deleted=0",
                [id],|r|Ok((r.get::<_,Option<String>>(0)?,r.get::<_,String>(1)?))
            ).optional()? {
            // A user alias can be referenced by a workspace that has not yet
            // been opened since a file edit. Only alias mutations need this scan.
            check_consumers |= req.operation=="deleteProvider"
                || req.operation=="patchProvider" && req.body["definition"]["name"].as_str().is_some_and(|v| v!=name);
            all |= owner.is_none() && check_consumers;
            ids.extend(owner);
        }
        if all {
            let mut stmt=db.prepare_cached("SELECT id FROM zeek_workspaces WHERE deleted_at IS NULL AND archived_at IS NULL")?;
            ids.extend(stmt.query_map([],|r|r.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?);
        }
        Ok((req,ids,check_consumers))
    }).await?;
    if check_consumers {
        resources::refresh_agent_sources(store, &ids).await?;
    }
    Ok((req, ids))
}

pub(crate) async fn provider_write(
    store: &Store,
    mut req: Call,
    key: Option<RequestKey>,
    ids: BTreeSet<String>,
) -> Result<Reply> {
    let mut sources = document::refresh(store, ids, true).await?;
    if req.operation == "createProvider" {
        req.prepared["provider_source_id"] = json!(crate::new_id("source"))
    }
    if req.operation == "migrateProviderScope" {
        req = providers::stage_migration(store, req).await?;
    }
    let (req, prepared) = store
        .write(move |db| {
            let migration = req.operation == "migrateProviderScope";
            let mut writes = if migration {
                providers::rewrites(db, &req)?
            } else {
                BTreeMap::new()
            };
            db.execute_batch("SAVEPOINT configuration_preview")?;
            let preview = (|| -> Result<_> {
                let mut result = vec![];
                let response = providers::handle(db, &req)?;
                if !migration {
                    let selected: Option<String> = if req.operation == "deleteProvider" {
                        db.query_row(
                            "SELECT workspace_id FROM zeek_providers WHERE id=?",
                            [req.parameter("provider_id")],
                            |r| r.get(0),
                        )?
                    } else {
                        response.body["source"]["scope_id"]
                            .as_str()
                            .map(String::from)
                    };
                    writes.insert(selected.unwrap_or_default(), None);
                }
                // Reading the complete catalog to check aliases never grants
                // authority to rewrite another scope's configuration.
                for (name, patch) in writes {
                    let source = sources.remove(&name).ok_or_else(conflict)?;
                    let mut doc = source.doc.clone();
                    doc["providers"] = providers::exported(db, source.scope.id.as_deref())?;
                    if let Some(changes) = patch {
                        settings::merge(&mut doc["settings"], &changes);
                    }
                    if doc != source.doc || !migration && response.status != 204 {
                        result.push((source, doc));
                    }
                }
                Ok(result)
            })();
            db.execute_batch("ROLLBACK TO configuration_preview; RELEASE configuration_preview")?;
            Ok((req, preview?))
        })
        .await?;
    let writes = tokio::task::spawn_blocking(move || {
        prepared
            .into_iter()
            .map(|(source, value)| source.write(&value))
            .collect::<Result<Vec<_>>>()
    })
    .await
    .map_err(|_| Error::unavailable())??;
    journal::commit(store, req, key, writes).await
}
