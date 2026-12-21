use rusqlite::{Connection, params};
use serde_json::{Value, json};

use super::{conflict, field, transaction};
use crate::{Call, Error, Result, emit, new_id, visible_job, visible_run};

pub(super) fn supported(kind: &str) -> bool {
    matches!(
        kind,
        "provider_test"
            | "model_discovery"
            | "working_copy"
            | "session_title"
            | "mcp_connection"
            | "hyper_coordination"
            | "hyper_conversation"
            | "hyper_review"
            | "hyper_experience"
    )
}

pub(super) fn hyper_matches(
    kind: &str,
    payload: &Value,
    run: Option<&str>,
    result: Option<&Value>,
) -> bool {
    let keys: &[&str] = match kind {
        "hyper_conversation" => &["turn_id"],
        "hyper_coordination" => &["objective_id"],
        "hyper_review" => &["objective_id", "review_id"],
        "hyper_experience" => &["objective_id", "report_id"],
        _ => return true,
    };
    if run.is_some()
        || ["session_id", "run_id", "workspace_id", "working_copy_id"]
            .iter()
            .any(|k| !payload[*k].is_null() || result.is_some_and(|r| !r[*k].is_null()))
    {
        return false;
    }
    keys.iter().all(|&key| {
        payload[key].as_str().is_some_and(|s| !s.trim().is_empty())
            && result.is_none_or(|r| {
                if kind == "hyper_experience" && key == "objective_id" && r.get(key).is_none() {
                    return true;
                }
                r[key] == payload[key]
            })
    })
}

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
        || !supported(kind)
        || !hyper_matches(kind, &payload, run_id, None)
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
    if kind == "mcp_connection" {
        if recovery_policy != "restart"
            || run_id.is_some()
            || !payload["execution_context"].is_object()
            || !payload["server"]["version"].as_u64().is_some_and(|v| v > 0)
            || !payload["server"]["id"]
                .as_str()
                .is_some_and(|v| !v.is_empty())
            || !payload["connection_id"]
                .as_str()
                .is_some_and(|v| !v.is_empty())
            || !(payload["workspace_id"].is_null() || payload["workspace_id"].is_string())
        {
            return Err(Error::invalid(
                "A connection job requires a pinned server and session.",
            ));
        }
        let session = field(&payload, "session_id")?;
        if !db
            .prepare_cached(
                "SELECT 1 FROM zeek_sessions WHERE id=? AND workspace_id IS ?
             AND archived_at IS NULL AND deleted_at IS NULL",
            )?
            .exists(params![session, payload["workspace_id"].as_str()])?
        {
            return Err(Error::missing());
        }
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
