use rusqlite::{Connection, params};
use serde_json::{Value, json};

use super::{conflict, field, transaction};
use crate::{Call, Error, Result, emit, new_id, visible_job, visible_run};

pub(super) fn event(db: &Connection, req: &Call, snapshot: &Value, payload: &Value) -> Result<()> {
    let id = field(snapshot, "id")?;
    super::copies::sync_job(db, req, snapshot, payload)?;
    let mut fact = json!({
        "job_id":id,"kind":snapshot["kind"],"attempts":snapshot["attempts"],"updated_at":snapshot["updated_at"],
        "version":snapshot["version"],"status":snapshot["status"],"result_url":null
    });
    if !snapshot["result"].is_null() {
        fact["result_url"] = json!(format!("/api/v1/jobs/{id}"));
    }
    if let Some(copy) = payload["working_copy_id"].as_str() {
        fact["working_copy_id"] = json!(copy);
    }
    let session = if let Some(run) = snapshot["run_id"].as_str() {
        let owner: String =
            db.query_row("SELECT session_id FROM zeek_runs WHERE id=?", [run], |r| {
                r.get(0)
            })?;
        if payload["session_id"].as_str().is_some_and(|v| v != owner) {
            return Err(conflict("The job session is not the run owner."));
        }
        Some(owner)
    } else {
        payload["session_id"].as_str().map(str::to_owned)
    };
    emit(
        db,
        req,
        "job.status",
        fact,
        json!({"session_id":session,"job_id":id,"run_id":snapshot["run_id"]}),
    )?;
    Ok(())
}

/// Enqueue a supported operation. Payloads are private worker input. Only
/// the resource and the public locator are returned to the client.
pub fn enqueue_job(
    db: &Connection,
    req: &Call,
    kind: &str,
    payload: Value,
    recovery_policy: &str,
    run_id: Option<&str>,
) -> Result<Value> {
    transaction(db, req)?;
    if !payload.is_object()
        || !matches!(recovery_policy, "restart" | "reconcile")
        || !matches!(
            kind,
            "provider_test" | "model_discovery" | "working_copy" | "session_title"
        )
    {
        return Err(Error::invalid("Invalid job type or recovery policy."));
    }
    if matches!(kind, "provider_test" | "model_discovery")
        && (!payload["provider_id"]
            .as_str()
            .is_some_and(|s| !s.is_empty())
            || !payload["provider_version"].as_u64().is_some_and(|n| n > 0)
            || run_id.is_some()
            || !payload["session_id"].is_null()
            || (kind == "provider_test"
                && (recovery_policy != "reconcile"
                    || !matches!(payload["test_kind"].as_str(), Some("chat" | "embedding")))))
    {
        return Err(Error::invalid(
            "A model job requires a current provider binding.",
        ));
    }
    if let Some(run) = run_id {
        visible_run(db, run)?;
    }
    let id = new_id("job");
    let snapshot = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,
        "kind":kind,"status":"queued","run_id":run_id,"attempts":0,
        "result":null,"artifact_ids":[],"approval_ids":[],"diagnostics":[]
    });
    db.execute(
        "INSERT INTO zeek_jobs(id,version,created_at,updated_at,ordinal,kind,status,run_id,attempts,
            recovery_policy,payload_json,snapshot_json)
         SELECT ?1,1,?2,?2,coalesce(max(ordinal),0)+1,?3,'queued',?4,0,?5,?6,?7 FROM zeek_jobs",
        params![id,req.now,kind,run_id,recovery_policy,payload.to_string(),snapshot.to_string()]
    )?;
    visible_job(db, &id)?;
    event(db, req, &snapshot, &payload)?;
    Ok(
        json!({"job_id":id,"status":"queued","operation_id":null,"links":{"job":format!("/api/v1/jobs/{id}")}}),
    )
}
