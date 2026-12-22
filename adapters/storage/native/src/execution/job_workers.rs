//! A worker receives a private job lease after a conditional update. Route
//! checks and completion use this exact epoch, attempt and token. A delayed
//! completion can only replay its own already-committed public receipt.
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{JobLease, conflict, field, jobs::event, transaction};
use crate::{Call, Error, Result, new_id, visible_job};

fn lost() -> Error {
    conflict("This worker no longer owns the job attempt.")
}

fn token_prefix(worker: &str) -> String {
    format!("{}:{worker}:", worker.len())
}

pub(super) fn worker_token(worker: &str) -> Result<String> {
    if worker.trim().is_empty() || worker.chars().count() > 200 {
        return Err(Error::invalid("The worker name is invalid."));
    }
    Ok(format!("{}{}", token_prefix(worker), new_id("worker")))
}

pub(super) struct Record {
    pub snapshot: Value,
    pub payload: Value,
    pub policy: String,
    pub token: Option<String>,
    pub version: i64,
    pub attempt: i64,
}

pub(super) fn record(db: &Connection, id: &str) -> Result<Record> {
    visible_job(db, id)?;
    let raw = db
        .prepare_cached(
            "SELECT snapshot_json,payload_json,recovery_policy,worker_token,version,attempts
         FROM zeek_jobs WHERE id=? AND json_extract(snapshot_json,'$.id')=id
            AND json_extract(snapshot_json,'$.kind')=kind
            AND json_extract(snapshot_json,'$.version')=version
            AND json_extract(snapshot_json,'$.attempts')=attempts
            AND json_extract(snapshot_json,'$.run_id') IS run_id
            AND json_extract(snapshot_json,'$.status')=status",
        )?
        .query_row([id], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
                r.get(3)?,
                r.get(4)?,
                r.get(5)?,
            ))
        })
        .optional()?
        .ok_or_else(Error::unavailable)?;
    let payload: Value = serde_json::from_str(&raw.1)?;
    let snapshot: Value = serde_json::from_str(&raw.0)?;
    if !super::jobs::hyper_matches(
        field(&snapshot, "kind")?,
        &payload,
        snapshot["run_id"].as_str(),
        None,
    ) || !super::jobs::resource_matches(
        field(&snapshot, "kind")?,
        &payload,
        snapshot["run_id"].as_str(),
        &raw.2,
    ) {
        return Err(lost());
    }
    Ok(Record {
        snapshot,
        payload,
        policy: raw.2,
        token: raw.3,
        version: raw.4,
        attempt: raw.5,
    })
}

pub(super) fn live(db: &Connection, req: &Call, lease: &JobLease) -> Result<Record> {
    transaction(db, req)?;
    if lease.epoch != req.epoch || !lease.token.starts_with(&token_prefix(&lease.worker)) {
        return Err(lost());
    }
    let row = record(db, &lease.job_id)?;
    if row.token.as_ref() != Some(&lease.token)
        || row.attempt != lease.attempt
        || row.snapshot["kind"] != lease.kind
        || row.snapshot["run_id"].as_str() != lease.run_id.as_deref()
        || row.payload["session_id"].as_str() != lease.session_id.as_deref()
        || row.payload["workspace_id"].as_str() != lease.workspace_id.as_deref()
        || row.policy != lease.recovery_policy
    {
        return Err(lost());
    }
    if row.payload != lease.payload {
        // A concurrent manual title edit sets precisely this one bit.
        let mut renamed = lease.payload.clone();
        if lease.kind != "session_title" || !renamed.is_object() {
            return Err(lost());
        }
        renamed["user_renamed"] = json!(true);
        if renamed != row.payload {
            return Err(lost());
        }
    }
    Ok(row)
}

pub fn validate_job_lease(db: &Connection, req: &Call, lease: &JobLease) -> Result<Value> {
    let row = live(db, req, lease)?;
    if row.snapshot["status"] != "running" {
        return Err(lost());
    }
    Ok(row.snapshot)
}

const CANDIDATE: &str = r#"
SELECT j.id FROM zeek_jobs j
LEFT JOIN zeek_runs r ON r.id=j.run_id
LEFT JOIN zeek_sessions s ON s.id=coalesce(r.session_id,json_extract(j.payload_json,'$.session_id'))
LEFT JOIN zeek_workspaces w ON w.id=coalesce(s.workspace_id,json_extract(j.payload_json,'$.workspace_id'))
WHERE j.status='queued' AND j.kind IN (SELECT value FROM json_each(?1))
  AND (j.kind NOT IN ('hyper_coordination','hyper_conversation','hyper_review')
      OR EXISTS(SELECT 1 FROM zeek_hyper_config WHERE id=1 AND enabled=1))
  AND NOT EXISTS (SELECT 1 FROM zeek_history_jobs h WHERE h.job_id=j.id AND h.held=1)
  AND (j.run_id IS NULL OR r.id IS NOT NULL)
  AND (j.kind<>'session_delete' OR (j.run_id IS NULL AND s.id IS NOT NULL
        AND s.deletion_job_id=j.id AND s.deleted_at IS NOT NULL AND s.purged_at IS NULL))
  AND (j.kind='session_delete' OR coalesce(r.session_id,json_extract(j.payload_json,'$.session_id')) IS NULL
      OR (s.id IS NOT NULL AND s.deleted_at IS NULL AND s.archived_at IS NULL))
  AND (j.kind='session_delete' OR coalesce(s.workspace_id,json_extract(j.payload_json,'$.workspace_id')) IS NULL
      OR (w.id IS NOT NULL AND w.deleted_at IS NULL AND w.archived_at IS NULL))
  AND NOT EXISTS (SELECT 1 FROM zeek_operations o WHERE o.job_id=j.id AND o.status IN ('running','unknown'))
  AND NOT EXISTS (SELECT 1 FROM zeek_processes p WHERE p.job_id=j.id AND p.status NOT IN ('exited','failed'))
  AND NOT EXISTS (SELECT 1 FROM zeek_approvals a WHERE a.job_id=j.id AND a.status='pending')
  AND (j.kind<>'memory_extraction' OR (r.id=json_extract(j.payload_json,'$.run_id')
      AND r.session_id=json_extract(j.payload_json,'$.session_id')))
  AND (j.kind<>'mcp_connection' OR (j.run_id IS NULL AND s.id IS NOT NULL
      AND s.workspace_id IS json_extract(j.payload_json,'$.workspace_id')))
  AND (j.kind<>'fork' OR s.workspace_id IS json_extract(j.payload_json,'$.workspace_id'))
  AND (j.kind NOT IN ('fork','working_copy','changeset','workspace_import','git') OR (j.kind='fork' AND s.workspace_id IS NULL) OR (
      w.id=json_extract(j.payload_json,'$.workspace_id')
      AND (j.kind='workspace_import' OR (j.kind='git' AND s.id IS NULL)
      OR (s.working_copy_id=json_extract(j.payload_json,'$.working_copy_id')
      AND EXISTS (SELECT 1 FROM zeek_working_copies b WHERE b.id=s.working_copy_id
          AND b.session_id=s.id AND b.workspace_id=w.id AND b.capture_job_id IS NULL
          AND ((j.kind IN ('changeset','git') AND b.status='ready') OR
               (j.kind NOT IN ('changeset','git') AND b.status='preparing' AND b.job_id=j.id)))))
      AND NOT EXISTS (SELECT 1 FROM zeek_sessions peer WHERE peer.workspace_id=w.id AND peer.active_run_id IS NOT NULL)
      AND NOT EXISTS (SELECT 1 FROM zeek_working_copies busy
          WHERE busy.workspace_id=w.id AND busy.capture_job_id IS NOT NULL)
      AND NOT EXISTS (SELECT 1 FROM zeek_workspace_job_owners x WHERE x.workspace_id=w.id)
      AND NOT EXISTS (SELECT 1 FROM zeek_operations o JOIN zeek_working_copies source
          ON source.id=json_extract(o.snapshot_json,'$.execution_context.working_copy_id')
          WHERE source.workspace_id=w.id AND o.status IN ('running','unknown'))
      AND NOT EXISTS (SELECT 1 FROM zeek_processes p JOIN zeek_working_copies source
          ON source.id=p.working_copy_id WHERE source.workspace_id=w.id AND p.status NOT IN ('exited','failed'))
  ))
  AND (j.kind<>'session_title' OR (r.id IS NOT NULL AND (
      r.status NOT IN ('queued','running','cancelling') OR
      (r.status<>'queued' AND coalesce(json_extract(j.payload_json,'$.configuration.limits.concurrent_model_requests'),10)>1)
      OR EXISTS (SELECT 1 FROM zeek_attempts a JOIN zeek_message_streams m ON m.attempt_id=a.id
        JOIN zeek_invocations i ON i.id=a.invocation_id WHERE a.run_id=r.id AND a.kind='model'
         AND a.status='succeeded' AND i.parent_id IS NULL))))
ORDER BY j.ordinal LIMIT 1
"#;

fn candidate(db: &Connection, kinds: &[&str]) -> Result<Option<String>> {
    if kinds.is_empty() {
        return Ok(None);
    }
    if kinds.iter().any(|kind| !super::jobs::supported(kind)) {
        return Err(Error::invalid(
            "This worker requested an unsupported queue.",
        ));
    }
    Ok(db
        .prepare_cached(CANDIDATE)?
        .query_row([serde_json::to_string(kinds)?], |r| r.get(0))
        .optional()?)
}

pub fn job_ready(db: &Connection, kinds: &[&str]) -> Result<bool> {
    Ok(candidate(db, kinds)?.is_some())
}

pub fn claim_job(
    db: &Connection,
    req: &Call,
    worker: &str,
    kinds: &[&str],
) -> Result<Option<JobLease>> {
    transaction(db, req)?;
    let Some(id) = candidate(db, kinds)? else {
        return Ok(None);
    };
    let token = worker_token(worker)?;
    let row = record(db, &id)?;
    let attempt = row.attempt.checked_add(1).ok_or_else(Error::unavailable)?;
    let mut snapshot = row.snapshot;
    let kind = field(&snapshot, "kind")?.to_owned();
    snapshot["version"] = json!(row.version.checked_add(1).ok_or_else(Error::unavailable)?);
    snapshot["updated_at"] = json!(req.now);
    snapshot["status"] = json!("running");
    snapshot["attempts"] = json!(attempt);
    if db.execute(
        "UPDATE zeek_jobs SET status='running',worker_token=?,attempts=?,updated_at=?,version=version+1,snapshot_json=?
         WHERE id=? AND version=? AND status='queued' AND attempts=?",
        params![token,attempt,req.now,snapshot.to_string(),id,row.version,row.attempt]
    )?!=1{return Err(lost());}
    event(db, req, &snapshot, &row.payload)?;
    Ok(Some(JobLease {
        epoch: req.epoch.clone(),
        job_id: id,
        kind,
        worker: worker.to_owned(),
        token,
        attempt,
        recovery_policy: row.policy,
        run_id: snapshot["run_id"].as_str().map(str::to_owned),
        session_id: row.payload["session_id"].as_str().map(str::to_owned),
        workspace_id: row.payload["workspace_id"].as_str().map(str::to_owned),
        payload: row.payload,
        snapshot,
    }))
}

fn diagnostic(item: &Value) -> bool {
    item["code"].is_string()
        && item["message"].is_string()
        && matches!(
            item["severity"].as_str(),
            Some("info" | "warning" | "error")
        )
}

fn result_matches(kind: &str, result: &Value, payload: &Value) -> bool {
    if result["kind"] != kind {
        return false;
    }
    let valid_diagnostics = result["diagnostics"]
        .as_array()
        .is_some_and(|ds| ds.iter().all(diagnostic));
    match kind {
        "git" => {
            valid_diagnostics
                && result["operation_id"].is_string()
                && result["head"].is_string()
                && result["branch"] == payload["request"]["branch"]
        }
        "workspace_registration" => {
            result["source_input_id"] == payload["scope"]["source_input_id"]
                && result["root_path"] == payload["binding"]["path"]
                && result["workspace_id"].is_string()
                && matches!(
                    result["outcome"].as_str(),
                    Some("created" | "registered" | "reused")
                )
        }
        "workspace_export" => result["artifact_id"] == payload["archive_id"],
        "workspace_import" => {
            valid_diagnostics
                && result["workspace_id"] == payload["workspace_id"]
                && result["imported_counts"].as_object().is_some_and(|counts| {
                    counts.len() == payload["selection"].as_array().map_or(0, Vec::len)
                        && counts.iter().all(|(key, n)| {
                            n.is_u64()
                                && payload["selection"]
                                    .as_array()
                                    .is_some_and(|selected| selected.iter().any(|k| k == key))
                        })
                })
        }
        "changeset" => result["changeset_id"] == payload["changeset_id"],
        "workflow_conversion" => {
            result["usage"].is_object()
                && result["draft"]["requires_confirmation"] == true
                && ((payload["target"] == "graph" && result["draft"]["document"].is_object())
                    || (payload["target"] == "yaml" && result["draft"]["yaml"].is_string()))
                && result["draft"]["diagnostics"]
                    .as_array()
                    .is_some_and(|items| {
                        items.iter().all(diagnostic)
                            && items.iter().any(|item| {
                                item["code"] == "workflow_conversation_sources"
                                    && item["details"]["source_digest"] == payload["source_digest"]
                                    && item["details"]["sources"] == payload["sources"]
                            })
                    })
        }
        "export" => {
            result["artifact_id"] == payload["artifact_id"]
                && result["format"] == payload["options"]["format"]
        }
        "share" => {
            result["gist_id"].is_string()
                && result["gist_url"].is_string()
                && result["visibility"] == payload["preview"]["visibility"]
        }
        "fork" => {
            result["session_id"] == payload["session_id"]
                && result["working_copy_id"] == payload["working_copy_id"]
                && result["projection_boundary"] == payload["projection_boundary"]
                && (result["root_path"].is_null() == payload["working_copy_id"].is_null())
        }
        "session_delete" => {
            result["session_id"] == payload["session_id"]
                && [
                    "deleted_messages",
                    "retained_shared_messages",
                    "deleted_artifacts",
                    "deleted_snapshots",
                    "deleted_blobs",
                    "deleted_working_copies",
                ]
                .iter()
                .all(|&k| result[k].is_u64())
        }
        "memory_extraction" => {
            result["source_digest"] == payload["source_digest"]
                && result["memory_ids"]
                    .as_array()
                    .is_some_and(|ids| ids.iter().all(Value::is_string))
                && result["usage"].is_object()
                && valid_diagnostics
        }
        "index_rebuild" => {
            result["index_name"] == payload["index_name"]
                && result["scope"] == payload["scope"]
                && result["workspace_id"] == payload["workspace_id"]
                && result["items_indexed"].is_u64()
                && result["items_skipped"].is_u64()
                && result["usage"].is_object()
                && valid_diagnostics
        }
        "installation" => {
            matches!(result["resource_kind"].as_str(), Some("skill" | "plugin"))
                && result["installed_resource_id"]
                    .as_str()
                    .is_some_and(|id| !id.is_empty())
                && (result["environment_id"].is_null()
                    || result["environment_id"]
                        .as_str()
                        .is_some_and(|id| !id.is_empty()))
        }
        "hyper_coordination" | "hyper_conversation" | "hyper_review" | "hyper_experience" => {
            super::jobs::hyper_matches(kind, payload, None, Some(result))
        }
        "mcp_connection" => {
            result["connection_id"] == payload["connection_id"]
                && matches!(result["status"].as_str(), Some("ready" | "disconnected"))
        }
        "working_copy" => {
            result["working_copy_id"] == payload["working_copy_id"]
                && result["snapshot_id"].is_string()
                && result["root_path"].is_string()
        }
        "provider_test" => {
            result["provider_id"] == payload["provider_id"]
                && result["test_kind"] == payload["test_kind"]
                && result["valid"].is_boolean()
                && result["usage"].is_object()
                && valid_diagnostics
        }
        "model_discovery" => {
            result["provider_id"] == payload["provider_id"]
                && result["models"].as_array().is_some_and(|models| {
                    models.iter().all(|m| {
                        m["kind"] == "discovered"
                            && m["name"].as_str().is_some_and(|s| !s.is_empty())
                    })
                })
                && valid_diagnostics
        }
        "session_title" => {
            result["session_id"] == payload["session_id"]
                && result["title"]
                    .as_str()
                    .is_some_and(|s| !s.trim().is_empty())
                && result["applied"].is_boolean()
        }
        _ => false,
    }
}

fn valid_title(title: &str) -> bool {
    !title.trim().is_empty()
        && title.chars().count() <= 80
        && !title
            .chars()
            .any(|c| c.is_ascii_control() || matches!(c, '\u{85}' | '\u{2028}' | '\u{2029}'))
}

/// Resolve the rename flag under the same lock that publishes the result.
pub fn complete_title(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    title: &str,
    usage: Option<Value>,
) -> Result<Value> {
    if lease.kind != "session_title" || !valid_title(title) {
        return Err(Error::invalid(
            "Expected a valid single-line session title.",
        ));
    }
    let row = live(db, req, lease)?;
    let applied = row.snapshot["result"]["applied"]
        .as_bool()
        .unwrap_or(row.payload["user_renamed"] != true);
    let result = json!({"kind":"session_title","session_id":lease.session_id,"title":title.trim(),
        "applied":applied,"usage":super::usage::measured(usage.as_ref())?});
    complete_job(db, req, lease, "succeeded", result, vec![])
}

fn publish_title(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    payload: &Value,
    result: &Value,
) -> Result<()> {
    let title = field(result, "title")?;
    if !valid_title(title)
        || title.trim() != title
        || result["applied"] != (payload["user_renamed"] != true)
        || super::usage::measured(result.get("usage"))? != result["usage"]
    {
        return Err(Error::invalid("The title receipt is inconsistent."));
    }
    if result["applied"] != true {
        return Ok(());
    }
    let id = field(payload, "session_id")?;
    if db.execute(
        "UPDATE zeek_sessions SET version=version+1,title=?1,updated_at=?2 WHERE id=?3 AND deleted_at IS NULL
            AND EXISTS(SELECT 1 FROM zeek_runs WHERE id=?4 AND session_id=?3)",
        params![title,req.now,id,lease.run_id]
    )? != 1 {
        return Err(lost());
    }
    let session = crate::conversations::current(db, "session", id)?;
    crate::conversations::configuration(db, req, "session", &session)
}

pub fn complete_job(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    status: &str,
    result: Value,
    diagnostics: Vec<Value>,
) -> Result<Value> {
    let row = live(db, req, lease)?;
    if row.snapshot["status"] == status
        && row.snapshot["result"] == result
        && matches!(
            status,
            "succeeded" | "failed" | "cancelled" | "recovery_required"
        )
    {
        return Ok(row.snapshot);
    }
    if !matches!(
        row.snapshot["status"].as_str(),
        Some("running" | "cancelling")
    ) {
        return Err(lost());
    }
    let (status, result) =
        if row.snapshot["status"] == "cancelling" && status != "recovery_required" {
            ("cancelled", Value::Null)
        } else {
            (status, result)
        };
    if !matches!(
        status,
        "succeeded" | "failed" | "cancelled" | "recovery_required"
    ) || !diagnostics.iter().all(diagnostic)
        || (result.is_null() && status == "succeeded")
        || (!result.is_null() && !result_matches(&lease.kind, &result, &row.payload))
    {
        return Err(Error::invalid("The worker result does not match its job."));
    }
    if status != "recovery_required" {
        crate::effects::ensure_settled(db, None, Some(&lease.job_id))?;
        if status == "succeeded"
            && db
                .prepare_cached("SELECT 1 FROM zeek_approvals WHERE job_id=? AND status='pending'")?
                .exists([&lease.job_id])?
        {
            return Err(conflict("The job still has a pending approval."));
        }
        super::approvals::withdraw(
            db,
            req,
            None,
            Some(&lease.job_id),
            json!({
                "session_id":lease.session_id,"job_id":lease.job_id
            }),
        )?;
    }
    if status == "succeeded"
        && lease.kind == "workspace_registration"
        && !crate::hyper::registration::published(db, lease, &result)?
    {
        return Err(conflict(
            "A registration requires a matching workspace and directory receipt.",
        ));
    }
    if status=="succeeded" && lease.kind=="git" && !db.prepare_cached(
        "SELECT 1 FROM zeek_operations WHERE id=? AND job_id=? AND status='succeeded' AND logical_key='git-write'
         AND json_extract(snapshot_json,'$.result')=?"
    )?.exists(params![result["operation_id"].as_str(),lease.job_id,result.to_string()])?{
        return Err(conflict("The Git operation has no matching durable receipt."));
    }
    if status == "succeeded"
        && matches!(lease.kind.as_str(), "workspace_import" | "workspace_export")
        && !db
            .prepare_cached(
                "SELECT 1 FROM zeek_transfer_receipts
          WHERE job_id=? AND workspace_id=? AND digest=? AND receipt_json=?",
            )?
            .exists(params![
                lease.job_id,
                lease.workspace_id,
                lease.payload["archive_digest"].as_str(),
                result.to_string()
            ])?
    {
        return Err(conflict("The portable workspace has not been published."));
    }
    if status=="succeeded" && lease.kind=="changeset" && !db.prepare_cached(
        "SELECT 1 FROM zeek_changesets s JOIN zeek_working_copies c ON s.working_copy_id=c.id
         WHERE s.id=? AND c.capture_job_id=? AND s.session_id=c.session_id AND s.workspace_id=c.workspace_id"
    )?.exists([field(&result,"changeset_id")?,&lease.job_id])?{
        return Err(conflict("The change set has not been published."));
    }
    if status=="succeeded" && lease.kind=="share" && !db.prepare_cached(
        "SELECT 1 FROM zeek_operations WHERE job_id=? AND status='succeeded' AND logical_key='create-gist'
             AND json_extract(snapshot_json,'$.result')=?"
    )?.exists([&lease.job_id,&result.to_string()])?{
        return Err(conflict("The remote publication is not confirmed."));
    }
    if status=="succeeded" && lease.kind=="export" && !db.prepare_cached(
        "SELECT 1 FROM zeek_artifacts WHERE id=? AND json_extract(snapshot_json,'$.origin.job_id')=?"
    )?.exists([field(&result,"artifact_id")?,&lease.job_id])?{
        return Err(conflict("The export artifact has not been published."));
    }
    if status=="succeeded" && lease.kind=="session_delete" && !db.prepare_cached(
        "SELECT 1 FROM zeek_sessions WHERE deletion_job_id=? AND purged_at IS NOT NULL AND deleted_at IS NOT NULL"
    )?.exists([&lease.job_id])?{
        return Err(conflict("The cleanup of this session has not finished."));
    }
    if status == "succeeded" && lease.kind == "session_title" {
        publish_title(db, req, lease, &row.payload, &result)?;
    }
    let mut snapshot = row.snapshot;
    snapshot["version"] = json!(row.version.checked_add(1).ok_or_else(Error::unavailable)?);
    snapshot["updated_at"] = json!(req.now);
    snapshot["status"] = json!(status);
    snapshot["result"] = result;
    snapshot["diagnostics"] = Value::Array(diagnostics);
    if db.execute(
        "UPDATE zeek_jobs SET status=?,updated_at=?,version=version+1,snapshot_json=?
         WHERE id=? AND version=? AND worker_token=? AND status IN ('running','cancelling')",
        params![
            status,
            req.now,
            snapshot.to_string(),
            lease.job_id,
            row.version,
            lease.token
        ],
    )? != 1
    {
        return Err(lost());
    }
    event(db, req, &snapshot, &row.payload)?;
    Ok(snapshot)
}
