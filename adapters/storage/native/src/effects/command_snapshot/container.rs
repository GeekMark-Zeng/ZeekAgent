//! Authorize a complete output archive only for its original isolated
//! command. The launch, exit receipt and captured input are independent
//! records, all of which must agree before this service publishes a leaf.
use super::*;
use crate::{
    effects,
    execution::{CaptureStage, CopyTarget},
};
use rusqlite::OptionalExtension;
use zeekagent_security::Binding;

fn text<'a>(doc: &'a Value, key: &str) -> Result<&'a str> {
    doc[key]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(changed)
}

fn digest<'a>(doc: &'a Value, key: &str) -> Result<&'a str> {
    text(doc, key)?
        .strip_prefix("sha256:")
        .filter(|d| {
            d.len() == 64
                && d.bytes()
                    .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        })
        .ok_or_else(changed)?;
    text(doc, key)
}

fn authorize(db: &Connection, req: &Call, lease: &Lease, op: &Value) -> Result<Binding> {
    let config = &lease.configuration;
    let actor = text(op, "invocation_id")?;
    let invocation = execution::get_invocation(db, actor)?;
    let action = &op["normalized_action"];
    let context = &op["execution_context"];
    let target = &op["target"];
    let id = text(op, "id")?;
    if op["status"] != "running"
        || op["run_id"] != lease.run_id
        || op["generation"] != lease.generation
        || lease.workspace_id.is_none()
        || lease.working_copy_id.is_none()
        || config["execution_mode"] != "isolated"
        || context["mode"] != "isolated"
        || context["working_copy_id"] != json!(lease.working_copy_id)
        || !context["candidate_task_id"].is_null()
        || target["workspace_id"] != json!(lease.workspace_id)
        || !target["command_publication_id"].is_null()
        || action["kind"] != "container_command"
        || action["execution_scope"] != "container"
        || action["tool"] != "run_command"
        || action["adapter"] != "run_shell"
        || action["read_only_actor"] != false
        || !action["arguments"]["write_paths"].is_null()
        || action["arguments"]["sandbox_permissions"] == "require_escalated"
        || op["action_digest"]
            != effects::digest(
                &json!({"action":action,"target":target,"execution_context":context}),
            )?
        || !lease.run["execution_limit"].is_null()
        || !config["execution_limit"].is_null()
        || !config["workflow"].is_null()
        || !lease.run["workflow_version_id"].is_null()
        || !config["historical_boundary"].is_null()
        || !config["replay_preview_id"].is_null()
        || config["agent_binding"]["definition"]["type"] != "main"
        || !matches!(
            config["agent_binding"]["definition"]["permission"].as_str(),
            Some("workspace_full" | "full")
        )
        || invocation["kind"] != "main_agent"
        || !invocation["parent_id"].is_null()
        || !invocation["task_id"].is_null()
        || !configuration::allowed_tools(db, config)?.contains("run_shell")
        || db
            .prepare_cached("SELECT 1 FROM zeek_run_inputs WHERE run_id=? AND status='pending'")?
            .exists([&lease.run_id])?
    {
        return Err(denied());
    }
    digest(context, "manifest_digest")?;
    digest(context, "sandbox_digest")?;
    let auth = effects::authority(db, req, lease, id)?;
    if auth.automatic<PermissionLevel::WorkspaceFull
        || auth.limits.iter().any(|l|l.permission<PermissionLevel::WorkspaceFull)
        || action["scope_digest"]!=effects::digest(&json!(FileScope::default()))?
        || !db.prepare_cached(
            "SELECT 1 FROM zeek_write_owners WHERE workspace_id=? AND development_id=? AND path_key='*'"
        )?.exists(params![lease.workspace_id,config["development_id"].as_str()])?
    {
        return Err(denied());
    }
    Ok(auth.binding)
}

fn original(db: &Connection, lease: &Lease, op: &Value, root: &CopyTarget) -> Result<String> {
    let row:Option<(String,String)>=db.prepare_cached(
        "SELECT c.snapshot_id,s.snapshot_json FROM zeek_capture_links c JOIN zeek_snapshots s ON s.id=c.snapshot_id
         JOIN zeek_retention_pins p ON p.target_id=c.snapshot_id AND p.target_kind='snapshot'
          AND p.owner_kind='operation' AND p.owner_id=c.operation_id
         WHERE c.operation_id=? AND c.stage='before' AND c.run_id=? AND c.generation=?
           AND c.working_copy_id=? AND s.workspace_id=?"
    )?.query_row(params![op["id"].as_str(),lease.run_id,lease.generation,lease.working_copy_id,lease.workspace_id],
        |r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    let (id, raw) = row.ok_or_else(changed)?;
    let snapshot: Value = serde_json::from_str(&raw)?;
    if snapshot["root_identity"] != root.root_identity
        || snapshot["manifest"]["digest"] != op["execution_context"]["manifest_digest"]
    {
        return Err(changed());
    }
    Ok(id)
}

pub struct Permit {
    operation: Value,
    process: String,
    root: CopyTarget,
    before: String,
    binding: Binding,
    limit: u64,
}

/// Obtain a non-serializable binding while the command is admitted but has
/// not yet launched. Never take a process ID or a manifest from a tool call.
pub fn seal(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    operation: &str,
    process: &str,
    before: &str,
    input: &str,
) -> Result<Permit> {
    let op = effects::get(db, operation)?;
    let binding = authorize(db, req, lease, &op)?;
    let root =
        execution::capture_target(db, req, Owner::Run(lease), CaptureStage::Before(operation))?;
    let context = &op["execution_context"];
    if process.is_empty()
        || context["manifest_digest"] != input
        || original(db, lease, &op, &root)? != before
    {
        return Err(changed());
    }
    let limit = context["container_copy_limit"]
        .as_u64()
        .filter(|limit| *limit > 0)
        .ok_or_else(changed)?
        .min(256 * 1024 * 1024);
    Ok(Permit {
        operation: op,
        process: process.to_owned(),
        root,
        before: before.to_owned(),
        binding,
        limit,
    })
}

struct Exit {
    process: String,
    digest: String,
    before: String,
    binding: Binding,
}

fn acknowledged(db: &Connection, req: &Call, lease: &Lease, op: &Value) -> Result<Exit> {
    let binding = authorize(db, req, lease, op)?;
    let id = text(op, "id")?;
    // The after-stage selection also verifies the before capture's owner
    // digest (epoch, worker, root, settings and permission revision).
    let root = execution::capture_target(db, req, Owner::Run(lease), CaptureStage::After(id))?;
    let before = original(db, lease, op, &root)?;
    let raw:Option<(String,String,String,String)>=db.prepare_cached(
        "SELECT p.id,p.snapshot_json,l.identity_json,l.receipt_json FROM zeek_processes p
         JOIN zeek_launches l ON l.process_id=p.id
         WHERE p.operation_id=? AND p.run_id=? AND p.working_copy_id=? AND p.status='exited'
           AND l.receipt_json IS NOT NULL AND p.id=json_extract(p.snapshot_json,'$.id')
           AND p.status=json_extract(p.snapshot_json,'$.status') AND p.version=json_extract(p.snapshot_json,'$.version')"
    )?.query_row(params![id,lease.run_id,lease.working_copy_id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))
        .optional()?;
    let (process, summary, identity, receipt) = raw.ok_or_else(changed)?;
    let summary: Value = serde_json::from_str(&summary)?;
    let launch: Value = serde_json::from_str(&identity)?;
    let receipt: Value = serde_json::from_str(&receipt)?;
    let fingerprint: [u8; 32] = serde_json::from_value(launch["action_fingerprint"].clone())?;
    if summary["termination_reason"] != "completed"
        || summary["operation_id"] != id
        || summary["invocation_id"] != op["invocation_id"]
        || summary["generation"] != lease.generation
        || summary["run_id"] != lease.run_id
        || summary["execution_context"] != op["execution_context"]
        || summary["command_digest"] != op["action_digest"]
        || receipt["launch"] != launch
        || receipt["termination"] != "completed"
        || !receipt["exit_code"].is_i64()
        || receipt["exit_code"] != summary["exit_code"]
        || launch["input_digest"] != op["execution_context"]["manifest_digest"]
        || launch["operation_id"] != id
        || launch["session_id"] != binding.session_id
        || launch["run_id"] != binding.run_id
        || launch["database_generation"] != binding.database_generation
        || launch["permission_revision"] != binding.permission_revision
        || launch["run_generation"] != binding.run_generation
        || launch["workspace_id"] != binding.workspace_id
        || op["normalized_action"]["request_digest"]
            != format!("sha256:{}", hex::encode(fingerprint))
    {
        return Err(changed());
    }
    Ok(Exit {
        process,
        digest: digest(&receipt, "output_manifest_digest")?.to_owned(),
        before,
        binding,
    })
}

impl Permit {
    pub fn root(&self) -> &CopyTarget {
        &self.root
    }
    pub fn limit(&self) -> u64 {
        self.limit
    }
    pub fn binding(&self) -> &Binding {
        &self.binding
    }
    pub fn process(&self) -> &str {
        &self.process
    }

    pub fn validate(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        output: &str,
    ) -> Result<CopyTarget> {
        let current = effects::get(db, &self.binding.operation_id)?;
        if current != self.operation {
            return Err(changed());
        }
        let exit = acknowledged(db, req, lease, &current)?;
        let target = execution::capture_target(db, req, Owner::Run(lease), CaptureStage::Current)?;
        if exit.before != self.before
            || exit.process != self.process
            || exit.binding != self.binding
            || exit.digest != output
            || target.settings != self.root.settings
            || target.root_path != self.root.root_path
            || target.root_identity != self.root.root_identity
            || target.workspace_id != self.root.workspace_id
            || target.working_copy_id != self.root.working_copy_id
        {
            return Err(changed());
        }
        Ok(target)
    }
}

pub(super) fn source(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &Value,
) -> Result<(String, String)> {
    let receipt = acknowledged(db, req, lease, op)?;
    Ok((receipt.before, receipt.digest))
}
