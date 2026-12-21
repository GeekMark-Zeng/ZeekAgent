//! Process tools never address an operating-system PID. A stop request updates
//! only the current broker's row; actual termination stays with that broker.
use super::{catalog, get, processes};
use crate::{
    Call, Error, Result, Store, artifacts, configuration, delegations,
    execution::{self, Lease},
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::{path::PathBuf, sync::Arc, time::Duration};
use tokio::time::Instant;
use zeekagent_models::client::Cancellation;

const OUTPUT: usize = 8192;
const BLOB_LIMIT: u64 = 16 * 1024 * 1024;

fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The process is unavailable to this invocation.",
    )
}

struct Query {
    lease: Arc<Lease>,
    actor: String,
    process: String,
    stopping: bool,
    profile: PathBuf,
}

impl Query {
    fn call(&self) -> Call {
        let mut req = Call::new(if self.stopping {
            "stopProcess"
        } else {
            "getProcess"
        });
        req.epoch = self.lease.epoch.clone();
        req.path.insert("process_id".into(), self.process.clone());
        req
    }

    /// A completed process from an earlier run is evidence only for the
    /// same development under the same workspace, processor and context.
    /// Nested actors never inherit another invocation's process grants.
    fn prior(&self, db: &Connection, doc: &Value) -> Result<bool> {
        let lease = &self.lease;
        let context = &doc["execution_context"];
        let config = &lease.configuration;
        if self.stopping
            || !matches!(doc["status"].as_str(), Some("exited" | "failed"))
            || context["mode"] != config["execution_mode"]
            || context["working_copy_id"] != json!(lease.working_copy_id)
            || !context["environment_id"].is_null()
            || context["trusted_host_mcp"] == true
            || execution::get_invocation(db, &self.actor)?["kind"] != "main_agent"
        {
            return Ok(false);
        }
        let Some(development) = config["development_id"].as_str() else {
            return Ok(false);
        };
        let Some(id) = doc["invocation_id"].as_str() else {
            return Ok(false);
        };
        if execution::get_invocation(db, id)?["kind"] != "main_agent" {
            return Ok(false);
        }
        Ok(db
            .prepare_cached(
                "SELECT 1 FROM zeek_runs r
            JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
            WHERE r.id=? AND r.session_id=? AND r.generation=?
            AND r.status IN ('succeeded','failed','cancelled')
            AND json_extract(c.snapshot_json,'$.development_id')=?
            AND json_extract(c.snapshot_json,'$.workspace_id')=?
            AND json_extract(c.snapshot_json,'$.execution_mode')=?
            AND json_extract(c.snapshot_json,'$.context_epoch')=?
            AND json_extract(c.snapshot_json,'$.workspace_identity')=?",
            )?
            .exists(params![
                doc["run_id"].as_str(),
                lease.session_id,
                doc["generation"].as_i64(),
                development,
                lease.workspace_id,
                config["execution_mode"].as_str(),
                config["context_epoch"].as_i64(),
                config["workspace_identity"].to_string()
            ])?)
    }

    fn scope(&self, db: &Connection) -> Result<Value> {
        let lease = &self.lease;
        let req = self.call();
        execution::validate_lease(db, &req, lease)?;
        let tool = if self.stopping {
            "stop_process"
        } else {
            "get_process"
        };
        if !configuration::allowed_tools(db, &lease.configuration)?.contains(tool) {
            return Err(denied());
        }
        delegations::guard(db, lease, &self.actor, tool)?;
        let doc = catalog::current(db, "process", &self.process)?;
        if doc["run_id"] == lease.run_id {
            if doc["generation"] != lease.generation || doc["invocation_id"] != self.actor {
                return Err(denied());
            }
        } else if !self.prior(db, &doc)? {
            return Err(denied());
        }
        let op = get(db, doc["operation_id"].as_str().ok_or_else(denied)?)?;
        if ["run_id", "generation", "invocation_id", "execution_context"]
            .iter()
            .any(|&k| op[k] != doc[k])
            || op["action_digest"] != doc["command_digest"]
            || op["permission_epoch"].as_u64()
                != Some(execution::permission_revision(db, &lease.session_id)?)
            || !matches!(
                op["normalized_action"]["tool"].as_str(),
                Some("run_command" | "run_browser")
            )
        {
            return Err(denied());
        }
        Ok(doc)
    }
    fn stop(&self, db: &Connection) -> Result<()> {
        let doc = self.scope(db)?;
        if matches!(doc["status"].as_str(), Some("running" | "starting")) {
            let mut req = self.call();
            req.version = doc["version"].as_i64();
            req.body = json!({"expected_generation":doc["generation"],"expected_version":doc["version"],
                "reason":"The owning agent requested termination."});
            processes::stop(db, &req)?;
        }
        Ok(())
    }
    fn read(&self, db: &Connection) -> Result<Value> {
        let mut doc = self.scope(db)?;
        for channel in ["stdout", "stderr"] {
            let key = format!("{channel}_artifact_id");
            let Some(id) = doc[&key].as_str() else {
                continue;
            };
            let artifact = artifacts::get(db, id)?;
            let origin = &artifact["origin"];
            if artifact["status"] != "ready"
                || origin["process_id"] != self.process
                || origin["stream"] != channel
                || origin["session_id"] != self.lease.session_id
                || ["operation_id", "run_id", "generation"]
                    .iter()
                    .any(|&k| origin[k] != doc[k])
            {
                return Err(denied());
            }
            let bytes = artifacts::load_blob(
                &self.profile,
                artifact["digest"].as_str().ok_or_else(denied)?,
                artifact["byte_length"].as_u64().ok_or_else(denied)?,
                BLOB_LIMIT,
            )?;
            let (text, truncated) = preview(&bytes);
            doc[channel] = json!(text);
            doc[format!("{channel}_truncated")] = json!(truncated || origin["complete"] != true);
        }
        Ok(doc)
    }
}

fn preview(bytes: &[u8]) -> (String, bool) {
    let source = String::from_utf8_lossy(bytes);
    if source.len() <= OUTPUT {
        return (source.into_owned(), false);
    }
    let gap = "\n[... middle omitted ...]\n";
    let budget = OUTPUT - gap.len();
    let head = source.floor_char_boundary(budget * 3 / 4);
    let tail = source.ceil_char_boundary(source.len() - (budget - head));
    (format!("{}{gap}{}", &source[..head], &source[tail..]), true)
}

/// All polling and blob verification runs on readers. A single write is
/// submitted only when the model asks to signal one of its own processes.
pub async fn process_tool(
    store: &Store,
    lease: Arc<Lease>,
    actor: &str,
    tool: &str,
    args: &Value,
    cancel: &Cancellation,
) -> Result<Value> {
    let stopping = match tool {
        "get_process" => false,
        "stop_process" => true,
        _ => return Err(denied()),
    };
    let wait = match args.get("wait_seconds") {
        None => 0,
        Some(v) if !stopping => v.as_u64().filter(|n| *n <= 30).ok_or_else(denied)?,
        _ => return Err(denied()),
    };
    let query = Arc::new(Query {
        lease,
        actor: actor.into(),
        process: args["process_id"]
            .as_str()
            .filter(|v| !v.is_empty())
            .ok_or_else(denied)?
            .into(),
        stopping,
        profile: store.directory().to_owned(),
    });
    if cancel.cancelled() {
        return Err(denied());
    }
    if stopping {
        let action = query.clone();
        store.write(move |db| action.stop(db)).await?;
    }
    let deadline = Instant::now() + Duration::from_secs(wait);
    let mut delay = Duration::from_millis(50);
    loop {
        let action = query.clone();
        let value = store.read(move |db| action.read(db)).await?;
        if cancel.cancelled() {
            return Err(denied());
        }
        if Instant::now() >= deadline
            || !matches!(
                value["status"].as_str(),
                Some("running" | "starting" | "stopping")
            )
        {
            return Ok(value);
        }
        tokio::select! {
            _=cancel.wait()=>return Err(denied()),
            _=tokio::time::sleep_until((Instant::now()+delay).min(deadline))=>()
        }
        delay = (delay * 2).min(Duration::from_millis(500));
    }
}
