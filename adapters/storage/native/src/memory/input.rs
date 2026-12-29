//! Recall is selection, not permission. Bind exact versions without leaking a
//! different workspace's content or trusting an extension's provider override.
use super::*;
use crate::execution::Lease;

pub struct Recall {
    pub references: Vec<Value>,
    pub contents: Vec<Value>,
}

fn allowed(lease: &Lease, row: &Value) -> bool {
    match row["scope"].as_str() {
        Some("workspace") => lease.workspace_id.as_deref() == row["scope_id"].as_str(),
        Some("user") => lease.configuration["model_scope"] == "",
        _ => false,
    }
}

fn configured(db: &Connection, lease: &Lease) -> Result<usize> {
    let frozen = &lease.configuration["memory"];
    if frozen["retrieval_enabled"] != true {
        return Ok(0);
    }
    let raw: Option<String> = db
        .prepare_cached("SELECT body FROM zeek_workspace_settings WHERE workspace_id=?")?
        .query_row([lease.workspace_id.as_deref()], |r| r.get(0))
        .optional()?;
    let user = settings::read(db)?;
    let current = raw
        .map(|s| serde_json::from_str::<Value>(&s))
        .transpose()?
        .unwrap_or(Value::Null);
    if current["memory"]["retrieval_enabled"] == false
        || user["memory"]["retrieval_enabled"] != true
    {
        return Ok(0);
    }
    let capped = frozen["top_k"]
        .as_u64()
        .unwrap_or(0)
        .min(current["memory"]["top_k"].as_u64().unwrap_or(u64::MAX));
    recall::limit(db, capped as usize)
}

pub fn recall_for_run(db: &Connection, lease: &Lease, query: &str) -> Result<Recall> {
    let n = configured(db, lease)?;
    let mut view = Recall {
        references: vec![],
        contents: vec![],
    };
    if n == 0 || query.trim().is_empty() {
        return Ok(view);
    }
    // Rank and deduplicate only within the model's current disclosure scope.
    let include_user = lease.configuration["model_scope"] == "";
    for item in recall::permitted(db, lease.workspace_id.as_deref(), query, n, include_user)? {
        if !allowed(lease, &item) {
            continue;
        }
        view.references
            .push(json!({"id":item["id"],"version":item["version"],"digest":digest(&item)?}));
        view.contents
            .push(json!({"category":item["category"],"content":item["content"]}));
    }
    Ok(view)
}

pub(crate) fn verify_recall(db: &Connection, lease: &Lease, attempt: &str) -> Result<()> {
    let raw: Option<String> = db
        .prepare_cached(
            "SELECT json_extract(snapshot_json,'$.memory_sources')
        FROM zeek_contexts WHERE attempt_id=? AND session_id=?",
        )?
        .query_row([attempt, &lease.session_id], |r| r.get(0))
        .optional()?
        .flatten();
    let Some(raw) = raw.filter(|v| v != "[]") else {
        return Ok(());
    };
    let refs: Vec<Value> = serde_json::from_str(&raw)?;
    if refs.len() > configured(db, lease)? {
        return Err(denied());
    }
    for source in refs {
        let (_, item) = facts::current(db, field(&source, "id")?, false, false)?;
        if !allowed(lease, &item)
            || item["status"] != "active"
            || item["version"] != source["version"]
            || source["digest"] != digest(&item)?
        {
            return Err(denied());
        }
    }
    Ok(())
}
