//! Standard-mode child work shares only the run lease and provider gate.
//! Candidate directories are reconstructed by the scoped tool adapter.
use crate::workers::call;
use serde_json::{Value, json};
use std::{collections::BTreeSet, future::Future, sync::Arc};
use zeekagent_model_api::{ModelRequest, ModelResponse, ToolCall};
use zeekagent_models::client::Cancellation;
use zeekagent_storage::{
    Error, Result, Store,
    delegations::{self, Child},
    execution::{self, Lease},
};

pub(crate) trait TaskHost: Send + Sync {
    fn module_capture(
        &self,
        _lease: Arc<Lease>,
    ) -> impl Future<Output = Result<delegations::pipeline::Capture>> + Send {
        std::future::ready(Err(invalid()))
    }
    fn tools(&self, lease: &Lease) -> BTreeSet<String>;
    fn snapshot(&self, lease: Arc<Lease>) -> impl Future<Output = Result<String>> + Send;
    fn generate(
        &self,
        lease: Arc<Lease>,
        invocation: &str,
        request: &ModelRequest,
        key: &str,
        cancel: &Cancellation,
    ) -> impl Future<Output = Result<ModelResponse>> + Send;
    fn inspect(
        &self,
        lease: Arc<Lease>,
        invocation: &str,
        tool: &ToolCall,
        key: &str,
        cancel: &Cancellation,
    ) -> impl Future<Output = Result<Value>> + Send;
    fn mcp(
        &self,
        _lease: Arc<Lease>,
        _invocation: &str,
        _request: &Value,
        _key: &str,
        _cancel: &Cancellation,
    ) -> impl Future<Output = Result<Option<Value>>> + Send {
        std::future::ready(Err(Error::new(
            403,
            "permission_denied",
            "This workflow host has no authorized MCP connection.",
        )))
    }
}

fn invalid() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The child task is no longer active.",
    )
}

mod pipeline;
mod scope;
pub(crate) use pipeline::module_tool;
mod workflow;
pub(crate) use scope::{needs_scope, resolve_scope};
pub(crate) use workflow::{workflow, workflow_tool};
mod children;
#[cfg(test)]
mod tests;
pub(crate) use children::drive;

#[derive(Clone)]
struct Request {
    parent: String,
    name: String,
    arguments: Value,
    key: String,
}

impl Request {
    fn command(&self) -> delegations::Command<'_> {
        delegations::Command {
            parent: &self.parent,
            name: &self.name,
            arguments: &self.arguments,
            key: &self.key,
        }
    }

    async fn query(&self, store: &Store, lease: &Arc<Lease>, stop: &Cancellation) -> Result<Value> {
        let seconds = self.arguments["timeout_seconds"].as_f64().unwrap_or(30.);
        if !(0.0..=30.0).contains(&seconds) {
            return Err(invalid());
        }
        let wait = self.name == "wait_agent_tasks";
        let deadline = tokio::time::Instant::now() + std::time::Duration::from_secs_f64(seconds);
        let mut watch = store.subscribe();
        loop {
            let req = call(store, "readChildTasks");
            let owner = lease.clone();
            let command = self.clone();
            let page = store
                .read(move |db| delegations::events(db, &req, &owner, &command.command()))
                .await?;
            if !wait
                || page["active"] != true
                || page["items"]
                    .as_array()
                    .is_some_and(|rows| !rows.is_empty())
            {
                return Ok(page);
            }
            tokio::select! {
                _=stop.wait()=>return Err(invalid()),
                _=tokio::time::sleep_until(deadline)=>return Ok(page),
                ready=watch.changed()=>ready.map_err(|_|Error::unavailable())?,
            }
        }
    }
}

pub(crate) async fn coordinate(
    host: &impl TaskHost,
    store: &Store,
    lease: Arc<Lease>,
    command: delegations::Command<'_>,
    cancel: &Cancellation,
) -> Result<Value> {
    let delegations::Command {
        parent,
        name,
        arguments,
        key,
    } = command;
    if cancel.cancelled() {
        return Err(invalid());
    }
    let action = Request {
        parent: parent.into(),
        name: name.into(),
        arguments: arguments.clone(),
        key: key.into(),
    };
    if matches!(name, "get_agent_tasks" | "wait_agent_tasks") {
        return action.query(store, &lease, cancel).await;
    }
    let request = call(store, "dispatchChildTask");
    if name != "reply_agent_task"
        || !matches!(
            action.arguments["action"].as_str(),
            Some("accept" | "takeover")
        )
    {
        let result = store
            .write(move |db| delegations::command(db, &request, &lease, &action.command()))
            .await?;
        if matches!(name, "start_agent_task" | "reply_agent_task") {
            children::wake_parent();
        }
        return Ok(result);
    }
    let edge = action.clone();
    let owner = lease.clone();
    let req = call(store, "checkChildReceipt");
    if let Some(recorded) = store
        .read(move |db| delegations::prior(db, &req, &owner, &edge.command()))
        .await?
    {
        return Ok(recorded);
    }
    let task = action.arguments["task_id"].as_str().ok_or_else(invalid)?;
    let version = action.arguments["expected_revision"]
        .as_u64()
        .ok_or_else(invalid)?;
    let takeover = action.arguments["action"] == "takeover";
    if !action.arguments["contract_update"].is_null()
        || action.arguments["writable_paths"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
    {
        return Err(invalid());
    }
    let active = if lease.workspace_id.is_some() {
        Some(host.snapshot(lease.clone()).await?)
    } else {
        None
    };
    let plan = delegations::prepare_delivery(
        store,
        lease.clone(),
        parent,
        task,
        version,
        active.as_deref(),
        takeover,
    )
    .await?;
    for (name, tool) in plan.calls() {
        if cancel.cancelled() {
            return Err(invalid());
        }
        let value = host
            .inspect(lease.clone(), parent, tool, name, cancel)
            .await?;
        if value.get("error").is_some_and(|error| !error.is_null()) {
            return Ok(value);
        }
    }
    store
        .write(move |db| delegations::record_accept(db, &request, &lease, &action.command(), plan))
        .await
}
