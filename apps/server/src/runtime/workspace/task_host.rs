//! Both parent approvals and child work pass through the same broker. A
//! subagent always receives a private view, never a direct user directory.
use super::*;
use crate::tasks::TaskHost;
use std::collections::BTreeSet;
use zeekagent_model_api::{ModelRequest, ModelResponse};
use zeekagent_storage::context::Activity;
use zeekagent_tools::{Mode, Surface};

impl TaskHost for Runs {
    async fn module_capture(&self, lease: Arc<Lease>) -> Result<delegations::pipeline::Capture> {
        let current = crate::review::ReviewHost::snapshot(self, lease).await?;
        Ok(delegations::pipeline::Capture {
            snapshot_id: current.snapshot_id,
            policy_digest: current.policy_digest,
            environment_digest: current.environment_digest,
            capture_digest: current.capture_digest,
        })
    }
    async fn mcp(
        &self,
        lease: Arc<Lease>,
        invocation: &str,
        request: &Value,
        key: &str,
        cancel: &Cancellation,
    ) -> Result<Option<Value>> {
        let name = request["name"]
            .as_str()
            .filter(|name| name.starts_with("mcp_tool_"))
            .ok_or_else(invalid)?;
        let tool = Request {
            name: name.into(),
            arguments: request["arguments"].clone(),
        };
        let job = Job {
            owner: lease.clone(),
            invocation: invocation.into(),
            key: key.into(),
            public_call: None,
            suite_source: None,
            read_only: false,
        };
        match self.dispatch(job, tool, cancel).await? {
            Progress::Pending => Ok(None),
            Progress::Background(_) => Err(invalid()),
            Progress::Skip(out) => Ok(Some(out.value)),
            Progress::Finished(receipt) => {
                let req = call(&self.store, "commitMcpNode");
                let result=self.store.write(move|db|{
                    let attempt=receipt.attempt.clone();
                    let Some(out)=receipt.settle(db,&req,&lease)? else{return Ok(None);};
                    let diagnostic=out.failed.then(||json!({"code":"tool_failed","message":"The MCP node did not succeed."}));
                    execution::finish_attempt(db,&req,&lease,&attempt,if out.failed{"failed"}else{"succeeded"},None,diagnostic)?;
                    Ok(Some(out.value))
                }).await?;
                result.map(Some).ok_or_else(Error::outstanding)
            }
        }
    }
    fn tools(&self, lease: &Lease) -> BTreeSet<String> {
        let mut names = BTreeSet::new();
        let allowed = &lease.configuration["agent_binding"]["effective_tools"];
        for tool in [
            "read_file",
            "list_directory",
            "search_content",
            "search_files",
            "read_artifact",
            "write_file",
            "edit_file",
            "delete_file",
            "run_validation",
            "get_process",
            "stop_process",
            "git_status",
            "git_log",
            "git_diff",
            "web_search",
            "run_browser",
        ] {
            if !self.local_tool(lease, tool)
                || tool == "web_search"
                    && lease.configuration["search_binding"]["configured"] != true
            {
                continue;
            }
            if allowed
                .as_array()
                .is_some_and(|options| options.contains(&json!(tool)))
            {
                names.insert(tool.to_string());
            }
        }
        names
    }
    async fn snapshot(&self, lease: Arc<Lease>) -> Result<String> {
        Ok(self
            .capture(
                lease,
                inputs::Stage::Current,
                None,
                false,
                &Cancellation::new(),
            )
            .await?
            .id)
    }
    async fn generate(
        &self,
        lease: Arc<Lease>,
        invocation: &str,
        request: &ModelRequest,
        key: &str,
        cancel: &Cancellation,
    ) -> Result<ModelResponse> {
        // Only the internal task-scope admission uses this operation namespace.
        let activity = if key.starts_with("scope/") {
            Activity::Intent
        } else {
            Activity::Agent
        };
        self.actor_model(lease, invocation, request, key, activity, cancel)
            .await
    }
    async fn inspect(
        &self,
        lease: Arc<Lease>,
        invocation: &str,
        tool: &ToolCall,
        key: &str,
        cancel: &Cancellation,
    ) -> Result<Value> {
        let permitted = self.tools(&lease);
        let surface = Surface::new(Mode::Standard, permitted.clone(), permitted);
        let Ok(request) = surface.resolve(tool) else {
            return Ok(
                json!({"error":"The requested operation is not available for this assignment."}),
            );
        };
        let current = lease.clone();
        let actor = invocation.to_owned();
        let req = call(&self.store, "verifyTaskOperation");
        let read_only = self
            .store
            .read(move |db| {
                execution::validate_lease(db, &req, &current)?;
                let inv = execution::get_invocation(db, &actor)?;
                if inv["status"] != "running"
                    || inv["generation"] != current.generation
                    || inv["run_id"] != current.run_id
                {
                    return Err(invalid());
                }
                match inv["kind"].as_str() {
                    Some("main_agent") if inv["parent_id"].is_null() => Ok(false),
                    Some("workflow") if inv["parent_id"].is_string() => {
                        zeekagent_storage::workflows::agent_read_only(db, &current, &actor)
                    }
                    Some("subagent") if inv["parent_id"].is_string() => {
                        let assignment: String = db.query_row(
                            "SELECT snapshot_json FROM zeek_delegations
                         WHERE id=? AND invocation_id=? AND run_id=? AND status='running'",
                            rusqlite::params![inv["task_id"].as_str(), actor, current.run_id],
                            |row| row.get(0),
                        )?;
                        let data: Value = serde_json::from_str(&assignment)?;
                        Ok(data["contract"]["purpose"] != "implementation")
                    }
                    _ => Err(invalid()),
                }
            })
            .await?;
        self.actor_action(lease, invocation, request, key, read_only, cancel)
            .await
    }
}
