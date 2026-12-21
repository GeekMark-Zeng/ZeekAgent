//! Bounded SQLite transactions owned by a single writer.
#![forbid(unsafe_code)]

pub mod artifacts;
pub mod configuration;
pub mod context;
pub mod conversations;
mod cursor;
pub mod delegations;
pub mod effects;
mod error;
pub mod events;
pub mod execution;
pub mod history;
pub mod hyper;
pub mod inference;
pub mod memory;
mod profile;
pub mod providers;
pub mod settings;
pub mod verification;
pub mod workflows;

pub fn visible_run(db: &rusqlite::Connection, id: &str) -> Result<()> {
    use rusqlite::OptionalExtension;
    let session = db
        .query_row("SELECT session_id FROM zeek_runs WHERE id=?", [id], |row| {
            row.get::<_, String>(0)
        })
        .optional()?
        .ok_or_else(Error::missing)?;
    conversations::require_session(db, &session, false)
}

pub fn visible_job(db: &rusqlite::Connection, id: &str) -> Result<()> {
    use rusqlite::OptionalExtension;
    let (run,session,workspace)=db.query_row(
        "SELECT run_id,CASE WHEN kind='session_delete' THEN NULL ELSE json_extract(payload_json,'$.session_id') END,
            json_extract(payload_json,'$.workspace_id')
         FROM zeek_jobs j WHERE id=? AND (kind<>'session_delete' OR (run_id IS NULL AND EXISTS(
            SELECT 1 FROM zeek_sessions s WHERE s.id=json_extract(j.payload_json,'$.session_id')
                AND s.deleted_at IS NOT NULL AND s.deletion_job_id=j.id)))",[id],
         |r|Ok((r.get::<_,Option<String>>(0)?,r.get::<_,Option<String>>(1)?,r.get::<_,Option<String>>(2)?))
    ).optional()?.ok_or_else(Error::missing)?;
    if let Some(run) = run {
        visible_run(db, &run)?;
    }
    if let Some(session) = session {
        conversations::require_session(db, &session, false)?;
    }
    if let Some(workspace) = workspace
        && !db
            .prepare_cached("SELECT 1 FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL")?
            .exists([workspace])?
    {
        return Err(Error::missing());
    }
    Ok(())
}
mod measurements;
mod store;
mod writer;
pub use measurements::WriteSample;

pub use cursor::{seal, unseal};
pub use error::{Error, Result};
pub use events::emit;
pub use rusqlite;
pub use store::{RequestKey, Store};
pub use writer::{CommitSignal, Committed, DatabaseError, Priority, Timings, Writer};
pub use zeekagent_domain::{Call, Reply, new_id, utc_now};
