//! The single approved business operation remains unstarted until all protocol
//! rounds have receipts. Each POST owns a distinct, non-reusable permit.
use super::{Owner, Plan, approvals, digest, get, register, registered};
use crate::{Call, Error, Result};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_kernel::Lease;
pub(crate) mod reconciliation;

fn denied() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The approved MCP action or its input changed.",
    )
}
fn id(v: &Value) -> Result<&str> {
    v["id"].as_str().ok_or_else(denied)
}

/// Only the interactive adapter can request a session-only MCP binding.
/// General dispatch still rejects every unbound effect except vetted web tools.
pub(crate) fn subject(db: &Connection, lease: &Lease, tool: &str) -> Result<String> {
    if let Some(workspace) = &lease.workspace_id {
        return Ok(workspace.clone());
    }
    if !tool
        .strip_prefix("mcp_tool_")
        .is_some_and(|id| id.len() == 32 && id.bytes().all(|b| b.is_ascii_hexdigit()))
    {
        return Err(denied());
    }
    super::admission::session_subject(db, lease)
}

#[derive(Clone, PartialEq)]
pub(crate) struct History {
    pub parent: Option<Value>,
    pub previous: Option<Value>,
    pub index: u64,
}

impl History {
    pub fn load(db: &Connection, lease: &Lease, key: &str, actor: &str) -> Result<Self> {
        let owner = Owner::Run(lease);
        let mut state = Self {
            parent: registered(db, owner, key)?,
            previous: None,
            index: 0,
        };
        let Some(parent) = &state.parent else {
            return Ok(state);
        };
        if parent["status"] != "not_started"
            || parent["invocation_id"] != actor
            || parent["generation"] != lease.generation
            || parent["normalized_action"]["kind"] != "mcp_tool"
        {
            return Err(denied());
        }
        let mut query=db.prepare_cached("SELECT id FROM zeek_operations
            WHERE run_id=? AND json_extract(snapshot_json,'$.normalized_action.parent_operation_id')=?
            ORDER BY json_extract(snapshot_json,'$.normalized_action.round')")?;
        let mut rows = query.query(params![lease.run_id, id(parent)?])?;
        while let Some(row) = rows.next()? {
            let child = get(db, &row.get::<_, String>(0)?)?;
            check_lineage(parent, &child)?;
            let action = &child["normalized_action"];
            if action["round"] != state.index
                || state.index >= zeekagent_mcp::elicitation::MAX_ROUNDS
                || action["previous"] != link(state.previous.as_ref())?
                || state
                    .previous
                    .as_ref()
                    .is_some_and(|op| op["result"]["input_required"] != true)
            {
                return Err(denied());
            }
            if child["status"] == "not_started"
                && parent["target"] != child["target"]
                && rows.next()?.is_none()
            {
                // An approved reconnect still needs a separate decision on
                // this exact physical request. It has no receipt to replay.
                break;
            }
            if child["status"] != "succeeded"
                || child["result"]["artifact_id"].as_str().is_none()
                || !child["result"]["input_required"].is_boolean()
            {
                return Err(denied());
            }
            require_permit(db, parent, &child)?;
            state.previous = Some(child);
            state.index += 1;
        }
        Ok(state)
    }
}

fn link(op: Option<&Value>) -> Result<Value> {
    op.map_or(Ok(Value::Null), |item| {
        Ok(json!({
            "operation":id(item)?,"receipt":digest(&item["result"])?,"action":item["action_digest"]
        }))
    })
}

/// A new approved transport can only replace a closed transport in the
/// same session. Catalog, tool, credentials and enabled versions stay pinned.
pub(crate) fn compatible(previous: &Value, next: &Value) -> bool {
    if previous == next {
        return true;
    }
    let (Some(old), Some(new)) = (
        previous["connection_version"].as_u64(),
        next["connection_version"].as_u64(),
    ) else {
        return false;
    };
    if new <= old
        || next["connection_job_id"] == previous["connection_job_id"]
        || !next["connection_job_id"].is_string()
    {
        return false;
    }
    let mut original = next.clone();
    original["connection_version"] = previous["connection_version"].clone();
    original["connection_job_id"] = previous["connection_job_id"].clone();
    original == *previous
}

pub(crate) fn request_digest(
    target: &Value,
    arguments: &Value,
    context: &Value,
    revision: u64,
) -> Result<String> {
    digest(
        &json!({"target":target,"arguments":arguments,"context":context,"permission_revision":revision}),
    )
}

pub(crate) fn check_lineage(parent: &Value, child: &Value) -> Result<()> {
    let action = &child["normalized_action"];
    let original = &parent["normalized_action"];
    if action["kind"] != "mcp_round"
        || original["kind"] != "mcp_tool"
        || !original["tool"]
            .as_str()
            .is_some_and(|s| s.starts_with("mcp_tool_"))
        || original["high_risk"] != true
        || original["read_only_actor"] != false
        || action["parent_operation_id"] != parent["id"]
        || action["parent_digest"] != parent["action_digest"]
        || [
            "tool",
            "adapter",
            "arguments",
            "scope_digest",
            "high_risk",
            "read_only_actor",
        ]
        .iter()
        .any(|key| action[*key] != original[*key])
        || [
            "run_id",
            "generation",
            "invocation_id",
            "permission_epoch",
            "execution_context",
        ]
        .iter()
        .any(|key| child[*key] != parent[*key])
        || !compatible(&parent["target"], &child["target"])
        || parent["target"] != child["target"]
            && (!action["input_digest"].is_string() || !action["previous"].is_object())
        || action["request_digest"]
            != request_digest(
                &child["target"],
                &action["arguments"],
                &child["execution_context"],
                child["permission_epoch"].as_u64().ok_or_else(denied)?,
            )?
    {
        return Err(denied());
    }
    Ok(())
}

pub(crate) fn require_permit(db: &Connection, parent: &Value, child: &Value) -> Result<()> {
    if parent["target"]!=child["target"]&&!db.prepare_cached(
        "SELECT 1 FROM zeek_effect_permits p JOIN zeek_approvals a ON a.id=p.approval_id
         WHERE p.operation_id=? AND a.operation_id=p.operation_id AND a.status='approved' AND a.run_id=?
           AND json_extract(a.snapshot_json,'$.action_digest')=?"
    )?.exists(params![child["id"].as_str(),child["run_id"].as_str(),child["action_digest"].as_str()])?{
        return Err(denied());
    }
    Ok(())
}

pub(crate) fn approved(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    parent: &Value,
    approval: &str,
) -> Result<()> {
    if parent["status"] != "not_started"
        || parent["generation"] != lease.generation
        || parent["run_id"] != lease.run_id
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_approvals WHERE id=? AND operation_id=?
             AND status='approved' AND request_version=? AND run_id=? AND job_id IS NULL",
            )?
            .exists(params![
                approval,
                id(parent)?,
                parent["version"].as_i64(),
                lease.run_id
            ])?
        || !matches!(approvals::authorization(db,req,lease,parent,true,false)?,
            approvals::Authorization::Once(ticket) if ticket==approval)
    {
        return Err(denied());
    }
    Ok(())
}

pub(super) fn require_parent(db: &Connection, req: &Call, lease: &Lease, op: &Value) -> Result<()> {
    let action = &op["normalized_action"];
    if action["kind"] != "mcp_round" {
        return Ok(());
    }
    let parent = get(
        db,
        action["parent_operation_id"].as_str().ok_or_else(denied)?,
    )?;
    check_lineage(&parent, op)?;
    require_permit(db, &parent, op)?;
    approved(
        db,
        req,
        lease,
        &parent,
        action["approval_id"].as_str().ok_or_else(denied)?,
    )
}

pub(crate) struct Round {
    pub revision: Option<super::edits::Revision>,
    pub history: History,
    pub response: Option<Value>,
    pub transport: Value,
}

impl Round {
    pub fn logical_target(&self, plan: &mut Plan<'_>) -> Result<()> {
        if plan.target != self.transport {
            return Err(denied());
        }
        let Some(original) = &self.history.parent else {
            return Ok(());
        };
        if original["target"] == self.transport {
            return Ok(());
        }
        let previous = self.history.previous.as_ref().ok_or_else(denied)?;
        if self.response.is_none() || !compatible(&previous["target"], &self.transport) {
            return Err(denied());
        }
        // Compare the original logical operation with the same digest as it
        // had before the reconnect. The real target is bound below.
        plan.target = original["target"].clone();
        plan.action["request_digest"] = json!(request_digest(
            &plan.target,
            &plan.action["arguments"],
            &plan.context,
            plan.permission_epoch
        )?);
        Ok(())
    }
    pub fn register(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        key: &str,
        parent: &Value,
        approval: &str,
    ) -> Result<(String, Value)> {
        let actor = parent["invocation_id"].as_str().ok_or_else(denied)?;
        approved(db, req, lease, parent, approval)?;
        let latest = History::load(db, lease, key, actor)?;
        let initial = self.history.parent.is_none() && latest.index == 0;
        if (!initial && latest != self.history)
            || latest.parent.as_ref() != Some(parent)
            || latest.index >= zeekagent_mcp::elicitation::MAX_ROUNDS
            || self.response.is_some() != latest.previous.is_some()
        {
            return Err(denied());
        }
        let mut action = parent["normalized_action"].clone();
        action["kind"] = json!("mcp_round");
        action["parent_operation_id"] = parent["id"].clone();
        action["parent_digest"] = parent["action_digest"].clone();
        action["approval_id"] = json!(approval);
        action["round"] = json!(latest.index);
        action["previous"] = link(latest.previous.as_ref())?;
        action["input_digest"] = json!(self.response.as_ref().map(digest).transpose()?);
        let revision = parent["permission_epoch"].as_u64().ok_or_else(denied)?;
        action["request_digest"] = json!(request_digest(
            &self.transport,
            &action["arguments"],
            &parent["execution_context"],
            revision
        )?);
        let key = format!("{key}/mcp/{}", latest.index);
        let child = register(
            db,
            req,
            Owner::Run(lease),
            Plan {
                key: &key,
                invocation: Some(actor),
                action,
                target: self.transport.clone(),
                context: parent["execution_context"].clone(),
                permission_epoch: revision,
            },
        )?;
        check_lineage(parent, &child)?;
        Ok((key, child))
    }
}
