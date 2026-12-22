//! Scoped memory maintenance uses the same durable job authority as other
//! operations. Explicit rebuilds pin sources and can skip obsolete entries.
use super::*;
use crate::{conversations::pages::Page, effects, execution};
use zeekagent_kernel::JobLease;
use zeekagent_models::client::Cancellation;

pub const JOB_KINDS: &[&str] = &["index_rebuild", "memory_extraction", experience::KIND];

pub(super) fn enqueue(db: &Connection, req: &Call) -> Result<Reply> {
    validate_api("IndexRebuild", &req.body)?;
    let scope = Scope::from_request(db, &req.body, true)?;
    let index = field(&req.body, "index_name")?;
    let provider = if index == "memory_semantic" {
        Some(semantic::selected(db, false)?.ok_or_else(semantic::unavailable)?)
    } else {
        None
    };
    let sources = semantic::sources(db, &scope)?;
    let payload = json!({"index_name":index,"scope":scope.kind,"workspace_id":req.body["workspace_id"],
        "timeout_seconds":settings::read(db)?["limits"]["tool_timeout_seconds"],
        "scope_id":scope.id,"sources":sources,"provider_id":provider.as_ref().map(|v|&v.source().id),
        "fingerprint":provider.as_ref().map(semantic::signature)});
    let job = execution::enqueue_job(db, req, "index_rebuild", payload, "restart", None)?;
    let path = field(&job["links"], "job")?.to_string();
    Ok(Reply::json(202, job).location(path))
}

fn scope(db: &Connection, payload: &Value) -> Result<Scope> {
    let scope = Scope::from_request(db, payload, true)?;
    if payload["scope_id"] != scope.id || payload["scope"] != scope.kind {
        return Err(conflict());
    }
    Ok(scope)
}

pub(super) fn cancel(db: &Connection, req: &Call) -> Result<Reply> {
    validate_api("IndexRebuildCancel", &req.body)?;
    let id = req.parameter("job_id").ok_or_else(Error::missing)?;
    let (v, raw): (i64, String) = db
        .query_row(
            "SELECT version,payload_json FROM zeek_jobs WHERE id=? AND kind='index_rebuild'",
            [id],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    if Some(v) != req.version || req.body["expected_version"] != v {
        return Err(stale());
    }
    scope(db, &serde_json::from_str(&raw)?)?;
    execution::stop_job(db, req, id)?;
    let raw: String = db.query_row(
        "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
        [id],
        |r| r.get(0),
    )?;
    let body: Value = serde_json::from_str(&raw)?;
    let v = facts::version(&body)?;
    Ok(Reply::json(200, body).version(v))
}

pub(super) fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let index = req.operation == "listMemoryIndexJobs";
    let filter = req
        .query
        .get(if index { "index_name" } else { "session_id" });
    let status = req.query.get("status");
    if let Some(key) = filter {
        if index {
            if !matches!(key.as_str(), "memory_keyword" | "memory_semantic") {
                return Err(invalid("Unknown memory index."));
            }
        } else {
            conversations::require_session(db, key, false)?
        }
    }
    let kind = if index {
        "index_rebuild"
    } else {
        "memory_extraction"
    };
    let page = Page::start(db, req, json!([kind, filter, status]))?;
    let mut stmt=db.prepare_cached("SELECT c.id,c.position,c.body FROM zeek_catalog_versions c
        JOIN zeek_jobs j ON j.id=c.id
        WHERE c.kind='memory_job' AND c.revision<=?1 AND (c.superseded IS NULL OR c.superseded>?1)
        AND c.deleted=0 AND (c.owner=?2 OR (?2='memory_extraction' AND ?3 IS NULL AND c.owner='hyper_experience'))
        AND (?3 IS NULL OR c.relation=?3)
        AND (?4 IS NULL OR json_extract(c.body,'$.status')=?4)
        AND (c.position,c.id)>(?5,?6)
        AND (json_extract(j.payload_json,'$.session_id') IS NULL OR EXISTS(
            SELECT 1 FROM zeek_sessions s WHERE s.id=json_extract(j.payload_json,'$.session_id') AND s.deleted_at IS NULL))
        AND (json_extract(j.payload_json,'$.workspace_id') IS NULL OR EXISTS(
            SELECT 1 FROM zeek_workspaces w WHERE w.id=json_extract(j.payload_json,'$.workspace_id') AND w.deleted_at IS NULL))
        ORDER BY c.position,c.id LIMIT ?7")?;
    let mut rows = stmt.query(params![
        page.catalog(),
        kind,
        filter,
        status,
        page.position,
        page.key,
        page.limit() + 1
    ])?;
    let mut items = vec![];
    let mut next = None;
    while let Some(row) = rows.next()? {
        if items.len() == page.limit() {
            return page.finish(db, items, next);
        }
        let id: String = row.get(0)?;
        crate::visible_job(db, &id)?;
        let data: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let experience = !index && filter.is_none() && data["kind"] == experience::KIND;
        if data["id"] != id || (data["kind"] != kind && !experience) {
            return Err(conflict());
        }
        items.push(data);
        next = Some((row.get(1)?, id));
    }
    page.finish(db, items, None)
}

pub(crate) fn request(job: &JobLease) -> Call {
    let mut req = Call::new("memoryWorker");
    req.epoch = job.epoch.clone();
    req
}

fn data(db: &Connection, scope: &Scope, pair: &Value) -> Result<Option<semantic::Entry>> {
    let id = pair[0].as_str().ok_or_else(conflict)?;
    let version = pair[1].as_i64().ok_or_else(conflict)?;
    match facts::current(db, id, false, false) {
        Ok((current, row))
            if current == *scope && row["version"] == version && row["status"] == "active" =>
        {
            Ok(Some(semantic::Entry {
                id: id.into(),
                version,
                text: field(&row, "content")?.into(),
            }))
        }
        Ok((current, _)) if current != *scope => Err(denied()),
        Err(e) if e.status != 404 => Err(e),
        _ => Ok(None),
    }
}

fn snapshot(job: &JobLease, count: usize, skipped: usize, usage: Value) -> Value {
    json!({"kind":"index_rebuild","scope":job.payload["scope"],"workspace_id":job.payload["workspace_id"],
        "index_name":job.payload["index_name"],"items_indexed":count,"items_skipped":skipped,
        "usage":usage,"diagnostics":[]})
}

fn keyword(db: &Connection, job: &JobLease, cancel: &Cancellation) -> Result<Value> {
    let req = request(job);
    execution::validate_job_lease(db, &req, job)?;
    let owner = scope(db, &job.payload)?;
    let mut count = 0;
    let mut skipped = 0;
    for pair in job.payload["sources"].as_array().ok_or_else(conflict)? {
        if cancel.cancelled() {
            return Err(conflict());
        }
        if let Some(entry) = data(db, &owner, pair)? {
            let key = db.query_row(
                "SELECT ordinal FROM zeek_memory_catalog WHERE id=?",
                [&entry.id],
                |r| r.get(0),
            )?;
            facts::index(db, key, Some(&entry.text))?;
            count += 1;
        } else {
            skipped += 1
        }
    }
    execution::complete_job(
        db,
        &req,
        job,
        "succeeded",
        snapshot(job, count, skipped, semantic::usage(&[])),
        vec![],
    )
}

pub(crate) fn verify_binding(db: &Connection, job: &JobLease) -> Result<zeekagent_models::Binding> {
    if job.kind == experience::KIND {
        return experience::binding(db, job);
    }
    if job.kind == "memory_extraction" {
        return extraction::binding(db, job);
    }
    scope(db, &job.payload)?;
    let binding = semantic::selected(db, false)?.ok_or_else(semantic::unavailable)?;
    if job.kind != "index_rebuild"
        || job.payload["index_name"] != "memory_semantic"
        || job.payload["fingerprint"] != semantic::signature(&binding)
        || job.payload["provider_id"] != binding.source().id
    {
        return Err(conflict());
    }
    Ok(binding)
}

async fn rebuild(store: &Arc<Store>, job: &Arc<JobLease>, cancel: &Cancellation) -> Result<Value> {
    let items = job.payload["sources"].as_array().ok_or_else(conflict)?;
    for (ordinal, chunk) in items.chunks(32).enumerate() {
        if cancel.cancelled() {
            return Err(conflict());
        }
        let own = job.clone();
        let source = chunk.to_vec();
        let batch = store
            .read(move |db| {
                if db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_memory_job_steps WHERE job_id=? AND ordinal=?",
                    )?
                    .exists(params![own.job_id, ordinal])?
                {
                    return Ok(None);
                }
                let target = verify_binding(db, &own)?;
                let owner = scope(db, &own.payload)?;
                let mut entries = vec![];
                for pair in source {
                    if let Some(item) = data(db, &owner, &pair)? {
                        entries.push(item)
                    }
                }
                Ok(Some(semantic::Batch {
                    scope: owner,
                    target,
                    entries,
                    job: Some(own),
                }))
            })
            .await?;
        let Some(batch) = batch else { continue };
        if batch.entries.is_empty() {
            let owner = job.clone();
            let skipped = chunk.len();
            store
                .write(move |db| record(db, &owner, ordinal, 0, skipped, semantic::usage(&[])))
                .await?;
        } else {
            crate::inference::memory::embed(store.clone(), batch, ordinal, chunk.len(), cancel)
                .await?;
        }
    }
    let own = job.clone();
    store
        .write(move |db| {
            let req = request(&own);
            execution::validate_job_lease(db, &req, &own)?;
            verify_binding(db, &own)?;
            let (count, skipped, usage) = totals(db, &own)?;
            if count + skipped
                != own.payload["sources"]
                    .as_array()
                    .ok_or_else(conflict)?
                    .len()
            {
                return Err(conflict());
            }
            execution::complete_job(
                db,
                &req,
                &own,
                "succeeded",
                snapshot(&own, count, skipped, usage),
                vec![],
            )
        })
        .await
}

pub(crate) fn record(
    db: &Connection,
    job: &JobLease,
    ordinal: usize,
    indexed: usize,
    skipped: usize,
    usage: Value,
) -> Result<()> {
    execution::validate_job_lease(db, &request(job), job)?;
    db.execute(
        "INSERT INTO zeek_memory_job_steps(job_id,ordinal,items_indexed,items_skipped,usage_json)
        VALUES(?,?,?,?,?)",
        params![job.job_id, ordinal, indexed, skipped, usage.to_string()],
    )?;
    Ok(())
}

pub(super) fn totals(db: &Connection, job: &JobLease) -> Result<(usize, usize, Value)> {
    let mut stmt = db.prepare_cached(
        "SELECT items_indexed,items_skipped,usage_json FROM zeek_memory_job_steps
        WHERE job_id=? ORDER BY ordinal",
    )?;
    let mut cursor = stmt.query([&job.job_id])?;
    let (mut count, mut skipped) = (0usize, 0usize);
    let mut usage = Vec::new();
    while let Some(row) = cursor.next()? {
        count += row.get::<_, usize>(0)?;
        skipped += row.get::<_, usize>(1)?;
        let stat: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        if stat["source"] == "provider" {
            usage.push(stat)
        }
    }
    let mut total = semantic::usage(&[]);
    if !usage.is_empty() {
        for k in [
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "cache_read_tokens",
            "cache_creation_tokens",
            "reasoning_tokens",
        ] {
            if let Some(sum) = usage
                .iter()
                .try_fold(0u64, |n, item| n.checked_add(item[k].as_u64()?))
            {
                total[k] = json!(sum);
                total["source"] = json!("provider");
            }
        }
    }
    Ok((count, skipped, total))
}

pub async fn execute_job(
    store: Arc<Store>,
    lease: JobLease,
    cancel: Cancellation,
) -> Result<Value> {
    if !JOB_KINDS.contains(&lease.kind.as_str()) || store.epoch() != lease.epoch {
        return Err(conflict());
    }
    let job = Arc::new(lease);
    let result = if job.kind == experience::KIND {
        experience::execute(&store, &job, &cancel).await
    } else if job.kind == "memory_extraction" {
        extraction::execute(&store, &job, &cancel).await
    } else if job.payload["index_name"] == "memory_keyword" {
        let own = job.clone();
        let stop = cancel.clone();
        store.write(move |db| keyword(db, &own, &stop)).await
    } else {
        rebuild(&store, &job, &cancel).await
    };
    match result{
        Ok(reply)=>Ok(reply),
        Err(error)=>store.write(move|db|{
            let uncertain=effects::ensure_settled(db,None,Some(&job.job_id)).is_err();
            let status=if uncertain{"recovery_required"}else if cancel.cancelled(){"cancelled"}else{"failed"};
            let diagnostics=vec![json!({"severity":"error","code":error.code,
                "message":"The saved memory source or authorized provider could not be verified.","details":{}})];
            execution::complete_job(db,&request(&job),&job,status,Value::Null,diagnostics)
        }).await
    }
}
