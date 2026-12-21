use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{nonempty, parameter, require_session, versioned};
use crate::{Call, Error, Reply, Result, emit, new_id};

pub(super) fn enqueue(
    conn: &Connection,
    req: &Call,
    kind: &str,
    run_id: Option<&str>,
    payload: Value,
) -> Result<String> {
    let id = new_id("job");
    let snapshot = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,
        "kind":kind,"status":"queued","run_id":run_id,"attempts":0,
        "result":null,"artifact_ids":[],"approval_ids":[],"diagnostics":[]
    });
    conn.execute(
        "INSERT INTO zeek_jobs(id,version,created_at,updated_at,ordinal,kind,status,run_id,attempts,
            recovery_policy,payload_json,snapshot_json)
         SELECT ?1,1,?2,?2,coalesce(max(ordinal),0)+1,?3,'queued',?4,0,'restart',?5,?6 FROM zeek_jobs",
        params![id,req.now,kind,run_id,payload.to_string(),snapshot.to_string()]
    )?;
    let mut fact = json!({
        "job_id":id,"kind":kind,"attempts":0,"updated_at":req.now,"version":1,"status":"queued","result_url":null
    });
    if let Some(copy) = payload.get("working_copy_id") {
        fact["working_copy_id"] = copy.clone();
    }
    emit(
        conn,
        req,
        "job.status",
        fact,
        json!({
            "session_id":nonempty(&payload,"session_id")?,"job_id":id,"run_id":run_id
        }),
    )?;
    Ok(id)
}

pub(super) fn allocate_copy(
    conn: &Connection,
    req: &Call,
    session: &str,
    workspace: &str,
) -> Result<String> {
    let root: String = conn.query_row(
        "SELECT canonical_root FROM zeek_workspaces WHERE id=?",
        [workspace],
        |r| r.get(0),
    )?;
    let id = new_id("copy");
    let base = new_id("snapshot");
    let job = enqueue(
        conn,
        req,
        "working_copy",
        None,
        json!({"session_id":session,"working_copy_id":id}),
    )?;
    let copy = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,
        "workspace_id":workspace,"session_id":session,"root_path":root,"storage_mode":"workspace",
        "kind":"snapshot","base_snapshot_id":base,"initial_snapshot_id":base,
        "base_head":null,"status":"preparing","job_id":job,"captured_at":null,
        "capture_job_id":null,"diagnostics":[]
    });
    conn.execute(
        "INSERT INTO zeek_working_copies(id,version,created_at,updated_at,workspace_id,session_id,job_id,status,
            snapshot_json) VALUES(?1,1,?2,?2,?3,?4,?5,'preparing',?6)",
        params![id,req.now,workspace,session,job,copy.to_string()]
    )?;
    Ok(id)
}

pub(super) fn title(conn: &Connection, req: &Call) -> Result<Reply> {
    let session = parameter(req, "session_id")?;
    require_session(conn, session, false)?;
    let raw: String = conn
        .query_row(
            "SELECT snapshot_json FROM zeek_jobs WHERE kind='session_title'
         AND json_extract(payload_json,'$.session_id')=? ORDER BY ordinal DESC LIMIT 1",
            [session],
            |row| row.get(0),
        )
        .optional()?
        .ok_or_else(|| Error::new(404, "resource_not_found", "This session has no title job."))?;
    versioned(serde_json::from_str(&raw)?)
}

pub(super) fn copy(conn: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "copy_id")?;
    let (session,raw):(String,String)=conn.query_row(
        "SELECT c.session_id,c.snapshot_json FROM zeek_working_copies c
         JOIN zeek_sessions s ON s.id=c.session_id AND s.workspace_id=c.workspace_id AND s.working_copy_id=c.id
         WHERE c.id=?",
        [id],|r|Ok((r.get(0)?,r.get(1)?))
    ).optional()?.ok_or_else(Error::missing)?;
    require_session(conn, &session, false)?;
    versioned(serde_json::from_str(&raw)?)
}
