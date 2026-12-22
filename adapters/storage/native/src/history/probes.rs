//! Explicitly retire a disconnected historical availability check. This
//! cannot resolve an operation, claim a provider outcome or schedule a call.
//! The original request, worker identity and unknown outcome remain sealed.
use super::{hash, invalid, parse, text};
use crate::{Result, utc_now};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::BTreeMap;

fn rejected() -> crate::Error {
    invalid().details(json!({"check":"probe_review"}))
}

fn source_job(db: &Connection, id: &str) -> Result<(Value, String)> {
    let mut read = db.prepare_cached(
        "SELECT r.entity_json,r.digest FROM zeek_history_owners o
          JOIN zeek_history_rows r ON o.table_name=r.table_name AND o.ordinal=r.ordinal
         WHERE o.identity=? AND o.table_name='zeek_jobs'",
    )?;
    let mut rows = read.query([id])?;
    let row = rows.next()?.ok_or_else(rejected)?;
    let raw: String = row.get(0)?;
    let digest: String = row.get(1)?;
    if rows.next()?.is_some() || hash(&raw) != digest {
        return Err(rejected());
    }
    let job = parse(&raw)?;
    if job["id"] != id
        || job["kind"] != "provider_test"
        || job["status"] != "recovery_required"
        || !job["run_id"].is_null()
        || job["recovery_policy"] != "reconcile"
    {
        return Err(rejected());
    }
    Ok((job, digest))
}

fn scope(db: &Connection, source: &Value) -> Result<String> {
    let payload = parse(text(source, "payload_json")?)?;
    let provider = text(&payload, "provider_id")?;
    let binding = &payload["binding"];
    if payload.as_object().is_none_or(|o| o.len() != 3)
        || payload["timeout_seconds"].as_u64().is_none_or(|n| n == 0)
        || binding["provider_resource_id"] != provider
        || binding["provider_scope"] != "user"
        || binding.as_object().is_none_or(|o| {
            o.keys().any(|k| {
                !matches!(
                    k.as_str(),
                    "model_ref"
                        | "selection_source"
                        | "provider"
                        | "profile"
                        | "provider_scope"
                        | "workspace_id"
                        | "provider_resource_id"
                        | "dependencies"
                )
            })
        })
        || !binding["workspace_id"].is_null()
        || !binding["profile"].is_object()
        || !binding["provider"].is_object()
        || !binding["model_ref"].is_string()
        || binding
            .get("dependencies")
            .is_some_and(|deps| deps.as_object().is_none_or(|m| !m.is_empty()))
        || !db
            .prepare_cached("SELECT 1 FROM zeek_providers WHERE id=? AND workspace_id IS NULL")?
            .exists([provider])?
    {
        return Err(rejected());
    }
    Ok(provider.to_owned())
}

fn audit_receipt(row: &Value, id: &str, provider: &str) -> Result<()> {
    let response = parse(text(row, "response_json")?)?;
    let body = &response["body"];
    if row["method"] != "POST"
        || row["normalized_path"] != format!("/api/v1/providers/{provider}/tests")
        || response["status_code"] != 202
        || body["job_id"] != id
        || body["status"] != "queued"
        || !body["operation_id"].is_null()
        || body["links"] != json!({"job":format!("/api/v1/jobs/{id}")})
        || body.as_object().is_none_or(|doc| {
            doc.keys()
                .any(|key| !matches!(key.as_str(), "job_id" | "status" | "operation_id" | "links"))
        })
    {
        return Err(rejected());
    }
    Ok(())
}

fn audit_event(row: &Value, id: &str) -> Result<()> {
    let detail = parse(text(row, "payload_json")?)?;
    if row["type"] != "job.status"
        || row["job_id"] != id
        || detail["job_id"] != id
        || detail["kind"] != "provider_test"
        || !detail["result_url"].is_null()
        || !matches!(
            detail["status"].as_str(),
            Some("queued" | "running" | "recovery_required")
        )
        || [
            "session_id",
            "turn_id",
            "run_id",
            "generation",
            "invocation_id",
            "attempt_id",
        ]
        .iter()
        .any(|k| !row[*k].is_null())
        || detail.as_object().is_none_or(|o| {
            o.keys().any(|k| {
                !matches!(
                    k.as_str(),
                    "kind"
                        | "job_id"
                        | "attempts"
                        | "updated_at"
                        | "version"
                        | "status"
                        | "result_url"
                )
            })
        })
    {
        return Err(rejected());
    }
    Ok(())
}

/// Only the exact originating HTTP acceptance and its own unscoped progress
/// receipts may name this probe. A secondary reference anywhere in the
/// historical inventory is cause for review, even for a settled operation.
fn isolated(db: &Connection, id: &str, provider: &str) -> Result<()> {
    super::fragments::check_probe(db, id).map_err(|_| rejected())?;
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_operations WHERE job_id=?1
         UNION ALL SELECT 1 FROM zeek_processes WHERE job_id=?1
         UNION ALL SELECT 1 FROM zeek_approvals WHERE job_id=?1
         UNION ALL SELECT 1 FROM zeek_retention_pins WHERE owner_id=?1 OR target_id=?1
         UNION ALL SELECT 1 FROM zeek_workspace_job_owners WHERE job_id=?1 LIMIT 1",
        )?
        .exists([id])?
    {
        return Err(rejected());
    }
    let mut q = db.prepare_cached(
        "SELECT table_name,entity_json FROM zeek_history_rows WHERE instr(entity_json,?)>0",
    )?;
    let mut rows = q.query([id])?;
    let mut own = 0;
    let mut receipt = 0;
    while let Some(row) = rows.next()? {
        let name: String = row.get(0)?;
        let data = parse(&row.get::<_, String>(1)?)?;
        match name.as_str() {
            "zeek_jobs" if data["id"] == id => own += 1,
            "zeek_events" => audit_event(&data, id)?,
            "zeek_idempotency" => {
                audit_receipt(&data, id, provider)?;
                receipt += 1;
            }
            _ => return Err(rejected()),
        }
    }
    if own != 1 || receipt != 1 {
        return Err(rejected());
    }
    Ok(())
}

fn check_snapshot(job: &Value, original: &Value) -> Result<()> {
    if job.as_object().is_none_or(|o| {
        o.keys().any(|k| {
            !matches!(
                k.as_str(),
                "id" | "version"
                    | "created_at"
                    | "updated_at"
                    | "kind"
                    | "status"
                    | "run_id"
                    | "attempts"
                    | "result"
                    | "artifact_ids"
                    | "approval_ids"
                    | "diagnostics"
            )
        })
    }) || ["id", "version", "kind", "status", "attempts"]
        .iter()
        .any(|k| job[*k] != original[*k])
        || !job["run_id"].is_null()
        || !job["result"].is_null()
        || job["approval_ids"] != json!([])
        || job["artifact_ids"] != json!([])
        || job["attempts"].as_u64().is_none_or(|n| n == 0)
        || !job["diagnostics"].is_array()
    {
        return Err(rejected());
    }
    Ok(())
}

struct Job {
    id: String,
    digest: String,
    version: i64,
    state: String,
    worker: Option<String>,
}

fn held(db: &Connection) -> Result<Vec<Job>> {
    let mut q=db.prepare_cached(
        "SELECT j.id,j.version,j.snapshot_json,j.worker_token FROM zeek_jobs j
         JOIN zeek_history_jobs h ON h.job_id=j.id WHERE h.held=1 AND j.status='recovery_required'
          AND j.kind='provider_test' AND j.run_id IS NULL AND j.recovery_policy='reconcile' ORDER BY j.ordinal"
    )?;
    Ok(q.query_map([], |r| {
        let id: String = r.get(0)?;
        Ok(Job {
            digest: hash(&id),
            id,
            version: r.get(1)?,
            state: r.get(2)?,
            worker: r.get(3)?,
        })
    })?
    .collect::<rusqlite::Result<_>>()?)
}

fn receipts(report: &Value) -> Result<BTreeMap<String, &Value>> {
    let mut completed = BTreeMap::new();
    if let Some(data) = report.get("archived_probes") {
        for item in data.as_array().ok_or_else(rejected)? {
            if completed
                .insert(text(item, "job_sha256")?.to_owned(), item)
                .is_some()
            {
                return Err(rejected());
            }
        }
    }
    Ok(completed)
}

pub(super) fn candidates(db: &Connection, report: &Value) -> Result<Vec<Value>> {
    let receipts = receipts(report)?;
    Ok(held(db)?
        .iter()
        .filter(|job| !receipts.contains_key(&job.digest))
        .map(|job| json!({"job_sha256":job.digest,"version":job.version}))
        .collect())
}

pub(super) fn archive(
    db: &Connection,
    report: &mut Value,
    review: &str,
    digest: &str,
    operator: &str,
) -> Result<()> {
    let actor = operator.trim();
    if actor.is_empty()
        || actor.len() > 128
        || actor.chars().any(char::is_control)
        || receipts(report)?.contains_key(digest)
        || !report["blockers"]
            .as_array()
            .is_some_and(|r| r.iter().any(|v| v == "interrupted_jobs"))
    {
        return Err(rejected());
    }
    let mut candidates = held(db)?.into_iter().filter(|item| item.digest == digest);
    let task = candidates.next().ok_or_else(rejected)?;
    let id = &task.id;
    if candidates.next().is_some()
        || !id.strip_prefix("job_").is_some_and(|suffix| {
            suffix.len() == 32 && suffix.bytes().all(|c| c.is_ascii_hexdigit())
        })
    {
        return Err(rejected());
    }
    let (source, source_hash) = source_job(db, id)?;
    let provider = scope(db, &source)?;
    let mut state = parse(&task.state)?;
    check_snapshot(&state, &source)?;
    if source["version"] != task.version
        || source["snapshot_json"] != task.state
        || source["worker_token"].as_str() != task.worker.as_deref()
    {
        return Err(rejected());
    }
    isolated(db, id, &provider)?;
    let now = utc_now();
    let version = task.version.checked_add(1).ok_or_else(rejected)?;
    state["version"] = json!(version);
    state["updated_at"] = json!(now);
    state["diagnostics"].as_array_mut().ok_or_else(rejected)?.push(json!({
        "severity":"warning","code":"legacy_probe_archived",
        "message":"Archived offline. The provider outcome and any usage remain unknown. This probe cannot be retried."
    }));
    let serialized = state.to_string();
    if db.execute(
        "UPDATE zeek_jobs SET version=?,updated_at=?,worker_token=NULL,snapshot_json=? WHERE id=?
           AND version=? AND status='recovery_required' AND kind='provider_test' AND run_id IS NULL
           AND attempts=? AND snapshot_json=? AND payload_json=? AND worker_token IS ?",
        params![
            version,
            now,
            serialized,
            id,
            task.version,
            state["attempts"].as_u64(),
            task.state,
            text(&source, "payload_json")?,
            task.worker
        ],
    )? != 1
    {
        return Err(rejected());
    }
    if report.get("archived_probes").is_none() {
        report["archived_probes"] = json!([]);
    }
    report["archived_probes"].as_array_mut().ok_or_else(rejected)?.push(json!({
        "job_sha256":digest,"version":version,"source_sha256":source_hash,"state_sha256":hash(&serialized),
        "archived_at":now,"operator_sha256":hash(actor),"prior_review_sha256":review,
        "external_result":"unknown","usage":"unknown","action":"archive_without_dispatch"
    }));
    if !pending(db, report, true)? {
        report["blockers"]
            .as_array_mut()
            .ok_or_else(rejected)?
            .retain(|v| v != "interrupted_jobs");
    }
    Ok(())
}

fn pending(db: &Connection, report: &Value, transferred_only: bool) -> Result<bool> {
    let mut receipts = receipts(report)?;
    let held_count: u64 = db.query_row(
        "SELECT count(*) FROM zeek_history_jobs WHERE held=1",
        [],
        |r| r.get(0),
    )?;
    let mut count = 0;
    for job in held(db)? {
        if let Some(item) = receipts.remove(&job.digest) {
            if job.worker.is_some()
                || job.version != item["version"]
                || item["state_sha256"] != hash(&job.state)
                || item["action"] != "archive_without_dispatch"
                || item["external_result"] != "unknown"
                || item["usage"] != "unknown"
                || item["source_sha256"] != source_job(db, &job.id)?.1
            {
                return Err(rejected());
            }
            count += 1;
        }
    }
    if !receipts.is_empty() {
        return Err(rejected());
    }
    if transferred_only {
        return Ok(held_count != count);
    }
    let unfinished: u64 = db.query_row(
        "SELECT count(*) FROM zeek_jobs WHERE status NOT IN ('succeeded','failed','cancelled')",
        [],
        |r| r.get(0),
    )?;
    Ok(held_count != count || unfinished != count)
}

pub(super) fn has_pending(db: &Connection) -> Result<bool> {
    let saved: Option<String> = db
        .prepare_cached(
            "SELECT review_json FROM zeek_history_transfer WHERE id=1 AND review_json IS NOT NULL",
        )?
        .query_row([], |r| r.get(0))
        .optional()?;
    let report = saved
        .as_deref()
        .map(parse)
        .transpose()?
        .unwrap_or(Value::Null);
    pending(db, &report, false)
}

pub(super) fn verify_marker(db: &Connection, report: &Value) -> Result<()> {
    let marked = report["blockers"]
        .as_array()
        .ok_or_else(rejected)?
        .iter()
        .any(|v| v == "interrupted_jobs");
    if marked != pending(db, report, true)? {
        return Err(rejected());
    }
    Ok(())
}
