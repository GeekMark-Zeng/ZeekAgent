//! Transfer authoritative project facts only. Never import live provenance,
//! supersession edges pointing outside the archive or a different owner.
use super::*;

pub(crate) fn portable(db: &Connection, workspace: &str, limit: u64) -> Result<Vec<Value>> {
    let owner = Scope::load(db, Some("workspace"), Some(workspace), None, false)?;
    let mut stmt = db.prepare_cached(
        "SELECT id FROM zeek_memory_catalog
        WHERE scope='workspace' AND scope_id=? AND deleted=0 ORDER BY id",
    )?;
    let mut rows = stmt.query([workspace])?;
    let mut result = vec![];
    let mut left = limit;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let (current, record) = match facts::current(db, &id, false, false) {
            Err(e) if e.status == 404 => continue,
            other => other?,
        };
        if current != owner {
            return Err(denied());
        }
        left = left
            .checked_sub(serde_json::to_vec(&record)?.len() as u64)
            .ok_or_else(|| {
                Error::new(
                    413,
                    "payload_too_large",
                    "The selected facts exceed the transfer limit.",
                )
            })?;
        result.push(record)
    }
    Ok(result)
}

fn remap(transfer: &str, old: &str) -> Result<String> {
    Ok(format!(
        "memory_{}",
        &digest(&json!({"import_job":transfer,"source_id":old}))?[7..39]
    ))
}

pub(crate) fn apply(
    db: &Connection,
    req: &Call,
    payload: &Value,
    source: &str,
    items: &[Value],
) -> Result<usize> {
    if db.is_autocommit()
        || !payload["selection"]
            .as_array()
            .is_some_and(|all| all.iter().any(|v| v == "memories"))
    {
        return Err(denied());
    }
    let workspace = field(payload, "workspace_id")?;
    let transfer = field(payload, "transfer_id")?;
    let archive = field(payload, "archive_id")?;
    let owner = Scope::load(db, Some("workspace"), Some(workspace), None, true)?;
    let targets = items
        .iter()
        .map(|item| field(item, "id"))
        .collect::<Result<BTreeSet<_>>>()?;
    if targets.len() != items.len() {
        return Err(conflict());
    }
    for item in items {
        validate_api("Memory", item)?;
        if item["scope"] != "workspace" || item["scope_id"] != source {
            return Err(denied());
        }
        let mut next = item.clone();
        next["id"] = json!(remap(transfer, field(item, "id")?)?);
        next["version"] = json!(1);
        next["scope_id"] = json!(workspace);
        next["updated_at"] = json!(req.now);
        next["source_ids"] = json!([archive]);
        next["source_digest"] = json!(digest(
            &json!({"archive":payload["archive_digest"],"id":item["id"]})
        )?);
        next["supersedes"] = match item["supersedes"].as_str() {
            Some(prior) if targets.contains(prior) && item["id"] != prior => {
                json!(remap(transfer, prior)?)
            }
            _ => Value::Null,
        };
        facts::publish(db, req, &owner, &next, facts::Intent::Manual)?;
    }
    Ok(items.len())
}
