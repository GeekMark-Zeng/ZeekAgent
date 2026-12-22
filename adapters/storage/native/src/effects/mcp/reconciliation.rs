//! Reconciliation can bind observed bytes to one interrupted request. It
//! cannot authorize a new send, replace the approved call, or assert a pass.
use super::*;
use rusqlite::OptionalExtension;

fn invalid() -> Error {
    Error::new(
        422,
        "invalid_request",
        "Supply the original MCP result artifact and a matching input_required flag.",
    )
}

pub(crate) fn selected(op: &Value, req: &Call) -> Result<Option<String>> {
    if op["normalized_action"]["kind"] != "mcp_round"
        || req.body["outcome"] != "confirmed_succeeded"
    {
        return Ok(None);
    }
    let input = &req.body["result"];
    if !input.as_object().is_some_and(|o| o.len() == 2) || !input["input_required"].is_boolean() {
        return Err(invalid());
    }
    Ok(Some(
        input["artifact_id"]
            .as_str()
            .filter(|id| !id.is_empty())
            .ok_or_else(invalid)?
            .to_owned(),
    ))
}

fn schema(db: &Connection, op: &Value) -> Result<Value> {
    let action = &op["normalized_action"];
    let target = &op["target"];
    let parent = get(
        db,
        action["parent_operation_id"].as_str().ok_or_else(denied)?,
    )?;
    check_lineage(&parent, op)?;
    require_permit(db, &parent, op)?;
    if parent["status"]!="not_started"||action["adapter"]!=target["tool_id"]
        || action["tool"]!=target["tool_id"]
        || !db.prepare_cached(
            "SELECT 1 FROM zeek_approvals a WHERE a.id=? AND a.operation_id=? AND a.run_id=?
            AND a.status='approved' AND a.request_version=? AND json_extract(a.snapshot_json,'$.action_digest')=?"
        )?.exists(params![action["approval_id"].as_str(),id(&parent)?,parent["run_id"].as_str(),
            parent["version"].as_i64(),parent["action_digest"].as_str()])?{
        return Err(denied());
    }
    let raw:String=db.prepare_cached(
        "SELECT snapshot_json FROM zeek_mcp_tools WHERE id=? AND version=? AND server_id=? AND server_version=? AND deleted=0"
    )?.query_row(params![target["tool_id"].as_str(),target["tool_version"].as_i64(),
        target["server_id"].as_str(),target["server_version"].as_i64()],|r|r.get(0)).optional()?.ok_or_else(denied)?;
    let tool: Value = serde_json::from_str(&raw)?;
    if tool["enabled"] != true
        || tool["catalog_approved"] != true
        || tool["catalog_digest"] != target["catalog_digest"]
        || tool["name"] != target["tool_name"]
        || tool["qualified_name"] != target["qualified_name"]
    {
        return Err(denied());
    }
    Ok(tool["output_schema"].clone())
}

pub(crate) fn normalize(raw: &Value, output: &Value, interactive: bool) -> Result<Value> {
    if interactive {
        zeekagent_mcp::elicitation::parse(raw)
            .map_err(|_| invalid())?
            .ok_or_else(invalid)?;
        Ok(raw.clone())
    } else {
        zeekagent_mcp::terminal(raw, output).map_err(|_| invalid())
    }
}

pub(crate) fn verify(
    db: &Connection,
    op: &Value,
    input: &Value,
    doc: &Value,
    bytes: &[u8],
) -> Result<Value> {
    if doc["id"] != input["artifact_id"]
        || doc["media_type"] != "application/json"
        || doc["origin"]["kind"] != "upload"
        || doc["origin"]["purpose"] != "evidence"
        || bytes.len() > zeekagent_mcp::LIMIT
    {
        return Err(invalid());
    }
    let raw = zeekagent_domain::strict_json(std::str::from_utf8(bytes).map_err(|_| invalid())?)
        .map_err(|_| invalid())?;
    let output = schema(db, op)?;
    normalize(
        &raw,
        &output,
        input["input_required"].as_bool().ok_or_else(invalid)?,
    )?;
    Ok(json!({"schema_digest":digest(&output)?,"input":input,"digest":doc["digest"]}))
}

pub(crate) fn result(db: &Connection, req: &Call, op: &Value) -> Result<Value> {
    let receipt = &req.prepared["mcp_receipt"];
    let input = &req.body["result"];
    let item = selected(op, req)?.ok_or_else(denied)?;
    let doc = &req.prepared["artifacts"][&item];
    if doc["id"] != item
        || doc["digest"] != receipt["digest"]
        || receipt["input"] != *input
        || receipt["schema_digest"] != digest(&schema(db, op)?)?
    {
        return Err(denied());
    }
    Ok(
        json!({"artifact_id":item,"digest":doc["digest"],"input_required":input["input_required"],"reconciled":true}),
    )
}

pub(crate) fn validated(db: &Connection, op: &Value, data: &Value) -> Result<Value> {
    let output = schema(db, op)?;
    normalize(
        data,
        &output,
        op["result"]["input_required"]
            .as_bool()
            .ok_or_else(invalid)?,
    )
}
