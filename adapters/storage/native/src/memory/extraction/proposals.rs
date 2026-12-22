//! Decode untrusted suggestions twice: once at generation and once before
//! atomically publishing all segments. A partial run cannot mutate a fact.
use super::*;

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Response {
    summary: String,
    facts: Vec<Fact>,
}

#[derive(serde::Deserialize, serde::Serialize)]
#[serde(deny_unknown_fields)]
struct Fact {
    content: String,
    category: zeekagent_memory::Category,
    scope: zeekagent_memory::Scope,
    confidence: f64,
    source_ids: Vec<String>,
    supersedes: Option<String>,
}

fn scope(fact: &Fact, db: &Connection, job: &JobLease) -> Result<Scope> {
    let level = match fact.scope {
        zeekagent_memory::Scope::User => "user",
        zeekagent_memory::Scope::Workspace => "workspace",
    };
    Scope::load(
        db,
        Some(level),
        job.workspace_id.as_deref(),
        job.session_id.as_deref(),
        true,
    )
}

fn validate(
    fact: &Fact,
    db: &Connection,
    job: &JobLease,
    ordinal: usize,
    records: &[Value],
) -> Result<Scope> {
    let segment = &job.payload["segments"][ordinal];
    let expected = scope(fact, db, job)?;
    let ids = &fact.source_ids;
    if fact.content.trim().is_empty()
        || fact.content.chars().count() > 16384
        || !(0.0..=1.0).contains(&fact.confidence)
        || ids.is_empty()
        || ids.len() > 64
        || ids.iter().collect::<BTreeSet<_>>().len() != ids.len()
    {
        return Err(conflict());
    }
    let allowed = segment["ranges"].as_array().ok_or_else(conflict)?;
    if ids
        .iter()
        .any(|id| !allowed.iter().any(|r| r["id"] == id.as_str()))
    {
        return Err(conflict());
    }
    if expected.kind == "user"
        && fact.category == zeekagent_memory::Category::Preference
        && !records
            .iter()
            .any(|row| row["role"] == "user" && ids.iter().any(|id| row["id"] == id.as_str()))
    {
        return Err(denied());
    }
    if let Some(old) = &fact.supersedes {
        let allowed = segment["candidates"]
            .as_array()
            .ok_or_else(conflict)?
            .iter()
            .find(|v| v["scope"] == expected.kind && v["id"] == old.as_str())
            .ok_or_else(denied)?;
        let source = facts::current(db, old, false, true)?;
        if source.0 != expected
            || source.1["status"] != "active"
            || source.1["never_forget"] == true
            || source.1["category"] != json!(fact.category)
            || source.1["version"] != allowed["version"]
            || digest(&source.1)? != allowed["digest"]
            || !records.iter().any(|row| {
                ids.iter().any(|id| row["id"] == id.as_str())
                    && row["created_at"].as_str() > source.1["updated_at"].as_str()
            })
        {
            return Err(conflict());
        }
    }
    Ok(expected)
}

pub(crate) fn prepare(
    db: &Connection,
    job: &JobLease,
    ordinal: usize,
    value: Value,
    usage: Value,
) -> Result<()> {
    let result: Response = serde_json::from_value(value).map_err(|_| conflict())?;
    if result.summary.trim().is_empty() || result.facts.len() > 32 {
        return Err(conflict());
    }
    let (_, records) = load(db, job)?;
    for fact in &result.facts {
        validate(fact, db, job, ordinal, &records)?;
    }
    jobs::record(db, job, ordinal, result.facts.len(), 0, usage)?;
    if db.execute("UPDATE zeek_memory_job_steps SET proposals=? WHERE job_id=? AND ordinal=? AND proposals IS NULL",
        params![serde_json::to_string(&result.facts)?,job.job_id,ordinal])?!=1{return Err(conflict())}
    Ok(())
}

fn origin(fact: &Fact, records: &[Value]) -> Result<Vec<String>> {
    let mut ids = fact.source_ids.clone();
    for row in records
        .iter()
        .filter(|row| fact.source_ids.iter().any(|id| row["id"] == id.as_str()))
    {
        for source in row["source_ids"].as_array().ok_or_else(conflict)? {
            let id = source.as_str().ok_or_else(conflict)?;
            if !ids.iter().any(|v| v == id) {
                ids.push(id.into());
            }
        }
    }
    Ok(ids)
}

fn save(
    db: &Connection,
    req: &Call,
    scope: &Scope,
    fact: &Fact,
    ids: &[String],
    job: &JobLease,
) -> Result<Option<String>> {
    let mut value = facts::initial(
        req,
        scope,
        &json!(fact),
        json!(ids),
        field(&job.payload, "source_digest")?.into(),
    );
    value["confidence"] = json!(fact.confidence);
    value["supersedes"] = json!(fact.supersedes);
    if facts::suppressed(db, scope, &value)? {
        return Ok(None);
    }
    let mut check = db.prepare_cached(
        "SELECT 1 FROM zeek_memory_suppressions WHERE scope=? AND scope_id=? AND source_digest=?",
    )?;
    for id in ids {
        if check.exists(params![
            scope.kind,
            scope.id,
            digest(&json!({"deleted_source":id}))?
        ])? {
            return Ok(None);
        }
    }
    let previous = db
        .query_row(
            "SELECT id FROM zeek_memory_catalog WHERE scope=? AND scope_id=? AND fingerprint=?
        AND deleted=0 AND status='active' ORDER BY ordinal LIMIT 1",
            params![scope.kind, scope.id, fingerprint(&fact.content)],
            |r| r.get::<_, String>(0),
        )
        .optional()?;
    if let Some(id) = previous {
        let (owner, current) = facts::current(db, &id, false, false)?;
        if owner != *scope || current["category"] != value["category"] {
            return Ok(None);
        }
        return Ok(Some(id));
    }
    if let Some(old) = &fact.supersedes {
        let (owner, mut current) = facts::current(db, old, false, true)?;
        if owner != *scope || current["status"] != "active" || current["never_forget"] != false {
            return Err(conflict());
        }
        current["status"] = json!("superseded");
        facts::advance(req, &mut current)?;
        facts::publish(db, req, scope, &current, facts::Intent::Retire)?;
    }
    facts::publish(db, req, scope, &value, facts::Intent::Automatic)?;
    Ok(Some(field(&value, "id")?.into()))
}

pub(super) fn publish(db: &Connection, job: &Arc<JobLease>) -> Result<Value> {
    let req = jobs::request(job);
    execution::validate_job_lease(db, &req, job)?;
    let (target, records) = load(db, job)?;
    let segments = job.payload["segments"].as_array().ok_or_else(conflict)?;
    let mut plans = vec![];
    let mut replaced = BTreeSet::new();
    for (index, segment) in segments.iter().enumerate() {
        inference::memory::verify_extraction(db, job, &target, index)?;
        segments::validate(db, job, segment, &records)?;
        let raw: String = db.query_row(
            "SELECT proposals FROM zeek_memory_job_steps WHERE job_id=? AND ordinal=?",
            params![job.job_id, index],
            |r| r.get(0),
        )?;
        let facts: Vec<Fact> = serde_json::from_str(&raw)?;
        if facts.len() > 32 {
            return Err(conflict());
        }
        for fact in facts {
            if let Some(id) = &fact.supersedes
                && !replaced.insert(id.clone())
            {
                return Err(conflict());
            }
            let owner = validate(&fact, db, job, index, &records)?;
            let ids = origin(&fact, &records)?;
            plans.push((fact, owner, ids));
        }
    }
    let mut ids = vec![];
    for (fact, owner, sources) in &plans {
        if let Some(id) = save(db, &req, owner, fact, sources, job)?
            && !ids.contains(&id)
        {
            ids.push(id);
        }
    }
    let (total, _, usage) = jobs::totals(db, job)?;
    if total != plans.len() {
        return Err(conflict());
    }
    let result = json!({"kind":"memory_extraction","memory_ids":ids,"usage":usage,
        "source_digest":job.payload["source_digest"],"diagnostics":[]});
    execution::complete_job(db, &req, job, "succeeded", result, vec![])
}
