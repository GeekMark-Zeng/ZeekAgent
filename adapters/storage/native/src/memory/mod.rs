//! User, workspace and coordinator memories share storage, never authority.
//! The full-text and vector indexes contain only rebuildable projections.
pub(crate) mod experience;
mod facts;
mod input;
mod recall;
pub(crate) use input::verify_recall;
pub use input::{Recall, recall_for_run};
mod coordination;
pub(crate) mod extraction;
mod history;
pub(crate) mod jobs;
pub(crate) mod semantic;
mod tools;
pub(crate) mod transfer;
pub(crate) use extraction::extract_completed;
pub(crate) use history::import_history;
pub use jobs::{JOB_KINDS, execute_job};

use crate::{
    Call, Error, Reply, RequestKey, Result, Store,
    configuration::validate_api,
    conversations,
    conversations::{digest, messages::tokens},
    emit, new_id, settings,
};
pub use coordination::{coordination, remember_preference};
pub(crate) use coordination::{preference_available, preference_sources};
pub use recall::relevant;
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use std::sync::Arc;
use tokio::sync::Semaphore;
pub use tools::remember;
use zeekagent_memory::{fingerprint, retrieval_expression};

/// The host shares the model admission queue with direct memory searches.
pub fn install_model_limiter(store: &Store, capacity: Arc<Semaphore>) -> Result<()> {
    let live = store.memory_capacity.get_or_init(|| capacity.clone());
    if !Arc::ptr_eq(live, &capacity) {
        return Err(conflict());
    }
    Ok(())
}

pub const SCHEMA: &str = include_str!("schema.sql");
pub const OPERATIONS: &[&str] = &[
    "createMemory",
    "getMemory",
    "patchMemory",
    "deleteMemory",
    "listMemories",
    "searchMemories",
    "listHyperMemories",
    "getHyperMemory",
    "reviseHyperMemory",
    "confirmHyperMemory",
    "forgetHyperMemory",
    "rebuildMemoryIndex",
    "cancelMemoryIndexJob",
    "listMemoryIndexJobs",
    "listMemoryJobs",
];

fn invalid(message: &str) -> Error {
    Error::new(422, "invalid_request", message)
}
fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The current scope does not authorize this memory.",
    )
}
fn conflict() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The memory source or active target changed.",
    )
}
fn stale() -> Error {
    Error::new(412, "version_conflict", "The memory version changed.")
}
fn field<'a>(object: &'a Value, key: &str) -> Result<&'a str> {
    object[key]
        .as_str()
        .filter(|v| !v.trim().is_empty())
        .ok_or_else(|| invalid("A required field is missing."))
}
fn user(db: &Connection) -> Result<String> {
    Ok(db.query_row(
        "SELECT user_id FROM zeek_memory_owner WHERE id=1",
        [],
        |r| r.get(0),
    )?)
}

#[derive(Clone, PartialEq)]
struct Scope {
    kind: String,
    id: String,
}

impl Scope {
    fn coordination(db: &Connection) -> Result<Self> {
        Ok(Self {
            kind: "coordination".into(),
            id: user(db)?,
        })
    }
    fn load(
        db: &Connection,
        level: Option<&str>,
        workspace: Option<&str>,
        session: Option<&str>,
        write: bool,
    ) -> Result<Self> {
        let mut workspace = workspace.map(str::to_owned);
        if let Some(sid) = session {
            conversations::require_session(db, sid, write)?;
            let actual: Option<String> = db.query_row(
                "SELECT workspace_id FROM zeek_sessions WHERE id=?",
                [sid],
                |r| r.get(0),
            )?;
            if workspace.is_some() && workspace != actual {
                return Err(invalid("The session belongs to another workspace."));
            }
            workspace = actual;
        }
        if let Some(id) = &workspace {
            let archived: bool = db
                .query_row(
                    "SELECT archived_at IS NOT NULL FROM zeek_workspaces
                WHERE id=? AND deleted_at IS NULL",
                    [id],
                    |r| r.get(0),
                )
                .optional()?
                .ok_or_else(Error::missing)?;
            if write && archived {
                return Err(denied());
            }
        }
        match level.unwrap_or(if workspace.is_some() {
            "workspace"
        } else {
            "user"
        }) {
            "user" => Ok(Self {
                kind: "user".into(),
                id: user(db)?,
            }),
            "workspace" => Ok(Self {
                kind: "workspace".into(),
                id: workspace.ok_or_else(|| invalid("Select a workspace."))?,
            }),
            _ => Err(invalid("The memory scope is invalid.")),
        }
    }
    fn from_request(db: &Connection, data: &Value, write: bool) -> Result<Self> {
        Self::load(
            db,
            data["scope"].as_str(),
            data["workspace_id"].as_str(),
            data["session_id"].as_str(),
            write,
        )
    }
    fn label(&self) -> &str {
        if self.kind == "workspace" {
            "workspace"
        } else {
            "user"
        }
    }
    fn schema(&self) -> &'static str {
        if self.kind == "coordination" {
            "CoordinationMemory"
        } else {
            "Memory"
        }
    }
}

fn checked(db: &Connection, req: &Call) -> Result<()> {
    if req.epoch.is_empty()
        || !db
            .prepare_cached("SELECT 1 FROM native_profile WHERE id=1 AND epoch=?")?
            .exists([&req.epoch])?
    {
        return Err(conflict());
    }
    Ok(())
}

fn write(db: &Connection, req: &Call) -> Result<Reply> {
    checked(db, req)?;
    if req.operation.contains("Hyper") {
        return coordination::change(db, req);
    }
    match req.operation.as_str() {
        "createMemory" => facts::create(db, req),
        "patchMemory" | "deleteMemory" => facts::change(db, req),
        "rebuildMemoryIndex" => jobs::enqueue(db, req),
        "cancelMemoryIndexJob" => jobs::cancel(db, req),
        _ => Err(Error::missing()),
    }
}

pub async fn dispatch(store: &Arc<Store>, mut req: Call, key: Option<RequestKey>) -> Result<Reply> {
    if !req.epoch.is_empty() && req.epoch != store.epoch() {
        return Err(conflict());
    }
    req.epoch = store.epoch().to_string();
    match req.operation.as_str() {
        "getMemory" => store.read(move |db| facts::get(db, &req)).await,
        "getHyperMemory" | "listHyperMemories" => {
            store.read(move |db| coordination::read(db, &req)).await
        }
        "listMemories" => store.read(move |db| facts::list(db, &req)).await,
        "searchMemories" => semantic::search(store, req).await,
        "listMemoryJobs" | "listMemoryIndexJobs" => {
            store.read(move |db| jobs::list(db, &req)).await
        }
        "createMemory"
        | "reviseHyperMemory"
        | "confirmHyperMemory"
        | "forgetHyperMemory"
        | "rebuildMemoryIndex"
        | "cancelMemoryIndexJob" => {
            if req.operation == "rebuildMemoryIndex" && req.body["index_name"] == "memory_semantic"
            {
                crate::configuration::refresh(store, None).await?;
            }
            if req.operation.contains("Hyper") && req.body["database_epoch"] != req.epoch {
                return Err(conflict());
            }
            let key = key.ok_or_else(|| Error::invalid("An Idempotency-Key is required."))?;
            store.mutate(req, key, |_, _| Ok(()), write).await
        }
        "patchMemory" | "deleteMemory" => store.write(move |db| write(db, &req)).await,
        _ => Err(Error::missing()),
    }
}
