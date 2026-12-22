//! Imported restrictions can only narrow access. Opaque legacy settings,
//! absent mandates and nonmatching revocations never create a destination.
use super::*;
use rusqlite::OptionalExtension;
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_security::PermissionLevel;
mod sources;

fn object(value: &Value) -> Result<Value> {
    match value.as_str() {
        Some(text) => Ok(serde_json::from_str(text)?),
        None => Ok(value.clone()),
    }
}

fn level(value: &Value) -> Option<PermissionLevel> {
    serde_json::from_value(value.clone()).ok()
}

fn verified(current: &Value, issued: &Value) -> bool {
    let n = |v: &Value| v.as_i64().unwrap_or(-1);
    let epoch = |v: &Value| v.get("permission_epoch").map_or(0, n);
    let permission = |v: &Value| {
        if v["authorized_permission"].is_null() {
            level(&v["permission_level"])
        } else {
            level(&v["authorized_permission"])
        }
    };
    let (Some(before), Some(ceiling), Some(selected)) = (
        permission(issued),
        permission(current),
        level(&current["permission_level"]),
    ) else {
        return false;
    };
    current["id"].is_string()
        && current["id"] == issued["id"]
        && current["work_item_id"] == issued["work_item_id"]
        && current["mandate_id"] == issued["mandate_id"]
        && current["source_passages_verified"] == true
        && issued["source_passages_verified"] == true
        && current["development_history_only"] == issued["development_history_only"]
        && n(&issued["mandate_revision"]) > 0
        && n(&current["mandate_revision"]) >= n(&issued["mandate_revision"])
        && epoch(issued) >= 0
        && epoch(current) >= epoch(issued)
        && ceiling <= before
        && selected <= ceiling
        && current["allowed_model_routes"]
            .as_object()
            .is_some_and(|routes| {
                routes.iter().all(|(key, value)| {
                    value.is_string() && issued["allowed_model_routes"][key] == *value
                })
            })
}

/// Legacy adoption never rewrites the original configuration. Either that
/// immutable configuration or a later, generation-bound receipt can be the
/// source of the ceiling, never a combination of the two.
pub(crate) fn issued_limit(config: &Value, run: &Value, grant: Option<&Value>) -> Result<Value> {
    let current = &run["execution_limit"];
    let issued = if let Some(record) = grant {
        if record["run_id"] != run["id"]
            || !config["execution_limit"].is_null()
            || record["session_id"] != run["session_id"]
            || record["development_id"] != run["development_id"]
            || record["config_digest"] != run["config_digest"]
            || !matches!((record["source_generation"].as_i64(),run["generation"].as_i64()),
                 (Some(source),Some(now)) if source>0&&source<now)
        {
            return Err(denied());
        }
        object(&record["issued_limit"])?
    } else {
        config["execution_limit"].clone()
    };
    if !verified(current, &issued) {
        return Err(denied());
    }
    Ok(issued)
}

fn allowed(
    db: &Connection,
    config: &Value,
    run: &Value,
    assignment: Option<&Value>,
    grant: Option<&Value>,
    sources: &sources::Sources,
) -> Result<Value> {
    let deny = || Ok(json!({}));
    let Some(a) = assignment else { return deny() };
    let current = &run["execution_limit"];
    if a["status"] != "active"
        || a["run_id"] != run["id"]
        || a["generation"] != run["generation"]
        || a["run_limit_ref"] != run["execution_limit_ref"]
        || a["run_limit_ref"] != current["id"]
        || a["work_item_id"] != current["work_item_id"]
        || a["config_digest"] != run["config_digest"]
        || config["development_id"] != run["development_id"]
    {
        return deny();
    }
    if issued_limit(config, run, grant).is_err() {
        return deny();
    }
    sources.authorized(db, config, run, a)
}

pub(crate) fn import_history(db: &Connection) -> Result<Vec<String>> {
    let sources = sources::Sources::load(db)?;
    let mut assignments = BTreeMap::new();
    let mut grants = BTreeMap::new();
    let mut ids = BTreeSet::new();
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
        "SELECT r.id,r.turn_id,r.session_id,c.snapshot_json,r.snapshot_json,r.generation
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
        if run["id"] != id
            || run["session_id"] != session
            || run["generation"] != row.get::<_, i64>(5)?
        {
            return Err(denied());
        }
        let location = identity(db, &session).unwrap_or_else(|_| "unresolved".into());
        if run["turn_id"] != turn {
            // Quarantine both sides of a conflicting index. Neither the
            // indexed turn nor the saved turn can inherit this assignment.
            seal_turn(db, &session, &turn, &location, "{}")?;
            if let Some(saved) = run["turn_id"].as_str() {
                seal_turn(db, &session, saved, &location, "{}")?;
            }
            blocked.insert("unverifiable_managed_history".to_owned());
            continue;
        }
        let routes = allowed(
            db,
            &cfg,
            &run,
            assignments.get(&id),
            grants.get(&id),
            &sources,
        )?;
        if !seal_turn(db, &session, &turn, &location, &routes.to_string())? {
            blocked.insert("unverifiable_managed_history".to_owned());
        }
    }
    Ok(blocked.into_iter().collect())
}

fn seal_turn(
    db: &Connection,
    session: &str,
    turn: &str,
    location: &str,
    destinations: &str,
) -> Result<bool> {
    // A retry on the same turn can carry an identical restriction. A
    // second distinct grant must coexist with the first, since a model
    // must satisfy every fence. Never use the insert count as evidence.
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
    Ok(sealed == visible
        && (visible != 0
            || !db
                .prepare_cached("SELECT 1 FROM zeek_sessions WHERE id=? AND deleted_at IS NULL")?
                .exists([session])?))
}

#[cfg(test)]
mod tests;
