//! A preview commits opaque, versioned references only. A fork inherits
//! neither an in-flight operation nor its working copy or unscoped grants.
pub(crate) mod boundaries;
mod preview;
pub(super) use preview::prepare;

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{configuration, conflict, current, digest, nonempty, parameter, require_session};
use crate::{Call, Error, Reply, Result, effects, execution, new_id};

fn stale() -> Error {
    Error::new(
        412,
        "version_conflict",
        "The source session or message version changed.",
    )
}

fn pin(db: &Connection, target: &str, reference: &str, kind: &str, owner: &str) -> Result<()> {
    db.prepare_cached(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
        VALUES(?,?,?,?,'Frozen fork input') ON CONFLICT DO NOTHING",
    )?
    .execute([target, reference, kind, owner])?;
    Ok(())
}

fn pin_messages(db: &Connection, prefix: &str, kind: &str, owner: &str) -> Result<()> {
    let inserted=db.execute(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
         SELECT 'message_version',v.message_id||':'||v.version,?2,?3,'Frozen fork prefix'
         FROM json_each(?1) item JOIN zeek_message_versions v
             ON v.message_id=json_extract(item.value,'$.message_id') AND v.version=json_extract(item.value,'$.version')
         WHERE json_extract(v.snapshot_json,'$.content_digest')=json_extract(item.value,'$.digest')",
         [prefix,kind,owner])?;
    let expected: usize =
        db.query_row("SELECT json_array_length(?)", [prefix], |row| row.get(0))?;
    if inserted != expected || expected == 0 {
        return Err(conflict(
            "A required message version is no longer retained.",
        ));
    }
    Ok(())
}

pub(super) fn preview(db: &Connection, req: &Call) -> Result<Reply> {
    let session = parameter(req, "session_id")?;
    let mut payload = req.prepared.clone();
    if payload["source"] != current(db, "session", session)? {
        return Err(stale());
    }
    let id = new_id("fork_preview");
    let mut snapshot = payload["public"].take();
    snapshot["id"] = json!(id);
    snapshot["preview_id"] = json!(id);
    snapshot["created_at"] = json!(req.now);
    snapshot["updated_at"] = json!(req.now);
    snapshot["version"] = json!(1);
    snapshot["expires_at"] = json!(super::expires(
        req,
        payload["ttl"].as_i64().ok_or_else(Error::unavailable)?
    )?);
    pin_messages(db, &payload["prefix"].to_string(), "fork_preview", &id)?;
    for file in snapshot["available_snapshot_ids"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        pin(
            db,
            "snapshot",
            file.as_str().ok_or_else(Error::unavailable)?,
            "fork_preview",
            &id,
        )?;
    }
    for asset in payload["artifact_ids"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        pin(
            db,
            "artifact",
            asset.as_str().ok_or_else(Error::unavailable)?,
            "fork_preview",
            &id,
        )?;
    }
    let frozen = json!({"snapshot":digest(&snapshot)?,"payload":digest(&payload)?});
    payload["seal"] = json!(crate::seal(db, "fork-plan", &frozen)?);
    db.execute(
        "INSERT INTO zeek_fork_previews(id,source_session_id,expires_at,snapshot_json,payload_json)
          VALUES(?,?,?,?,?)",
        params![
            id,
            session,
            snapshot["expires_at"].as_str(),
            snapshot.to_string(),
            payload.to_string()
        ],
    )?;
    Ok(Reply::json(201, snapshot).version(1))
}

fn grants(db: &Connection, req: &Call, source: &Value, child: &str) -> Result<()> {
    let mut eligible=db.prepare_cached("SELECT id,snapshot_json,fingerprint FROM zeek_grants
        WHERE scope='session' AND scope_id=? AND json_extract(snapshot_json,'$.revoked_at') IS NULL")?;
    let parent = nonempty(source, "id")?;
    let mut rows = eligible.query([parent])?;
    while let Some(row) = rows.next()? {
        let prior: String = row.get(0)?;
        let mut doc: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        let fingerprint: String = row.get(2)?;
        let context = &doc["execution_context"];
        if doc["scope"] != "session"
            || doc["scope_id"] != parent
            || doc["fingerprint"] != fingerprint
            || !doc["target"]
                .as_object()
                .is_some_and(|o| o.len() == 1 && o.get("url").is_some_and(Value::is_string))
            || !context["working_copy_id"].is_null()
            || !context["environment_id"].is_null()
            || context["trusted_host_mcp"] == true
            || context["mode"] != source["execution_mode"]
            || !effects::active_grant(db, req, &prior)?
        {
            continue;
        }
        let id = new_id("grant");
        doc["id"] = json!(id);
        doc["scope_id"] = json!(child);
        doc["source_grant_id"] = json!(prior);
        doc["version"] = json!(1);
        doc["created_at"] = json!(req.now);
        doc["updated_at"] = json!(req.now);
        db.prepare_cached("INSERT INTO zeek_grants(id,version,scope,scope_id,fingerprint,source_grant_id,snapshot_json)
            VALUES(?,1,'session',?,?,?,?)")?.execute(params![id,child,fingerprint,prior,doc.to_string()])?;
    }
    Ok(())
}

fn load(db: &Connection, req: &Call, source: &str) -> Result<(Value, Value)> {
    let preview = nonempty(&req.body, "preview_id")?;
    let (public,private):(String,String)=db.prepare_cached(
        "SELECT snapshot_json,payload_json FROM zeek_fork_previews WHERE id=? AND source_session_id=?"
    )?.query_row([preview,source],|r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(Error::missing)?;
    let snapshot: Value = serde_json::from_str(&public)?;
    let mut payload: Value = serde_json::from_str(&private)?;
    super::fresh(req, &snapshot)?;
    let seal = payload
        .as_object_mut()
        .and_then(|data| data.remove("seal"))
        .ok_or_else(super::expired)?;
    let witness = crate::unseal(db, "fork-plan", seal.as_str().ok_or_else(super::expired)?)?;
    if snapshot["id"] != preview
        || witness["snapshot"] != digest(&snapshot)?
        || witness["payload"] != digest(&payload)?
        || snapshot["history_prefix_hash"] != req.body["history_prefix_hash"]
        || digest(&payload["prefix"])? != snapshot["history_prefix_hash"]
    {
        return Err(conflict("The frozen prefix digest does not match."));
    }
    if current(db, "session", source)? != payload["source"] {
        return Err(stale());
    }
    Ok((snapshot, payload))
}

pub(super) fn create(db: &Connection, req: &Call) -> Result<Reply> {
    let source = parameter(req, "session_id")?;
    require_session(db, source, true)?;
    let (snapshot, payload) = load(db, req, source)?;
    let old = &payload["source"];
    let child = new_id("session");
    let title = req.body["title"]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .map(str::to_owned)
        .unwrap_or_else(|| format!("{} (fork)", old["title"].as_str().unwrap_or_default()));
    db.execute("INSERT INTO zeek_sessions(id,version,created_at,updated_at,workspace_id,title,model_ref,
        reasoning_effort,permission_level,execution_mode,parent_session_id,context_epoch)
        SELECT ?1,1,?2,?2,workspace_id,?3,model_ref,reasoning_effort,permission_level,execution_mode,
                id,?4 FROM zeek_sessions WHERE id=?5 AND deleted_at IS NULL",
        params![child,req.now,title,payload["context_epoch"].as_i64(),source])?;
    let prefix = payload["prefix"].to_string();
    pin_messages(db, &prefix, "session", &child)?;
    db.execute(
        "INSERT INTO zeek_session_messages(session_id,ordinal,message_id,frozen_version,
            inherited_from,context_epoch,context_visible)
        SELECT ?1,json_extract(value,'$.ordinal'),json_extract(value,'$.message_id'),
             json_extract(value,'$.version'),?2,json_extract(value,'$.context_epoch'),
             json_extract(value,'$.message_id') NOT IN (SELECT value FROM json_each(?3))
          FROM json_each(?4) ORDER BY json_extract(value,'$.ordinal')",
        params![child, source, payload["excluded"].to_string(), prefix],
    )?;
    for asset in payload["artifact_ids"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        pin(
            db,
            "artifact",
            asset.as_str().ok_or_else(Error::unavailable)?,
            "session",
            &child,
        )?;
    }
    boundaries::inherit(db, source, &child, &snapshot, &req.now)?;
    crate::inference::direct::history::inherit(db, source, &child)?;
    grants(db, req, old, &child)?;
    let mut admitted = if let Some(workspace) = old["workspace_id"].as_str() {
        let (copy, job) = super::jobs::schedule_copy(db, req, &child, workspace, Some(&snapshot))?;
        db.execute(
            "UPDATE zeek_sessions SET working_copy_id=? WHERE id=?",
            [copy, child.clone()],
        )?;
        job
    } else {
        execution::enqueue_job(
            db,
            req,
            "fork",
            json!({"session_id":child,"preview_id":snapshot["id"],
            "projection_boundary":snapshot["projection_boundary"],"working_copy_id":null}),
            "restart",
            None,
        )?
    };
    pin(
        db,
        "fork_preview",
        nonempty(&snapshot, "id")?,
        "job",
        nonempty(&admitted, "job_id")?,
    )?;
    configuration(db, req, "session", &current(db, "session", &child)?)?;
    admitted["links"]["session"] = json!(format!("/api/v1/sessions/{child}"));
    let location = nonempty(&admitted["links"], "job")?.to_owned();
    Ok(Reply::json(202, admitted).location(location))
}

pub(super) fn complete(db: &Connection, req: &Call, lease: &execution::JobLease) -> Result<()> {
    execution::validate_job_lease(db, req, lease)?;
    if lease.kind != "fork" || !lease.payload["working_copy_id"].is_null() {
        return Err(Error::unavailable());
    }
    execution::complete_job(
        db,
        req,
        lease,
        "succeeded",
        json!({
            "kind":"fork","session_id":lease.session_id,"working_copy_id":null,"root_path":null,
            "projection_boundary":lease.payload["projection_boundary"]
        }),
        vec![],
    )?;
    Ok(())
}
