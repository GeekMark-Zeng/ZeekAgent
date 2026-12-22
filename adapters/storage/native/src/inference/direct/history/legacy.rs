//! Imported restrictions can only narrow access. Opaque legacy settings,
//! absent mandates and nonmatching revocations never create a destination.
use super::*;
use std::collections::{BTreeMap, BTreeSet};

fn object(value: &Value) -> Result<Value> {
    match value.as_str() {
        Some(text) => Ok(serde_json::from_str(text)?),
        None => Ok(value.clone()),
    }
}

fn allowed(
    db: &Connection,
    config: &Value,
    run: &Value,
    assignment: Option<&Value>,
    grant: Option<&Value>,
    mandates: &BTreeMap<String, Value>,
) -> Result<Value> {
    let current = &run["execution_limit"];
    let Some(key) = current["mandate_id"].as_str() else {
        return Ok(json!({}));
    };
    let Some(mandate) = mandates.get(key) else {
        return Ok(json!({}));
    };
    let owner = &current["work_item_id"];
    if current["source_passages_verified"] != true
        || !owner.is_string()
        || mandate["work_item_id"] != *owner
        || mandate["status"] != "active"
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_hyper_work_items WHERE id=? AND session_id=?
              AND management_state<>'source_retired' AND intent<>'stopped'",
            )?
            .exists(params![owner.as_str(), run["session_id"].as_str()])?
    {
        return Ok(json!({}));
    }
    let issued = if let Some(record) = grant {
        if record["session_id"] != run["session_id"]
            || record["development_id"] != run["development_id"]
            || record["config_digest"] != run["config_digest"]
        {
            return Ok(json!({}));
        }
        object(&record["issued_limit"])?
    } else {
        config["execution_limit"].clone()
    };
    if issued["mandate_id"] != key
        || issued["work_item_id"] != *owner
        || assignment.is_none_or(|a| {
            a["work_item_id"] != *owner
                || a["config_digest"] != run["config_digest"]
                || a["run_limit_ref"] != run["execution_limit_ref"]
                || a["status"] != "active"
        })
    {
        return Ok(json!({}));
    }
    let live = object(&mandate["allowed_model_routes"])?;
    let mut result = json!({});
    if let Some(targets) = current["allowed_model_routes"].as_object() {
        for (provider, value) in targets {
            if value.is_string()
                && issued["allowed_model_routes"][provider] == *value
                && live[provider] == *value
            {
                result[provider] = value.clone();
            }
        }
    }
    Ok(result)
}

pub(crate) fn import_history(db: &Connection) -> Result<Vec<String>> {
    let mut mandates = BTreeMap::new();
    let mut assignments = BTreeMap::new();
    let mut grants = BTreeMap::new();
    let mut ids = BTreeSet::new();
    crate::history::retained(db, "zeek_hyper_mandates", |entry| {
        let id = entry["id"].as_str().ok_or_else(denied)?;
        mandates.insert(id.to_owned(), entry);
        Ok(())
    })?;
    for (table, records) in [
        ("zeek_hyper_assignments", &mut assignments),
        ("zeek_hyper_run_grants", &mut grants),
    ] {
        crate::history::retained(db, table, |entry| {
            let id = entry["run_id"].as_str().ok_or_else(denied)?;
            ids.insert(id.to_owned());
            if entry["status"].is_null() || entry["status"] == "active" {
                records.insert(id.to_owned(), entry);
            }
            Ok(())
        })?;
    }
    let mut q = db.prepare_cached(
        "SELECT r.id,r.turn_id,r.session_id,c.snapshot_json,r.snapshot_json
        FROM zeek_runs r JOIN zeek_config_snapshots c ON r.config_snapshot_id=c.id
        WHERE json_type(r.snapshot_json,'$.execution_limit')='object'
           OR json_type(c.snapshot_json,'$.execution_limit')='object'
           OR r.id IN (SELECT value FROM json_each(?))",
    )?;
    let mut rows = q.query([json!(ids).to_string()])?;
    let mut blocked = BTreeSet::new();
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let turn: String = row.get(1)?;
        let session: String = row.get(2)?;
        let cfg: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
        let run: Value = serde_json::from_str(&row.get::<_, String>(4)?)?;
        if run["id"] != id || run["session_id"] != session {
            return Err(denied());
        }
        let routes = allowed(
            db,
            &cfg,
            &run,
            assignments.get(&id),
            grants.get(&id),
            &mandates,
        )?;
        let location = identity(db, &session).unwrap_or_else(|_| "unresolved".into());
        // A retry on the same turn can carry an identical restriction. A
        // second distinct grant must coexist with the first, since a model
        // must satisfy every fence. Never use the insert count as evidence.
        let destinations = routes.to_string();
        let keys = params![session, turn, location, destinations];
        db.prepare_cached(
            "INSERT INTO zeek_history_route_fences(session_id,message_id,context_epoch,
             source_version,workspace_identity,destinations,require_handoff)
             SELECT l.session_id,l.message_id,l.context_epoch,coalesce(l.frozen_version,m.version),?3,?4,
               EXISTS(SELECT 1 FROM zeek_hyper_retained_reads h WHERE h.turn_id=m.turn_id)
             FROM zeek_messages m JOIN zeek_session_messages l ON l.message_id=m.id
             WHERE m.owner_session_id=?1 AND m.turn_id=?2 AND l.context_visible=1
             ON CONFLICT(session_id,message_id,destinations) DO NOTHING",
        )?.execute(keys)?;
        let (visible, sealed): (usize, usize) = db.prepare_cached(
            "SELECT count(*),count(f.message_id) FROM zeek_messages m
             JOIN zeek_session_messages l ON l.message_id=m.id
             LEFT JOIN zeek_history_route_fences f ON f.session_id=l.session_id AND f.message_id=l.message_id
               AND f.context_epoch=l.context_epoch AND f.source_version=coalesce(l.frozen_version,m.version)
               AND f.workspace_identity=?3 AND f.destinations=?4
               AND (f.require_handoff OR NOT EXISTS(SELECT 1 FROM zeek_hyper_retained_reads h WHERE h.turn_id=m.turn_id))
             WHERE m.owner_session_id=?1 AND m.turn_id=?2 AND l.context_visible=1",
        )?.query_row(keys, |r|Ok((r.get(0)?,r.get(1)?)))?;
        if sealed != visible
            || (visible == 0
                && db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_sessions WHERE id=? AND deleted_at IS NULL",
                    )?
                    .exists([session])?)
        {
            blocked.insert("unverifiable_managed_history".to_owned());
        }
    }
    Ok(blocked.into_iter().collect())
}

#[cfg(test)]
mod tests;
