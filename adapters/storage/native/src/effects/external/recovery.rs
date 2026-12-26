//! Operator confirmation can close one interrupted external file write.
//! No external path is opened while checking or delivering a receipt.
use super::*;
use crate::{
    Call, artifacts,
    effects::{self, Owner, ReviewedCall},
};
use rusqlite::OptionalExtension;
use zeekagent_security::PermissionLevel;
use zeekagent_tools::Request;

fn changed() -> Error {
    effects::conflict("The interrupted file operation or its authorization changed.")
}

fn field<'a>(doc: &'a Value, name: &str) -> Result<&'a str> {
    doc[name].as_str().ok_or_else(changed)
}

fn check_receipt(db: &Connection, op: &Value, result: &Value, proofs: &Value) -> Result<()> {
    let tool = field(&op["normalized_action"], "adapter")?;
    let before = &op["normalized_action"]["arguments"]["expected_digest"];
    if op["normalized_action"]["kind"] != WRITE
        || !writable(tool)?
        || effects::file_result(db, field(op, "id")?)? != *result
        || !before.is_null() && !before.is_string()
        || tool != "write_file" && !before.is_string()
        || (tool == "delete_file") != result["digest"].is_null()
    {
        return Err(changed());
    }
    let proofs = proofs.as_array().ok_or_else(changed)?;
    for (side, digest) in [("before", before), ("after", &result["digest"])] {
        let reference = &result[format!("{side}_file_artifact_id")];
        if reference.is_null() && digest.is_null() {
            continue;
        }
        let doc = artifacts::get(db, reference.as_str().ok_or_else(changed)?)?;
        let origin = &doc["origin"];
        if !proofs.contains(reference)
            || !digest.is_string()
            || doc["digest"] != *digest
            || doc["status"] != "ready"
            || origin["kind"] != "tool"
            || origin["operation_id"] != op["id"]
            || origin["run_id"] != op["run_id"]
            || origin["generation"] != op["generation"]
            || origin["file_state"] != side
            || origin["path"] != op["target"]["path"]
        {
            return Err(Error::invalid(
                "The file receipt requires the original images for both existing sides.",
            ));
        }
    }
    Ok(())
}

pub(in crate::effects) fn resolve(
    db: &Connection,
    req: &Call,
    op: &Value,
    status: &str,
) -> Result<Value> {
    if status == "failed" {
        return Ok(Value::Null);
    }
    // A lost write may have been published. Reopening its authorization or
    // synthesizing read content from an uploaded document is never safe.
    if status != "succeeded" || op["normalized_action"]["kind"] != WRITE {
        return Err(Error::invalid(
            "An interrupted external file action cannot be reset for another execution.",
        ));
    }
    let result = &req.body["result"];
    check_receipt(db, op, result, &req.body["evidence_artifact_ids"])?;
    Ok(result.clone())
}

/// Match the frozen operation to the exact actor, started attempt and
/// one-shot approval or grant. A terminal disposition consumes one version.
pub(crate) fn interrupted_attempt(
    db: &Connection,
    req: &Call,
    op: &Value,
    key: &str,
    status: &str,
    permission: PermissionLevel,
) -> Result<String> {
    let action = &op["normalized_action"];
    let target = &op["target"];
    let context = &op["execution_context"];
    let expected =
        effects::digest(&json!({"action":action,"target":target,"execution_context":context}))?;
    let path = local(&action["arguments"])?;
    if permission < PermissionLevel::WorkspaceFull
        || action["kind"] != WRITE
        || action["tool"] != action["adapter"]
        || !writable(field(action, "adapter")?)?
        || action["read_only_actor"] != false
        || action["reviewed_input_digest"].as_str().is_none()
        || op["action_digest"] != expected
        || target["access"] != "write"
        || target["path"] != json!(path)
        || target["path_key"] != json!(super::key(&path))
        || context["mode"] != "trusted_local"
        || !context["working_copy_id"].is_null()
    {
        return Err(changed());
    }
    permitted_path(db, &path)?;
    let versions = match op["status"].as_str() {
        Some("unknown") => 2,
        Some("succeeded") => 3,
        _ => return Err(changed()),
    };
    let (attempt, approval, grant): (String, Option<String>, Option<String>) = db.prepare_cached(
        "SELECT a.id,e.approval_id,e.grant_id
         FROM zeek_operations o JOIN zeek_effect_permits e ON e.operation_id=o.id
         JOIN zeek_invocations i ON i.id=e.invocation_id AND i.run_id=o.run_id AND i.generation=o.generation
         JOIN zeek_attempts a ON a.id=e.attempt_id AND a.run_id=o.run_id AND a.invocation_id=i.id
         WHERE o.id=? AND o.logical_key=? AND o.owner_key='run:'||o.run_id
           AND i.id=? AND i.status='running' AND i.parent_id IS NULL
           AND json_extract(i.snapshot_json,'$.kind')='main_agent'
           AND e.permission_revision=? AND e.read_only=0 AND e.native_digest=?
           AND a.kind='tool' AND a.execution_key=o.logical_key AND a.status=?
           AND json_extract(a.snapshot_json,'$.tool_execution.operation_id')=o.id
           AND (e.approval_id IS NULL OR EXISTS(
                SELECT 1 FROM zeek_approvals t WHERE t.id=e.approval_id AND t.operation_id=o.id
                  AND t.run_id=o.run_id AND t.status='approved' AND t.request_version=o.version-?
                  AND json_extract(t.snapshot_json,'$.action_digest')=?
                  AND json_extract(t.decision_json,'$.decision')='approve'
                  AND json_extract(t.decision_json,'$.action_digest')=?))
           AND (e.grant_id IS NULL OR EXISTS(
                SELECT 1 FROM zeek_grants g WHERE g.id=e.grant_id AND g.fingerprint=?))"
    )?.query_row(params![
        field(op,"id")?, key, field(op,"invocation_id")?, op["permission_epoch"].as_u64(),
        field(action,"request_digest")?, status, versions, expected, expected, expected,
    ], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?.ok_or_else(changed)?;
    if let Some(grant) = &grant
        && !effects::active_grant(db, req, grant)?
    {
        return Err(changed());
    }
    if approval.is_none()
        && (action["high_risk"] != false
            || !op["edited_from_approval_id"].is_null()
            || grant.is_none() && permission != PermissionLevel::Full)
    {
        return Err(changed());
    }
    Ok(attempt)
}

pub struct Confirmed {
    operation: Value,
    review: ReviewedCall,
}

/// Only an explicit, checked reconciliation can reach the receipt path.
/// Other requests still follow ordinary preparation and admission.
pub fn confirmed(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    key: &str,
    request: &Request,
) -> Result<Option<Confirmed>> {
    if !eligible(lease) || !writable(&request.name)? || !db.prepare_cached(
        "SELECT 1 FROM zeek_operations o JOIN zeek_operation_resolutions r ON r.operation_id=o.id
         WHERE o.run_id=? AND o.generation=? AND o.status='succeeded'
           AND json_extract(o.snapshot_json,'$.normalized_action.kind')='external_file' LIMIT 1"
    )?.exists(params![lease.run_id, lease.generation])? {
        return Ok(None);
    }
    let review = ReviewedCall::load(db, lease, actor, key, request)?;
    let Some(operation) = effects::registered(db, Owner::Run(lease), review.key())? else {
        return Ok(None);
    };
    if operation["status"] != "succeeded" {
        return Ok(None);
    }
    Ok(Some(Confirmed { operation, review }))
}

impl Confirmed {
    /// Call while publishing the tool message and cursor in the same writer
    /// transaction. This attempt cannot authorize any native I/O.
    pub fn deliver(
        self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        actor: &str,
        call_id: &str,
        alias: &str,
    ) -> Result<(String, Value)> {
        let op = &self.operation;
        let key = self.review.key();
        let request = self.review.request();
        let action = &op["normalized_action"];
        let permission = execution::effective_permission(db, req, lease)?;
        let scope = scope(
            db,
            lease,
            actor,
            &request.name,
            &action["arguments"],
            &op["target"],
            key,
        )?;
        let attempt = interrupted_attempt(db, req, op, key, "failed", permission)?;
        let prior = execution::get_attempt(db, &attempt)?;
        let public = &prior["tool_execution"];
        if db.is_autocommit()
            || effects::registered(db, Owner::Run(lease), key)?.as_ref() != Some(op)
            || op["status"] != "succeeded"
            || op["invocation_id"] != actor
            || op["generation"] != lease.generation
            || op["run_id"] != lease.run_id
            || op["permission_epoch"] != execution::permission_revision(db, &lease.session_id)?
            || action["adapter"] != request.name
            || action["reviewed_input_digest"] != effects::digest(&request.arguments)?
            || action["scope_digest"] != effects::digest(&json!(scope))?
            || public["tool_call_id"] != call_id
            || public["tool_name"] != alias
            || public["operation_id"] != op["id"]
        {
            return Err(changed());
        }
        require_owner(db, lease, op)?;
        let raw: String = db
            .prepare_cached(
                "SELECT request_json FROM zeek_operation_resolutions WHERE operation_id=?
               AND json_extract(request_json,'$.expected_version')=?-1",
            )?
            .query_row(params![op["id"].as_str(), op["version"].as_i64()], |r| {
                r.get(0)
            })
            .optional()?
            .ok_or_else(changed)?;
        let resolution: Value = serde_json::from_str(&raw)?;
        if resolution["outcome"] != "confirmed_succeeded"
            || resolution["action_digest"] != op["action_digest"]
            || resolution["result"] != op["result"]
        {
            return Err(changed());
        }
        let mut result = op["result"].clone();
        check_receipt(db, op, &result, &resolution["evidence_artifact_ids"])?;
        effects::explain_edit(db, op, &mut result)?;
        let spec = execution::AttemptSpec::tool(actor, &format!("{key}/receipt"));
        let registration = execution::begin_attempt(db, req, lease, &spec)?;
        if !registration.created {
            return Err(changed());
        }
        Ok((field(&registration.snapshot, "id")?.to_owned(), result))
    }
}
