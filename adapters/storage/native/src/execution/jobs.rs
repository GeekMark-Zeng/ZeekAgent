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
            | "workflow_conversion"
            | "workspace_export"
            | "workspace_import"
            | "workspace_registration"
            | "git"
            | "session_delete"
            | "fork"
            | "changeset"
            | "share"
            | "export"
            | "mcp_connection"
            | "memory_extraction"
            | "index_rebuild"
            | "installation"
            | "hyper_coordination"
            | "hyper_conversation"
            | "hyper_review"
            | "hyper_experience"
    )
}

pub(super) fn resource_matches(
    kind: &str,
    payload: &Value,
    run: Option<&str>,
    policy: &str,
) -> bool {
    let id = |key: &str| payload[key].as_str().is_some_and(|s| !s.trim().is_empty());
    let standalone =
        run.is_none() && payload["run_id"].is_null() && payload["session_id"].is_null();
    match kind {
        "workspace_registration" => {
            standalone
                && policy == "restart"
                && payload["binding"]["parent"].is_object()
                && payload["binding"]["path"].is_string()
                && payload["scope"]["source_input_id"].is_string()
                && payload["scope"]["epoch"].is_string()
                && payload["request"]["root_path"].is_string()
                && payload["request"]["create_directory"].is_boolean()
        }
        "git" => {
            run.is_none()
                && policy == "reconcile"
                && id("workspace_id")
                && id("root")
                && payload["root_identity"].is_object()
                && payload["location_epoch"].is_u64()
                && payload["request"].is_object()
                && payload["args"].is_object()
                && payload["target"]["workspace_id"] == payload["workspace_id"]
                && payload["target"]["root_identity"] == payload["root_identity"]
                && payload["target"]["root"] == payload["root"]
                && payload["target"]["index_digest"].is_string()
                && id("index_artifact_id")
                && (payload["session_id"].is_null()
                    && payload["working_copy_id"].is_null()
                    && payload["request"]["target"] == payload["workspace_id"]
                    || id("session_id")
                        && id("working_copy_id")
                        && id("base_snapshot_id")
                        && payload["permission_revision"].is_u64()
                        && payload["request"]["target"] == payload["working_copy_id"])
                && matches!(
                    payload["tool"].as_str(),
                    Some("git_commit" | "git_push" | "git_pull")
                )
        }
        "workspace_import" | "workspace_export" => {
            standalone
                && policy == "restart"
                && id("workspace_id")
                && id("root")
                && payload["root_identity"].is_object()
                && payload["location_epoch"].is_u64()
                && id("archive_id")
                && id("archive_digest")
                && payload["archive_bytes"].as_u64().is_some_and(|n| n > 0)
                && payload["selection"]
                    .as_array()
                    .is_some_and(|arr| !arr.is_empty())
                && (kind == "workspace_export"
                    || id("transfer_id")
                        && payload["names"].is_object()
                        && matches!(
                            payload["conflict_policy"].as_str(),
                            Some("reject" | "rename")
                        ))
        }
        "changeset" => {
            policy == "restart"
                && run.is_none()
                && id("session_id")
                && id("workspace_id")
                && id("working_copy_id")
                && id("changeset_id")
                && id("base_snapshot_id")
                && id("proposal_snapshot_id")
                && (payload["refresh_target_base"] == true) == id("refreshed_snapshot_id")
        }
        "workflow_conversion" => {
            policy == "restart"
                && run.is_none()
                && payload["run_id"].is_null()
                && id("session_id")
                && id("source_digest")
                && payload["permission_revision"].is_u64()
                && payload["configuration"]["model_ref"].is_string()
                && payload["configuration"]["workspace_id"] == payload["workspace_id"]
                && payload["sources"]
                    .as_array()
                    .is_some_and(|rows| !rows.is_empty())
                && matches!(payload["target"].as_str(), Some("graph" | "yaml"))
        }
        "export" => {
            policy == "restart"
                && run.is_none()
                && id("artifact_id")
                && id("session_id")
                && payload["document"]["session"]["id"] == payload["session_id"]
                && payload["document"]["session"]["workspace_id"] == payload["workspace_id"]
                && matches!(
                    payload["options"]["format"].as_str(),
                    Some("json" | "html" | "markdown")
                )
        }
        "share" => {
            policy == "reconcile"
                && run.is_none()
                && id("session_id")
                && id("credential_ref")
                && payload["preview"]["files"].is_array()
                && payload["credential_revision"].is_u64()
        }
        "fork" => {
            policy == "restart"
                && run.is_none()
                && id("session_id")
                && id("preview_id")
                && payload["run_id"].is_null()
                && ((payload["workspace_id"].is_null() && payload["working_copy_id"].is_null())
                    || (id("workspace_id") && id("working_copy_id")))
        }
        "session_delete" => {
            policy == "restart"
                && run.is_none()
                && id("session_id")
                && payload["run_id"].is_null()
                && payload["workspace_id"].is_null()
        }
        "memory_extraction" => {
            policy == "restart"
                && id("session_id")
                && id("source_digest")
                && run.is_some()
                && run == payload["run_id"].as_str()
                && payload["configuration"].is_object()
                && payload["messages"].is_array()
                && payload["sources"].is_array()
        }
        "index_rebuild" => {
            policy == "restart"
                && standalone
                && matches!(
                    payload["index_name"].as_str(),
                    Some("memory_keyword" | "memory_semantic")
                )
                && ((payload["scope"] == "workspace" && id("workspace_id"))
                    || (payload["scope"] == "user" && payload["workspace_id"].is_null()))
                && (payload["sources"].is_null()
                    || payload["sources"].as_array().is_some_and(|items| {
                        items.iter().all(|v| {
                            v.as_array().is_some_and(|p| p.len() == 2)
                                && v[0].is_string()
                                && v[1].as_u64().is_some_and(|version| version > 0)
                        })
                    }))
        }
        "installation" => {
            policy == "restart" && standalone && id("plan_id") && id("approved_digest")
        }
        _ => true,
    }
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
    if snapshot["kind"] == crate::memory::experience::KIND {
        crate::memory::experience::event(db, snapshot)?;
    } else if snapshot["kind"] == "workspace_registration" {
        crate::hyper::registration::sync(db, req, snapshot, payload)?;
    } else if snapshot["kind"] == "workspace_import"
        || snapshot["kind"] == "git" && payload["session_id"].is_null()
    {
        let workspace = field(payload, "workspace_id")?;
        match field(snapshot, "status")? {
            "running" => {
                db.execute(
                    "INSERT INTO zeek_workspace_job_owners(workspace_id,job_id) VALUES(?,?)",
                    [workspace, id],
                )?;
            }
            "recovery_required" | "cancelling" => (),
            _ => {
                db.execute(
                    "DELETE FROM zeek_workspace_job_owners WHERE workspace_id=? AND job_id=?",
                    [workspace, id],
                )?;
            }
        }
    } else if snapshot["kind"] == "changeset" || snapshot["kind"] == "git" {
        super::changesets::sync(db, req, snapshot, payload)?;
    } else {
        super::copies::sync_job(db, req, snapshot, payload)?;
    }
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
        || !resource_matches(kind, &payload, run_id, recovery_policy)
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
    if kind == "session_delete" {
        if !db
            .prepare_cached(
                "SELECT 1 FROM zeek_sessions WHERE id=? AND deletion_job_id IS NULL
            AND purged_at IS NULL",
            )?
            .exists([field(&payload, "session_id")?])?
        {
            return Err(conflict("The session already has a cleanup owner."));
        }
    } else {
        visible_job(db, &id)?;
    }
    event(db, req, &snapshot, &payload)?;
    Ok(
        json!({"job_id":id,"status":"queued","operation_id":null,"links":{"job":format!("/api/v1/jobs/{id}")}}),
    )
}
