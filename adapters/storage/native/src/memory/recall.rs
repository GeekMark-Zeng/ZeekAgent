use super::*;

/// The index identifies candidates. Only an authoritative, active fact from
/// the selected namespace can contribute content.
pub(super) fn ranked(
    db: &Connection,
    query: &str,
    scopes: &[Scope],
    limit: usize,
    manual: bool,
) -> Result<Vec<(Value, f64)>> {
    let coordination = scopes.first().is_some_and(|s| s.kind == "coordination");
    let terms = tokens(query);
    if manual && terms.len() > 4096 {
        return Err(invalid("Too many search terms."));
    }
    let Some(expression) = retrieval_expression(&terms, coordination, manual) else {
        if manual {
            return Err(invalid("The memory query contains no searchable terms."));
        }
        return Ok(vec![]);
    };
    let first = scopes.first().ok_or_else(denied)?;
    let second = scopes.get(1);
    let mut stmt = db.prepare_cached(
        "SELECT m.id,bm25(zeek_memory_search) AS rank
        FROM zeek_memory_search JOIN zeek_memory_catalog m ON m.ordinal=zeek_memory_search.rowid
        WHERE zeek_memory_search MATCH ?1 AND m.deleted=0 AND m.status='active' AND
         ((m.scope=?2 AND m.scope_id=?3) OR (m.scope=?4 AND m.scope_id=?5))
        ORDER BY rank,m.id",
    )?;
    let mut cursor = stmt.query(params![
        expression,
        first.kind,
        first.id,
        second.map(|s| &s.kind),
        second.map(|s| &s.id)
    ])?;
    let mut results = vec![];
    let mut seen = BTreeSet::new();
    while results.len() < limit
        && let Some(item) = cursor.next()?
    {
        let id: String = item.get(0)?;
        let (scope, value) = match facts::current(db, &id, coordination, false) {
            Ok(v) => v,
            Err(e) if e.status == 404 => continue,
            Err(e) => return Err(e),
        };
        if !scopes.contains(&scope) || value["status"] != "active" {
            continue;
        }
        if !manual && !coordination && !seen.insert(field(&value, "content")?.to_owned()) {
            continue;
        }
        results.push((value, -item.get::<_, f64>(1)?));
    }
    Ok(results)
}

pub(super) fn search(db: &Connection, req: &Call) -> Result<Reply> {
    validate_api("MemorySearch", &req.body)?;
    let owner = Scope::from_request(db, &req.body, false)?;
    if req.body["mode"] == "semantic" {
        return Err(Error::new(
            503,
            "dependency_unavailable",
            "No semantic memory index is configured.",
        ));
    }
    let size = req.body["limit"].as_u64().unwrap_or(5) as usize;
    let data = ranked(db, field(&req.body, "query")?, &[owner], size, true)?
        .into_iter()
        .map(|(item, score)| json!({"memory":item,"score":score}))
        .collect::<Vec<_>>();
    Ok(Reply::json(
        200,
        json!({"mode":"keyword","items":data,"diagnostics":[],
        "usage":{"estimated":false,"source":"unavailable"}}),
    ))
}

pub(super) fn limit(db: &Connection, requested: usize) -> Result<usize> {
    let service = settings::read(db)?;
    let policy = &service["memory"];
    if policy["retrieval_enabled"] != true {
        return Ok(0);
    }
    Ok(requested.min(policy["top_k"].as_u64().unwrap_or(0) as usize))
}

pub fn relevant(
    db: &Connection,
    workspace: Option<&str>,
    query: &str,
    requested: usize,
) -> Result<Vec<Value>> {
    permitted(db, workspace, query, requested, true)
}

pub(super) fn permitted(
    db: &Connection,
    workspace: Option<&str>,
    query: &str,
    requested: usize,
    include_user: bool,
) -> Result<Vec<Value>> {
    let size = limit(db, requested)?;
    if size == 0 {
        return Ok(vec![]);
    }
    let mut scopes = Vec::new();
    if include_user {
        scopes.push(Scope::load(db, Some("user"), None, None, false)?);
    } else if workspace.is_none() {
        return Ok(vec![]);
    }
    if let Some(ws) = workspace {
        scopes.push(Scope::load(db, Some("workspace"), Some(ws), None, false)?)
    }
    Ok(ranked(db, query, &scopes, size, false)?
        .into_iter()
        .map(|v| v.0)
        .collect())
}
