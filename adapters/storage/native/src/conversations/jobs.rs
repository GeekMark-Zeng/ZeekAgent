use rusqlite::{Connection, OptionalExtension, params};
use serde_json::json;

use super::{nonempty, parameter, require_session, versioned};
use crate::{Call, Error, Reply, Result, execution::enqueue_job, new_id};

pub(super) fn allocate_copy(
    conn: &Connection,
    req: &Call,
    session: &str,
    workspace: &str,
) -> Result<String> {
    schedule_copy(conn, req, session, workspace, None).map(|p| p.0)
}

pub(super) fn schedule_copy(
    conn: &Connection,
    req: &Call,
    session: &str,
    workspace: &str,
    fork: Option<&serde_json::Value>,
) -> Result<(String, serde_json::Value)> {
    let root: String = conn.query_row(
        "SELECT canonical_root FROM zeek_workspaces WHERE id=?",
        [workspace],
        |r| r.get(0),
    )?;
    let id = new_id("copy");
    let base = new_id("snapshot");
    let mut payload = json!({"session_id":session,"workspace_id":workspace,"working_copy_id":id});
    if let Some(preview) = fork {
        payload["preview_id"] = preview["id"].clone();
        payload["projection_boundary"] = preview["projection_boundary"].clone();
    }
    let admission = enqueue_job(
        conn,
        req,
        if fork.is_some() {
            "fork"
        } else {
            "working_copy"
        },
        payload,
        "restart",
        None,
    )?;
    let job = nonempty(&admission, "job_id")?;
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
    Ok((id, admission))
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

pub const JOB_KINDS: &[&str] = &[
    "workspace_registration",
    "session_delete",
    "fork",
    "export",
    "share",
    "changeset",
    "workspace_export",
    "workspace_import",
    #[cfg(windows)]
    "git",
];

pub async fn run_job(
    store: &crate::Store,
    req: Call,
    lease: crate::execution::JobLease,
    stop: &zeekagent_models::client::Cancellation,
) -> Result<()> {
    if req.epoch != store.epoch()
        || lease.epoch != store.epoch()
        || !JOB_KINDS.contains(&lease.kind.as_str())
    {
        return Err(Error::unavailable());
    }
    let outcome = match lease.kind.as_str() {
        "workspace_registration" => {
            return crate::hyper::registration::execute(store, req, lease, stop).await;
        }
        #[cfg(windows)]
        "git" => super::git_jobs::execute(store, &lease, stop).await,
        "workspace_import" | "workspace_export" => {
            super::transfer::execute(store, &lease, stop).await
        }
        "session_delete" => super::cleanup::execute(store, &lease, stop).await,
        "changeset" => crate::execution::changesets::execute(store, &lease, stop).await,
        "export" => super::exports::execute(store, &lease, stop).await,
        "share" => super::exports::publish(store, &lease, stop).await,
        "fork" => {
            let work = lease.clone();
            let mut call = Call::new("completeFork");
            call.epoch = req.epoch.clone();
            store
                .write(move |db| super::forks::complete(db, &call, &work))
                .await
        }
        _ => return Err(Error::unavailable()),
    };
    let Err(error) = outcome else { return Ok(()) };
    let mut receipt = Call::new("settleConversationJob");
    receipt.epoch = req.epoch;
    let status = if stop.cancelled() || error.code == "operation_result_unknown" {
        "recovery_required"
    } else {
        "failed"
    };
    store.write(move|db|{
        crate::execution::complete_job(db,&receipt,&lease,status,serde_json::Value::Null,vec![json!({
            "code":error.code,"message":"The operation could not be completed. Review the original job.",
            "severity":"error"
        })])?;
        Ok(())
    }).await
}
