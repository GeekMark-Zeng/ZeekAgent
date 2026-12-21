//! Logical deletion fences stale clients before physical reclamation. A
//! workspace lifecycle change never removes a registered directory on disk.
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::json;

use super::{
    checked_version, configuration, conflict, current, lifecycle, nonempty, parameter, public,
};
use crate::{Call, Error, Reply, Result, execution};

pub(super) fn members(db: &Connection, id: &str) -> Result<Vec<String>> {
    Ok(db
        .prepare_cached("SELECT id FROM zeek_sessions WHERE workspace_id=? ORDER BY id")?
        .query_map([id], |r| r.get(0))?
        .collect::<rusqlite::Result<_>>()?)
}

pub(super) fn location_idle(db: &Connection, id: &str) -> Result<()> {
    if db.prepare_cached("SELECT 1 FROM zeek_workspace_job_owners WHERE workspace_id=?1
        UNION ALL SELECT 1 FROM zeek_configuration_claims WHERE scope=?1
        UNION ALL SELECT 1 FROM zeek_working_copies WHERE workspace_id=?1 AND capture_job_id IS NOT NULL
        LIMIT 1")?.exists([id])?{
        return Err(conflict("Wait until the workspace worker has settled."));
    }
    Ok(())
}

fn retire_replays(db: &Connection, ids: &[String]) -> Result<()> {
    let replacement = serde_json::to_string(&Reply::json(200, json!({"deleted_resource":true})))?;
    db.execute(
        "WITH retired AS MATERIALIZED (SELECT value FROM json_each(?1))
         UPDATE zeek_idempotency SET response_json=?2 WHERE method<>'DELETE' AND
           (EXISTS(SELECT 1 FROM retired WHERE instr(normalized_path,value)>0)
           OR EXISTS(SELECT 1 FROM json_tree(response_json) t WHERE t.type='text' AND t.value IN retired))",
        [serde_json::to_string(ids)?,replacement]
    )?;
    Ok(())
}

fn publish(db: &Connection, req: &Call, kind: &str, id: &str) -> Result<()> {
    let raw: String = db
        .prepare_cached(
            "SELECT body FROM zeek_catalog_projection WHERE kind=? AND id=? AND deleted=1",
        )?
        .query_row([kind, id], |r| r.get(0))?;
    configuration(db, req, kind, &public(kind, raw)?)
}

fn admit(db: &Connection, req: &Call, ids: &[String], workspace: Option<&str>) -> Result<()> {
    lifecycle::require_idle(db, ids, workspace, None)?;
    let scope = serde_json::to_string(ids)?;
    let pending=db.prepare_cached(
        "SELECT id,revision FROM zeek_developments WHERE session_id IN (SELECT value FROM json_each(?))
           AND status NOT IN ('completed','cancelled')"
    )?.query_map([&scope],|r|Ok((r.get::<_,String>(0)?,r.get::<_,i64>(1)?)))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (id, revision) in pending {
        let mut close = Call::new("abandonDevelopment");
        close.path.insert("development_id".into(), id);
        close.version = Some(revision);
        close.epoch = req.epoch.clone();
        close.now = req.now.clone();
        lifecycle::abandon(db, &close)?;
    }
    crate::hyper::retire_session_bindings(db, req, ids)?;
    revoke(db, req, ids, workspace)?;
    Ok(())
}

pub(super) fn workspace(db: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "workspace_id")?;
    let version = checked_version(req, &current(db, "workspace", id)?)?;
    let mut sessions = members(db, id)?;
    location_idle(db, id)?;
    admit(db, req, &sessions, Some(id))?;
    if db.execute(
        "UPDATE zeek_workspaces SET version=version+1,deleted_at=?1,archived_at=?1,updated_at=?1
        WHERE id=?2 AND version=?3 AND deleted_at IS NULL",
        params![req.now, id, version],
    )? != 1
    {
        return Err(conflict("The workspace changed before deletion."));
    }
    db.execute(
        "DELETE FROM zeek_workspace_aliases WHERE workspace_id=?",
        [id],
    )?;
    db.execute("UPDATE zeek_sessions SET version=version+1,deleted_at=coalesce(deleted_at,?1),archived_at=?1,
                  updated_at=?1 WHERE workspace_id=?2",[&req.now,id])?;
    publish(db, req, "workspace", id)?;
    for session in &sessions {
        publish(db, req, "session", session)?;
    }
    sessions.push(id.to_owned());
    retire_replays(db, &sessions)?;
    Ok(Reply::empty(204))
}

pub(super) fn session(db: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "session_id")?;
    let (version, previous): (i64, Option<String>) = db
        .prepare_cached("SELECT version,deletion_job_id FROM zeek_sessions WHERE id=?")?
        .query_row([id], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?
        .ok_or_else(Error::missing)?;
    checked_version(req, &json!({"version":version}))?;
    if let Some(previous) = previous {
        return Err(conflict("A cleanup job already owns this session.")
            .details(json!({"job_id":previous})));
    }
    let owned = [id.to_owned()];
    admit(db, req, &owned, None)?;
    let job = execution::enqueue_job(
        db,
        req,
        "session_delete",
        json!({"session_id":id}),
        "restart",
        None,
    )?;
    let reference = nonempty(&job, "job_id")?;
    if db.execute("UPDATE zeek_sessions SET version=version+1,deleted_at=coalesce(deleted_at,?1),archived_at=?1,
               updated_at=?1,deletion_job_id=?2 WHERE id=?3 AND version=?4 AND deletion_job_id IS NULL",
            params![req.now,reference,id,version])?!=1{
        return Err(conflict("The session changed before deletion."));
    }
    retire_replays(db, &owned)?;
    publish(db, req, "session", id)?;
    let location = format!("/api/v1/jobs/{reference}");
    Ok(Reply::json(202, job).location(location))
}

pub(super) fn revoke(
    db: &Connection,
    req: &Call,
    owners: &[String],
    workspace: Option<&str>,
) -> Result<()> {
    // Retain matching receipts for audit, including any user-scoped source.
    db.execute(
        "UPDATE zeek_grants SET version=version+1,
           snapshot_json=json_set(snapshot_json,'$.version',version+1,'$.updated_at',?1,'$.revoked_at',?1)
         WHERE json_extract(snapshot_json,'$.revoked_at') IS NULL AND
           ((scope='workspace' AND scope_id=?2)
           OR (scope='session' AND scope_id IN (SELECT value FROM json_each(?3))))",
         params![req.now,workspace,serde_json::to_string(owners)?]
    )?;
    Ok(())
}
