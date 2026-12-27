//! Workflow application service. Source mutation, immutable compilation and
//! execution checkpoints use the same authenticated profile as ordinary turns.
use crate::{
    Call, Error, Reply, RequestKey, Result, Store,
    configuration::{self, Change, Scope},
    conversations::{self, pages::Page},
    execution::{self, Lease},
    new_id, visible_run,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{collections::BTreeSet, path::Path};
use zeekagent_workflows::{self as kernel, Graph, digest};

pub const SCHEMA: &str = include_str!("schema.sql");
pub const WRITES: &[&str] = &[
    "createWorkflow",
    "patchWorkflow",
    "deleteWorkflow",
    "createWorkflowVersion",
];
pub const OPERATIONS: &[&str] = &[
    "createWorkflow",
    "patchWorkflow",
    "deleteWorkflow",
    "createWorkflowVersion",
    "listWorkflows",
    "getWorkflow",
    "listWorkflowVersions",
    "getWorkflowVersion",
    "validateWorkflow",
    "convertWorkflow",
    "runWorkflow",
    "getDebugState",
    "getBreakpoints",
    "setBreakpoints",
    "stepWorkflow",
    "updateDebugState",
    "listCommands",
    "executeCommand",
];

fn conflict() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "A workflow or one of its references changed.",
    )
}
fn stale() -> Error {
    Error::new(
        412,
        "version_conflict",
        "The expected workflow revision is stale.",
    )
}
fn forbidden() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The workflow exceeds its current authority.",
    )
}
fn invalid() -> Error {
    Error::new(
        422,
        "invalid_workflow",
        "Invalid workflow document or request.",
    )
}
fn convert(error: kernel::Error) -> Error {
    let (status, code) = match error {
        kernel::Error::UnsupportedCode => (422, "node_type_not_supported"),
        kernel::Error::Permission => (403, "permission_denied"),
        kernel::Error::Limit => (413, "payload_too_large"),
        kernel::Error::Conflict | kernel::Error::Stale => (409, "dependency_conflict"),
        kernel::Error::Unknown => return Error::outstanding(),
        _ => (422, "invalid_workflow"),
    };
    Error::new(status, code, &error.to_string())
}

fn compile(doc: &Value) -> Result<Graph> {
    kernel::compile(doc).map_err(|e|{
        if e==kernel::Error::UnsupportedCode{
            let id=doc["nodes"].as_object().and_then(|nodes|nodes.iter()
                .find(|(_,node)|node["type"]=="code").map(|(name,_)|name));
            convert(e).details(json!({"node_id":id,"node_type":"code","current_phase":"V1","supported_phase":"V2"}))
        }else{convert(e)}
    })
}

fn field<'a>(value: &'a Value, key: &str) -> Result<&'a str> {
    value[key]
        .as_str()
        .filter(|v| !v.trim().is_empty() && !v.contains('\0'))
        .ok_or_else(invalid)
}
fn parameter<'a>(req: &'a Call, key: &str) -> Result<&'a str> {
    req.parameter(key).ok_or_else(Error::missing)
}
fn ensure_fields(data: &Value, keys: &[&str]) -> Result<()> {
    if !data
        .as_object()
        .is_some_and(|m| m.keys().all(|key| keys.contains(&key.as_str())))
    {
        return Err(invalid());
    }
    Ok(())
}

fn bool_field(data: &Value, key: &str, default: bool) -> Result<bool> {
    data.get(key)
        .map_or(Ok(default), |v| v.as_bool().ok_or_else(invalid))
}
fn versioned(row: Value) -> Result<Reply> {
    let rev = row["version"].as_i64().ok_or_else(conflict)?;
    Ok(Reply::json(200, row).version(rev))
}

fn version(db: &Connection, workflow: &str, id: &str) -> Result<Value> {
    let data: String = db
        .prepare_cached(
            "SELECT snapshot_json FROM zeek_workflow_versions WHERE id=? AND workflow_id=?",
        )?
        .query_row([id, workflow], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    let doc: Value = serde_json::from_str(&data)?;
    if doc["id"] != id || doc["workflow_id"] != workflow {
        return Err(conflict());
    }
    Ok(doc)
}

fn decode(input: &Value) -> Result<Value> {
    match field(input, "format")? {
        "json" => {
            ensure_fields(input, &["format", "document"])?;
            Ok(input["document"].clone())
        }
        "yaml" => {
            ensure_fields(input, &["format", "yaml"])?;
            decode_yaml(field(input, "yaml")?.as_bytes())
        }
        _ => Err(invalid()),
    }
}
fn decode_yaml(raw: &[u8]) -> Result<Value> {
    configuration::decode_yaml(raw).map_err(|e| {
        if e.status == 413 {
            e
        } else {
            invalid().details(json!({"line":1}))
        }
    })
}
fn bytes(data: &[u8]) -> String {
    zeekagent_verification::bytes_digest(data)
}
fn source_id(doc: &str, owner: Option<&str>) -> String {
    let hash = digest(&json!({"name":doc,"workspace_id":owner}));
    format!("workflow_{}", &hash[7..39])
}

pub(crate) fn require_unused(db: &Connection, kind: &str, id: &str) -> Result<()> {
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_workflow_uses u JOIN zeek_workflow_versions v ON v.id=u.version_id
         JOIN zeek_workflows w ON w.id=v.workflow_id
         WHERE u.kind=? AND u.resource_id=? AND w.deleted=0",
        )?
        .exists([kind, id])?
    {
        return Err(conflict());
    }
    Ok(())
}

mod catalog;
mod plugins;
pub(crate) use plugins::{
    publish_plugin_template, retire_plugin, set_plugin_enabled, validate_plugin_template,
};
mod commands;
pub use commands::commands_catalog;
mod debug;
pub(crate) mod draft;
mod history;
pub(crate) use history::{import_history, relocate_profile};
mod dependencies;
mod inline;
pub use inline::{begin_tool, finish_tool};
pub(crate) use inline::{catalog_for_turn, only_suspended_root, owns_control_step, waiting_tool};
mod replay;
mod transfer;
pub(crate) use transfer::{export_workspace, import_workspace, preview_import};
mod run;
pub(crate) use catalog::publish;
pub(crate) use dependencies::{Delegation, delegation, guard};
pub use dependencies::{actor_binding, agent_read_only, expected_model};
pub(crate) use replay::admit_replay;
pub use run::{Progress, Work, advance, complete, complete_reviewed};
pub(crate) use run::{admit_retry, prepare_retry};

fn conversion(req: &mut Call) -> Result<()> {
    let body = &req.body;
    ensure_fields(
        body,
        &[
            "source",
            "target",
            "document",
            "yaml",
            "session_id",
            "through_message_id",
        ],
    )?;
    let kind = field(body, "source")?;
    let target = field(body, "target")?;
    let doc = match kind {
        "graph" => body["document"].clone(),
        "yaml" => decode_yaml(field(body, "yaml")?.as_bytes())?,
        _ => return Err(invalid()),
    };
    if !matches!(target, "graph" | "yaml") {
        return Err(invalid());
    }
    let graph = compile(&doc)?;
    let mut links = BTreeSet::new();
    for (_, spec) in graph.scopes() {
        match field(spec, "type")? {
            "agent" => {
                links.insert(format!("agent:{}", field(spec, "agent_ref")?));
                if let Some(model) = spec["model_ref"].as_str() {
                    links.insert(format!("model:{model}"));
                }
            }
            "mcp_tool" => {
                links.insert(format!(
                    "mcp:{}:{}",
                    field(spec, "server_ref")?,
                    field(spec, "tool_name")?
                ));
            }
            "subgraph" => {
                links.insert(format!("workflow:{}", field(spec, "workflow_ref")?));
            }
            _ => {}
        }
    }
    let yaml = if target == "yaml" {
        Some(String::from_utf8(configuration::encode_yaml(&doc)?).map_err(|_| invalid())?)
    } else {
        None
    };
    let mut notices = vec![json!({"code":"workflow_draft_uncompiled","severity":"info",
        "message":"The draft preserves declarations. Check dependencies and permissions before running.",
        "details":{}})];
    let used = if kind == "yaml" { "yaml" } else { "document" };
    let unused = body
        .as_object()
        .unwrap()
        .keys()
        .filter(|s| !matches!(s.as_str(), "source" | "target") && s.as_str() != used)
        .collect::<Vec<_>>();
    if !unused.is_empty() {
        notices.push(json!({"code":"unused_conversion_fields","severity":"warning",
        "message":"The selected input format does not use these fields.","details":{"fields":unused}}));
    }
    req.prepared = json!({"document":(target=="graph").then_some(doc),"yaml":yaml,
        "diagnostics":notices,"inferred_dependencies":links,"requires_confirmation":true});
    Ok(())
}

fn read(db: &Connection, req: &Call) -> Result<Reply> {
    match req.operation.as_str() {
        "listWorkflows" | "listWorkflowVersions" => catalog::list(db, req),
        "getWorkflow" => {
            versioned(catalog::item(db, parameter(req, "workflow_id")?)?["source"].clone())
        }
        "getWorkflowVersion" => {
            let parent = parameter(req, "workflow_id")?;
            catalog::item(db, parent)?;
            versioned(version(db, parent, parameter(req, "version_id")?)?)
        }
        "validateWorkflow" => {
            ensure_fields(&req.body, &["source", "workspace_id"])?;
            let source = decode(&req.body["source"])?;
            let graph = compile(&source)?;
            let scope = req.body["workspace_id"].as_str();
            let id = source_id(field(&source, "id")?, scope);
            let dependencies = dependencies::freeze(db, &graph, scope, &id)?;
            Ok(Reply::json(
                200,
                json!({"valid":true,"diagnostics":[],
                "compiled_graph_digest":graph.fingerprint(&dependencies["digests"])}),
            ))
        }
        _ => Err(Error::missing()),
    }
}

pub async fn dispatch(store: &Store, mut req: Call, key: Option<RequestKey>) -> Result<Reply> {
    if !req.epoch.is_empty() && req.epoch != store.epoch() {
        return Err(conflict());
    }
    req.epoch = store.epoch().to_owned();
    let (key, prior) = configuration::replay(store, key).await?;
    if let Some(response) = prior {
        return Ok(response);
    }
    if matches!(req.operation.as_str(), "listCommands" | "executeCommand") {
        return commands::dispatch(store, req, key).await;
    }
    if matches!(req.operation.as_str(), "getBreakpoints" | "getDebugState") {
        return store.read(move |db| debug::read(db, &req)).await;
    }
    if matches!(
        req.operation.as_str(),
        "setBreakpoints" | "stepWorkflow" | "updateDebugState"
    ) {
        return store
            .mutate(req, key.ok_or_else(invalid)?, |_, _| Ok(()), debug::change)
            .await;
    }
    if req.operation == "convertWorkflow" {
        if req.body["source"] == "conversation" {
            return draft::accept(store, req, key.ok_or_else(invalid)?).await;
        }
        return store
            .mutate(
                req,
                key.ok_or_else(invalid)?,
                |_, req| conversion(req),
                |_, req| Ok(Reply::json(200, req.prepared.clone())),
            )
            .await;
    }
    let (req, owner, plugin) = store
        .read(move |db| {
            let owner = catalog::owner(db, &req)?;
            let plugin = if let Some(id) = req.parameter("workflow_id") {
                db.prepare_cached(
                    "SELECT 1 FROM zeek_workflows WHERE id=? AND plugin_id IS NOT NULL",
                )?
                .exists([id])?
            } else {
                false
            };
            Ok((req, owner, plugin))
        })
        .await?;
    let writing = WRITES.contains(&req.operation.as_str());
    if writing || matches!(req.operation.as_str(), "runWorkflow" | "validateWorkflow") {
        configuration::refresh_resources(store, owner.as_deref(), None).await?;
    }
    if plugin && writing {
        return plugins::change(store, req, key).await;
    }
    if owner.is_some() {
        catalog::refresh(store, None, false).await?;
    }
    let scope = catalog::refresh(store, owner, writing).await?;
    if writing {
        return catalog::change(store, req, key, scope).await;
    }
    if req.operation == "runWorkflow" {
        return store
            .mutate(req, key.ok_or_else(invalid)?, run::prepare, run::admit)
            .await;
    }
    store.read(move |db| read(db, &req)).await
}
