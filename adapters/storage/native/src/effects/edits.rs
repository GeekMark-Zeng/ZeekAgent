//! Replacing arguments supersedes an unstarted proposal. A revision identifies
//! the next proposal only. It never acts as a grant or a dispatch permit.
use super::{approvals, conflict, get};
use crate::{Error, Result};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

fn changed() -> Error {
    conflict("The reviewed command, owner or authorization changed.")
}

fn invalid() -> Error {
    Error::new(
        422,
        "invalid_request",
        "The edit must change the arguments and satisfy the reviewed input schema.",
    )
}

fn string<'a>(item: &'a Value, key: &str) -> Result<&'a str> {
    item[key]
        .as_str()
        .filter(|v| !v.is_empty())
        .ok_or_else(changed)
}

/// The schema is the approved tool revision, never an object supplied in a
/// decision. Connection setup and protocol continuations cannot be edited.
pub(super) fn offer(db: &Connection, op: &Value, review: &mut Value) -> Result<()> {
    let action = &op["normalized_action"];
    if action["kind"] != "mcp_tool" || !op["run_id"].is_string() {
        return Ok(());
    }
    let name = string(action, "tool_id")?;
    let target = &op["target"];
    if target["tool_id"] != name || action["adapter"] != name {
        return Err(changed());
    }
    let document: String = db
        .prepare_cached(
            "SELECT snapshot_json FROM zeek_mcp_tools WHERE id=? AND server_id=? AND version=?
         AND server_version=? AND deleted=0 AND json_extract(snapshot_json,'$.enabled')=1
         AND json_extract(snapshot_json,'$.catalog_approved')=1",
        )?
        .query_row(
            params![
                name,
                target["server_id"].as_str(),
                target["tool_version"].as_i64(),
                target["server_version"].as_i64()
            ],
            |row| row.get(0),
        )
        .optional()?
        .ok_or_else(changed)?;
    let tool: Value = serde_json::from_str(&document)?;
    let schema = zeekagent_mcp::model_schema(&tool["input_schema"]).map_err(|_| changed())?;
    review["editable_tool_name"] = json!(name);
    review["editable_args"] = action["arguments"].clone();
    review["argument_schema"] = schema;
    review["allowed_decisions"] = json!(["approve", "reject", "edit"]);
    if let Some(predecessor) = op.get("edited_from_approval_id") {
        review["edited_from_approval_id"] = predecessor.clone();
    }
    Ok(())
}

pub(crate) fn validate(review: &Value, decision: &Value) -> Result<()> {
    let arguments = &decision["edited_args"];
    if decision["decision"] != "edit"
        || decision["action_digest"] != review["action_digest"]
        || !review["allowed_decisions"]
            .as_array()
            .is_some_and(|a| a.iter().any(|s| s == "edit"))
        || decision["grant_scope"].as_str().unwrap_or("none") != "none"
        || !review["editable_args"].is_object()
        || arguments == &review["editable_args"]
        || !arguments.is_object()
        || !zeekagent_mcp::accepts_arguments(&review["argument_schema"], arguments).unwrap_or(false)
    {
        return Err(invalid());
    }
    Ok(())
}

pub(crate) struct Revision {
    pub key: String,
    pub approval: String,
    pub request_version: i64,
    pub arguments: Value,
    pub tool: String,
    target: Value,
    epoch: u64,
}

impl Revision {
    pub(super) fn verify(&self, plan: &super::Plan<'_>) -> Result<()> {
        if self.key != plan.key
            || self.arguments != plan.action["arguments"]
            || self.tool != plan.action["adapter"]
            || self.epoch != plan.permission_epoch
            || !super::mcp::compatible(&self.target, &plan.target)
        {
            return Err(changed());
        }
        Ok(())
    }
}

/// Follow decisions starting at the cursor's original key. A submitted
/// argument, a stale grant, a sibling run or a reused tool ID is insufficient.
/// Each key points back to one immutable, rejected-for-execution operation.
pub(crate) fn replacement(
    db: &Connection,
    run: &str,
    generation: i64,
    actor: &str,
    root: &str,
    original: Option<(&str, &Value)>,
) -> Result<Option<Revision>> {
    let mut revision: Option<Revision> = None;
    let mut next=db.prepare_cached(
        "SELECT a.snapshot_json,a.decision_json,o.id FROM zeek_operations o
         JOIN zeek_approvals a ON a.operation_id=o.id AND a.run_id=o.run_id
            AND a.request_version=o.version AND a.status='superseded'
            AND json_extract(a.decision_json,'$.decision')='edit'
            AND a.id=json_extract(a.snapshot_json,'$.id') AND a.version=json_extract(a.snapshot_json,'$.version')
         WHERE o.owner_key=?1 AND o.logical_key=?2 AND o.status='not_started' AND o.run_id=?3
           AND o.generation=?4 AND json_extract(o.snapshot_json,'$.invocation_id')=?5",
    )?;
    let owner = format!("run:{run}");
    loop {
        let key = revision.as_ref().map_or(root, |r| r.key.as_str());
        let row: Option<(String, String, String)> = next
            .query_row(params![owner, key, run, generation, actor], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?))
            })
            .optional()?;
        let Some((raw, decision, operation)) = row else {
            return Ok(revision);
        };
        let op = get(db, &operation)?;
        let ticket: Value = serde_json::from_str(&raw)?;
        let decision: Value = serde_json::from_str(&decision)?;
        let name = string(&ticket, "editable_tool_name")?;
        let id = string(&ticket, "id")?;
        let number = ticket["request_version"].as_i64().ok_or_else(changed)?;
        if ticket["status"] != "superseded"
            || !approvals::matches_request(&op, &ticket)
            || op["normalized_action"]["adapter"] != name
            || revision.as_ref().map(|r| r.approval.as_str())
                != ticket["edited_from_approval_id"].as_str()
            || revision.as_ref().map_or(1, |r| r.request_version) != number
        {
            return Err(changed());
        }
        let expected = revision
            .as_ref()
            .map(|r| (r.tool.as_str(), &r.arguments))
            .or(original);
        if expected.is_some_and(|(tool, args)| tool != name || args != &ticket["editable_args"]) {
            return Err(changed());
        }
        validate(&ticket, &decision)?;
        revision = Some(Revision {
            key: format!("{root}/edit/{id}"),
            approval: id.into(),
            tool: name.into(),
            request_version: number.checked_add(1).ok_or_else(changed)?,
            arguments: decision["edited_args"].clone(),
            target: op["target"].clone(),
            epoch: op["permission_epoch"].as_u64().ok_or_else(changed)?,
        });
    }
}

pub(crate) fn annotate(op: &Value, result: &mut Value) {
    if let Some(id) = op["edited_from_approval_id"].as_str() {
        result["reviewed_arguments"] = op["normalized_action"]["arguments"].clone();
        result["edited_from_approval_id"] = json!(id);
    }
}
