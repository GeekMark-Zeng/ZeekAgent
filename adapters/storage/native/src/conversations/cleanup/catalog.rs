//! Reclaim only unshared catalog objects. Byte deletion has its own durable
//! queue so cancellation or a crash cannot erase a still-published object.
use std::path::Path;

use crate::{Result, artifacts::blob_guard::Reclaim};
use rusqlite::{Connection, params};

use super::private::OWN;

pub(super) fn catalog(db: &Connection, job: &str) -> Result<()> {
    for sql in [
        "DELETE FROM zeek_turns WHERE session_id IN (SELECT id FROM own WHERE kind='session')",
        "DELETE FROM zeek_config_snapshots WHERE id IN (SELECT id FROM own WHERE kind='config')
            AND NOT EXISTS(SELECT 1 FROM zeek_runs WHERE config_snapshot_id=zeek_config_snapshots.id)",
        "DELETE FROM zeek_reclamation_members WHERE job_id=?1 AND kind='snapshot' AND (
            id IN (SELECT target_id FROM zeek_retention_pins WHERE target_kind='snapshot')
            OR id IN (SELECT previous_id FROM zeek_capture_links WHERE previous_id IS NOT NULL)
            OR id IN (SELECT snapshot_id FROM zeek_verification_reviews)
            OR id IN (SELECT snapshot_id FROM zeek_candidate_inputs))",
        "DELETE FROM zeek_retention_pins WHERE owner_kind='snapshot'
               AND owner_id IN (SELECT id FROM own WHERE kind='snapshot')",
        "DELETE FROM zeek_reclamation_members WHERE job_id=?1 AND kind='artifact' AND (
            id IN (SELECT target_id FROM zeek_retention_pins WHERE target_kind='artifact')
            OR id IN (SELECT artifact_id FROM zeek_context_summaries)
            OR id IN (SELECT before_artifact_id FROM zeek_file_intents WHERE before_artifact_id IS NOT NULL)
            OR id IN (SELECT after_artifact_id FROM zeek_file_intents WHERE after_artifact_id IS NOT NULL)
            OR id IN (SELECT a.id FROM zeek_artifacts a
                 WHERE json_extract(a.snapshot_json,'$.origin.snapshot_id') IS NOT NULL
                 AND json_extract(a.snapshot_json,'$.origin.snapshot_id') NOT IN
                     (SELECT id FROM own WHERE kind='snapshot')))",
        "INSERT OR IGNORE INTO zeek_reclamation_members
           SELECT ?1,'blob',json_extract(snapshot_json,'$.digest') FROM zeek_artifacts
             WHERE id IN (SELECT id FROM own WHERE kind='artifact')",
        "INSERT OR IGNORE INTO zeek_reclamation_members
           SELECT ?1,'manifest',json_extract(snapshot_json,'$.manifest.digest') FROM zeek_snapshots
             WHERE id IN (SELECT id FROM own WHERE kind='snapshot')",
        "INSERT OR IGNORE INTO zeek_reclamation_members SELECT ?1,'blob',hash FROM zeek_history_snapshot_files
             WHERE manifest_digest IN (SELECT id FROM own WHERE kind='manifest') AND hash IS NOT NULL",
        "INSERT OR IGNORE INTO zeek_reclamation_members SELECT ?1,'blob',id FROM own WHERE kind='manifest'",
    ]{
        db.execute(&(OWN.to_owned()+sql),[job])?;
    }
    // Leave no stale private receipts addressable through a repeated request.
    let replacement = serde_json::to_string(&crate::Reply::json(
        200,
        serde_json::json!({"deleted_resource":true}),
    ))?;
    db.execute(
        &(OWN.to_owned()
            + "UPDATE zeek_idempotency SET response_json=?2 WHERE method<>'DELETE' AND EXISTS(
         SELECT 1 FROM json_tree(response_json) t JOIN own ON own.id=t.value
         WHERE t.type='text' AND own.kind NOT IN ('manifest','blob'))"),
        [job, &replacement],
    )?;
    Ok(())
}

pub(super) fn delete_objects(db: &Connection, job: &str) -> Result<usize> {
    let deleted = db.execute(
        &(OWN.to_owned()
            + "DELETE FROM zeek_artifacts WHERE id IN (SELECT id FROM zeek_artifacts WHERE id IN (
            SELECT id FROM own WHERE kind='artifact') LIMIT 128)"),
        [job],
    )?;
    let snapshots = db.execute(
        &(OWN.to_owned()
            + "DELETE FROM zeek_snapshots WHERE id IN (SELECT id FROM zeek_snapshots WHERE id IN (
            SELECT id FROM own WHERE kind='snapshot') LIMIT 128)"),
        [job],
    )?;
    if deleted + snapshots > 0 {
        db.execute("UPDATE zeek_reclamations SET artifacts=artifacts+?,snapshots=snapshots+? WHERE job_id=?",
            params![deleted,snapshots,job])?;
    } else {
        db.execute(&(OWN.to_owned()+
            "DELETE FROM zeek_history_snapshot_files WHERE manifest_digest IN
             (SELECT id FROM own WHERE kind='manifest') AND NOT EXISTS(
                  SELECT 1 FROM zeek_snapshots WHERE json_extract(snapshot_json,'$.manifest.digest')=manifest_digest)"),
            [job])?;
    }
    Ok(deleted + snapshots)
}

pub(super) fn raw(db: &Connection, job: &str) -> Result<usize> {
    Ok(db.execute(
        &(OWN.to_owned()
            + "DELETE FROM zeek_history_rows WHERE (table_name,ordinal) IN (
            SELECT table_name,ordinal FROM zeek_history_owners WHERE identity IN
                (SELECT id FROM own WHERE kind NOT IN ('manifest','blob')) LIMIT 128)"),
        [job],
    )?)
}

pub(super) enum Outcome {
    Reap(Vec<Reclaim>),
    Busy,
    Done,
}

pub(super) fn claim(db: &Connection, root: &Path, job: &str) -> Result<Outcome> {
    let hashes = db
        .prepare_cached(
            "SELECT id FROM zeek_reclamation_members WHERE job_id=? AND kind='blob' LIMIT 16",
        )?
        .query_map([job], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    if hashes.is_empty() {
        return Ok(Outcome::Done);
    }
    let mut batch = vec![];
    let mut busy = false;
    let mut protected=db.prepare_cached(
        "SELECT 1 FROM zeek_artifacts WHERE json_extract(snapshot_json,'$.digest')=?1
        UNION ALL SELECT 1 FROM zeek_snapshots WHERE json_extract(snapshot_json,'$.manifest.digest')=?1
        UNION ALL SELECT 1 FROM zeek_history_snapshot_files WHERE hash=?1
        UNION ALL SELECT 1 FROM zeek_retention_pins WHERE target_kind='blob' AND target_id=?1 LIMIT 1"
    )?;
    for hash in hashes {
        if protected.exists([&hash])? {
            release(db, job, &hash, false)?;
        } else if let Some(guard) = Reclaim::reserve(root, hash)? {
            batch.push(guard);
        } else {
            busy = true;
        }
    }
    Ok(if busy && batch.is_empty() {
        Outcome::Busy
    } else {
        Outcome::Reap(batch)
    })
}

pub(super) fn release(db: &Connection, job: &str, digest: &str, deleted: bool) -> Result<()> {
    if db.execute(
        "DELETE FROM zeek_reclamation_members WHERE job_id=? AND kind='blob' AND id=?",
        [job, digest],
    )? == 1
        && deleted
    {
        db.execute(
            "UPDATE zeek_reclamations SET blobs=blobs+1 WHERE job_id=?",
            [job],
        )?;
    }
    if deleted {
        db.execute(
            "DELETE FROM zeek_history_objects WHERE path=?",
            [format!("blobs/{}", digest.trim_start_matches("sha256:"))],
        )?;
    }
    Ok(())
}
