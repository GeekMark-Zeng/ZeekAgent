//! Bounded SQLite transactions owned by a single writer.
#![forbid(unsafe_code)]

pub mod artifacts;
pub mod configuration;
pub mod conversations;
mod cursor;
pub mod delegations;
pub mod effects;
mod error;
pub mod events;
pub mod execution;
pub mod history;
pub mod inference;
mod profile;
pub mod providers;
pub mod settings;
pub mod verification;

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
        "SELECT run_id,json_extract(payload_json,'$.session_id'),json_extract(payload_json,'$.workspace_id')
         FROM zeek_jobs WHERE id=?",[id],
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
mod store;
mod writer;

pub use cursor::{seal, unseal};
pub use error::{Error, Result};
pub use events::emit;
pub use rusqlite;
pub use store::{RequestKey, Store};
pub use writer::{CommitSignal, Committed, DatabaseError, Timings, Writer};
pub use zeekagent_domain::{Call, Reply, new_id, utc_now};
