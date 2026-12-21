//! Small checkpoints in the private job journal allow a cleanup to resume
//! after any transaction. Only the matching tombstone can authorize a step.
mod catalog;
mod private;

use super::{conflict, lifecycle};
use crate::{
    Call, Error, Result, Store,
    execution::{self, JobLease},
};
use catalog::Outcome;
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::json;
use std::{
    path::Path,
    time::{Duration, Instant},
};
use zeekagent_models::client::Cancellation;

fn lock(db: &Connection, req: &Call, lease: &JobLease) -> Result<String> {
    execution::validate_job_lease(db, req, lease)?;
    let id = lease.session_id.as_deref().ok_or_else(Error::missing)?;
    if lease.kind != "session_delete"
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_sessions WHERE id=? AND deleted_at IS NOT NULL
          AND deletion_job_id=? AND purged_at IS NULL",
            )?
            .exists([id, &lease.job_id])?
    {
        return Err(conflict("This cleanup does not own the retired session."));
    }
    Ok(id.to_owned())
}

fn finish(db: &Connection, req: &Call, lease: &JobLease, session: &str) -> Result<()> {
    let receipt=db.query_row(
        "SELECT removed,shared,artifacts,snapshots,blobs,copies FROM zeek_reclamations WHERE job_id=? AND session_id=?",
        [&lease.job_id,session],|row|Ok(json!({
            "kind":"session_delete","session_id":session,"deleted_messages":row.get::<_,i64>(0)?,
            "retained_shared_messages":row.get::<_,i64>(1)?,"deleted_artifacts":row.get::<_,i64>(2)?,
            "deleted_snapshots":row.get::<_,i64>(3)?,"deleted_blobs":row.get::<_,i64>(4)?,
            "deleted_working_copies":row.get::<_,i64>(5)?
        }))
    )?;
    db.execute(
        "DELETE FROM zeek_reclamations WHERE job_id=?",
        [&lease.job_id],
    )?;
    if db.execute("UPDATE zeek_sessions SET version=version+1,updated_at=?1,purged_at=?1,
            title='',model_ref=NULL,reasoning_effort=NULL WHERE id=?2 AND deletion_job_id=?3 AND deleted_at IS NOT NULL",
            params![req.now,session,lease.job_id])?!=1{
        return Err(Error::unavailable());
    }
    db.execute("DELETE FROM zeek_catalog_versions WHERE kind='session' AND id=? AND superseded IS NOT NULL",[session])?;
    execution::complete_job(db, req, lease, "succeeded", receipt, vec![])?;
    Ok(())
}

const MESSAGES: usize = private::MESSAGE_PHASE;
const CATALOG: usize = MESSAGES + 1;
const OBJECTS: usize = CATALOG + 1;
const LEGACY: usize = OBJECTS + 1;
const BYTES: usize = LEGACY + 1;

fn step(db: &Connection, req: &Call, lease: &JobLease, directory: &Path) -> Result<Outcome> {
    let session = lock(db, req, lease)?;
    let job = &lease.job_id;
    let resume = db
        .prepare_cached("SELECT phase FROM zeek_reclamations WHERE job_id=? AND session_id=?")?
        .query_row([job, &session], |r| r.get::<_, usize>(0))
        .optional()?;
    let start = Instant::now();
    if resume.is_none() {
        lifecycle::require_idle(db, std::slice::from_ref(&session), None, Some(job))?;
        private::discover(db, job, &session)?;
    }
    let mut phase = resume.unwrap_or(0);
    let mut previous = 0;
    loop {
        let removed = match phase {
            0 => {
                private::detach(db, job)?;
                0
            }
            MESSAGES => private::messages(db, job, &session)?,
            CATALOG => {
                catalog::catalog(db, job)?;
                0
            }
            OBJECTS => catalog::delete_objects(db, job)?,
            LEGACY => catalog::raw(db, job)?,
            BYTES => {
                let work = catalog::claim(db, directory, job)?;
                if matches!(work, Outcome::Done) {
                    finish(db, req, lease, &session)?;
                }
                return Ok(work);
            }
            _ if phase < MESSAGES => private::batch(db, job, phase)?,
            _ => return Err(Error::unavailable()),
        };
        if removed == 0 {
            phase += 1;
            db.execute(
                "UPDATE zeek_reclamations SET phase=? WHERE job_id=?",
                params![phase, job],
            )?;
        }
        previous += removed;
        if previous >= 128 || start.elapsed() >= Duration::from_millis(12) {
            return Ok(Outcome::Reap(vec![]));
        }
        if phase == BYTES {
            // Commit metadata reclamation before removing even a single byte.
            return Ok(Outcome::Reap(vec![]));
        }
    }
}

pub(super) async fn execute(store: &Store, lease: &JobLease, stop: &Cancellation) -> Result<()> {
    let mut previous: Vec<(String, bool)> = vec![];
    loop {
        if stop.cancelled() {
            return Err(conflict("The session cleanup was interrupted."));
        }
        let owned = lease.clone();
        let directory = store.directory().to_owned();
        let action = store
            .write(move |db| {
                let mut req = Call::new("reclaim");
                req.epoch = owned.epoch.clone();
                if !previous.is_empty() {
                    lock(db, &req, &owned)?;
                    for (digest, deleted) in previous {
                        catalog::release(db, &owned.job_id, &digest, deleted)?;
                    }
                }
                step(db, &req, &owned, &directory)
            })
            .await?;
        previous = vec![];
        match action {
            Outcome::Reap(batch) if !batch.is_empty() => {
                let dir = store.directory().to_owned();
                previous = tokio::task::spawn_blocking(move || {
                    batch
                        .into_iter()
                        .map(|object| {
                            let removed = object.unlink(&dir)?;
                            Ok((object.digest.clone(), removed))
                        })
                        .collect::<Result<Vec<(String, bool)>>>()
                })
                .await
                .map_err(|_| Error::unavailable())??;
            }
            Outcome::Reap(_) => tokio::task::yield_now().await,
            Outcome::Busy => tokio::select! {
                _=stop.wait()=>return Err(conflict("The session cleanup was interrupted.")),
                _=tokio::time::sleep(Duration::from_millis(100))=>{}
            },
            Outcome::Done => return Ok(()),
        }
    }
}
