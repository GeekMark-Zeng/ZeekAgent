//! Optional, explicit report lessons. The delivery transaction only authorizes
//! a frozen source. Worker failures do not modify the delivery or publish text.
use super::*;
use crate::{configuration, effects, execution, inference};
use zeekagent_kernel::JobLease;
use zeekagent_models::{Binding, client::Cancellation};

mod proposals;
mod source;
pub(crate) use proposals::prepare;
use source::Source;
pub(crate) use source::enqueue;

pub(crate) const KIND: &str = "hyper_experience";

/// These are coordinator jobs, not run jobs. Publish the same frozen public
/// job shape as memory extraction without attributing it to a child session.
pub(crate) fn event(db: &Connection, snapshot: &Value) -> Result<()> {
    let id = field(snapshot, "id")?;
    let count = db.execute(
        "INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
         SELECT 'memory_job',id,kind,json_extract(payload_json,'$.report_id'),printf('%020d',ordinal),0,0,snapshot_json
           FROM zeek_jobs WHERE id=? AND kind=? AND version=?",
        params![id, KIND, snapshot["version"].as_i64()],
    )?;
    if count != 1 {
        return Err(conflict());
    }
    if matches!(
        snapshot["status"].as_str(),
        Some("succeeded" | "failed" | "cancelled")
    ) {
        db.execute(
            "UPDATE zeek_memory_job_steps SET proposals=NULL WHERE job_id=?",
            [id],
        )?;
    }
    Ok(())
}

/// A report quote is relative to the report, never to the shorter user input.
/// Restored history without a live source and receipt cannot grant recall.
pub(super) fn available(db: &Connection, basis: &Value) -> Result<Option<String>> {
    let report = &basis["report"];
    let raw=db.prepare_cached(
        "SELECT payload_json FROM zeek_catalog_versions v JOIN zeek_jobs j ON j.id=v.id
         WHERE v.kind='memory_job' AND v.relation=?1 AND v.superseded IS NULL
           AND j.kind='hyper_experience' AND j.status='succeeded'
           AND json_extract(payload_json,'$.report_id')=?1 AND json_extract(payload_json,'$.report_digest')=?2
           AND json_extract(payload_json,'$.report_version')=?3
           AND json_extract(snapshot_json,'$.result.proposed')>0")?
        .query_row(params![report["id"].as_str(),report["digest"].as_str(),report["version"].as_i64()],
            |row|row.get::<_,String>(0)).optional()?;
    let Some(raw) = raw else { return Ok(None) };
    let claims: Value = serde_json::from_str(&raw)?;
    let source = match source::load(db, &claims) {
        Ok(s) => s,
        Err(e) if e.status < 500 => return Ok(None),
        Err(e) => return Err(e),
    };
    if !source
        .basis
        .as_object()
        .ok_or_else(conflict)?
        .iter()
        .all(|(k, v)| basis[k] == *v)
    {
        return Ok(None);
    }
    let start = basis["start_offset"].as_u64().unwrap_or(u64::MAX) as usize;
    let end = basis["end_offset"].as_u64().unwrap_or(0) as usize;
    if start >= end || end > source.summary.chars().count() {
        return Ok(None);
    }
    Ok(Some(source.workspace))
}

pub(crate) fn binding(db: &Connection, job: &JobLease) -> Result<Binding> {
    if job.kind != KIND || job.payload["epoch"] != job.epoch {
        return Err(conflict());
    }
    Ok(source::load(db, &job.payload)?.model)
}

fn complete(db: &Connection, job: &JobLease, count: usize, reason: Option<&str>) -> Result<Value> {
    let (_, _, usage) = jobs::totals(db, job)?;
    let result = json!({"kind":KIND,"report_id":job.payload["report_id"],"proposed":count,
        "usage":usage,"reason":reason});
    execution::complete_job(db, &jobs::request(job), job, "succeeded", result, vec![])
}

async fn process(store: &Arc<Store>, job: &Arc<JobLease>, cancel: &Cancellation) -> Result<Value> {
    loop {
        if cancel.cancelled() {
            return Err(conflict());
        }
        let work = job.clone();
        let next = store
            .read(move |db| {
                execution::validate_job_lease(db, &jobs::request(&work), &work)?;
                let source = source::load(db, &work.payload)?;
                proposals::next(db, &work, &source)
            })
            .await?;
        let Some((ordinal, request)) = next else {
            break;
        };
        inference::memory::extract(store.clone(), job.clone(), ordinal, request, cancel).await?;
    }
    let work = job.clone();
    let stop = cancel.clone();
    store
        .write(move |db| {
            if stop.cancelled() {
                return Err(conflict());
            }
            proposals::publish(db, &work)
        })
        .await
}

pub(super) async fn execute(
    store: &Arc<Store>,
    job: &Arc<JobLease>,
    cancel: &Cancellation,
) -> Result<Value> {
    configuration::refresh(store, job.payload["source_workspace"].as_str()).await?;
    let error = match process(store, job, cancel).await {
        Ok(done) => return Ok(done),
        Err(e) if e.status < 500 && !cancel.cancelled() => e,
        Err(e) => return Err(e),
    };
    let work = job.clone();
    let stop = cancel.clone();
    store
        .write(move |db| {
            if stop.cancelled() {
                return Err(conflict());
            }
            execution::validate_job_lease(db, &jobs::request(&work), &work)?;
            effects::ensure_settled(db, None, Some(&work.job_id))?;
            let reason = match source::load(db, &work.payload) {
                Err(e) if e.status >= 500 => return Err(e),
                Err(e) if e.status == 403 => "permission_denied",
                Err(_) => "experience_source_changed",
                Ok(_) if error.status == 422 => "invalid_request",
                Ok(_) if error.status == 403 => "permission_denied",
                Ok(_) => return Err(error),
            };
            complete(db, &work, 0, Some(reason))
        })
        .await
}
