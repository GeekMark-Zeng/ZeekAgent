//! The step log contains only accepted, typed messages and tool outputs for
//! reconstructing a review. Never persist provider payloads or private traces.
use super::{
    conflict, digest,
    evidence::{self},
    input_revision,
};
use crate::{
    Call, Error, Result,
    execution::{self, Lease},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_verification::Role;

pub enum Resume {
    Begin(Reservation),
    Recorded(Value),
}

pub struct Reservation {
    invocation: String,
    ordinal: u64,
    key: String,
    token: String,
}

/// Close only reviewers of the superseded input revision. An uncertain effect
/// or an in-flight attempt must still be reconciled by its original owner.
pub fn supersede(db: &Connection, req: &Call, lease: &Lease, parent: &str) -> Result<()> {
    execution::validate_lease(db, req, lease)?;
    if !db
        .prepare_cached("SELECT 1 FROM zeek_run_inputs WHERE run_id=? AND status='pending'")?
        .exists([&lease.run_id])?
    {
        return Err(conflict());
    }
    let actors=db.prepare_cached(
        "SELECT i.id FROM zeek_verification_admissions v
         JOIN zeek_invocations i ON i.id=v.invocation_id AND i.run_id=v.run_id AND i.generation=v.generation
         WHERE v.run_id=? AND v.generation=? AND v.input_revision=? AND i.parent_id=? AND i.status='running'"
    )?.query_map(params![lease.run_id,lease.generation,input_revision(db,&lease.run_id)?,parent],
        |row|row.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
    if !actors.is_empty() {
        crate::effects::ensure_settled(db, Some(&lease.run_id), None)?;
    }
    for actor in actors {
        let inv = execution::get_invocation(db, &actor)?;
        if inv["kind"] != "command_check" {
            return Err(conflict());
        }
        execution::finish_invocation(
            db,
            req,
            lease,
            &actor,
            "cancelled",
            Some("A later user input superseded this review."),
            None,
        )?;
    }
    Ok(())
}

fn check(db: &Connection, req: &Call, lease: &Lease, invocation: &str) -> Result<()> {
    execution::validate_lease(db, req, lease)?;
    let active = execution::get_invocation(db, invocation)?;
    if super::workflow::is_reviewer(&active) {
        return super::workflow::identity(db, lease, invocation).map(|_| ());
    }
    if active["agent_ref"] == crate::delegations::pipeline::REVIEWER {
        return crate::delegations::pipeline::review_identity(db, lease, invocation);
    }
    let revision = execution::permission_revision(db, &lease.session_id)?;
    if active["status"]!="running" || evidence::actor(db,lease,invocation,true)?.role==Role::Developer
        || !db.prepare_cached(
            "SELECT 1 FROM zeek_verification_admissions a JOIN zeek_verification_reviews v ON v.id=a.source_id
             WHERE a.invocation_id=?1 AND a.run_id=?2 AND a.generation=?3 AND a.input_revision=?4
              AND v.run_id=a.run_id AND v.generation=a.generation AND v.input_revision=a.input_revision
              AND v.permission_revision=?5 AND v.working_copy_id=?6
              AND NOT EXISTS (SELECT 1 FROM zeek_run_inputs WHERE run_id=?2 AND status='pending')"
        )?.exists(params![invocation,lease.run_id,lease.generation,input_revision(db,&lease.run_id)?,
            revision,lease.working_copy_id])? {
        return Err(conflict())
    }
    Ok(())
}

fn step_key(lease: &Lease, invocation: &str, ordinal: u64, fingerprint: &str) -> Result<String> {
    if !fingerprint.starts_with("sha256:") || fingerprint.len() != 71 {
        return Err(conflict());
    }
    Ok(digest(&json!([
        "review-step/1",
        lease.run_id,
        lease.generation,
        invocation,
        ordinal,
        fingerprint
    ])))
}

/// A review already started with the original inspection protocol must
/// resume at its original ordinal. This lookup never reserves a dispatch.
pub fn started_with(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    invocation: &str,
    fingerprint: &str,
) -> Result<bool> {
    check(db, req, lease, invocation)?;
    let key = step_key(lease, invocation, 0, fingerprint)?;
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_verification_steps WHERE invocation_id=? AND ordinal=0 AND fingerprint=?"
    )?.exists(params![invocation, key])?)
}

pub fn reserve_step(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    invocation: &str,
    ordinal: u64,
    fingerprint: &str,
) -> Result<Resume> {
    check(db, req, lease, invocation)?;
    let key = step_key(lease, invocation, ordinal, fingerprint)?;
    let prior:Option<(String,Option<String>,Option<String>)>=db.prepare_cached(
        "SELECT fingerprint,reply_json,reply_digest FROM zeek_verification_steps WHERE invocation_id=? AND ordinal=?"
    )?.query_row(params![invocation,ordinal],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
    if let Some((expected, raw, hash)) = prior {
        if expected != key {
            return Err(conflict());
        }
        let raw = raw.ok_or_else(Error::outstanding)?;
        let reply: Value = serde_json::from_str(&raw)?;
        if digest(&reply) != hash.ok_or_else(conflict)? {
            return Err(conflict());
        }
        return Ok(Resume::Recorded(reply));
    }
    if ordinal!=0 && !db.prepare_cached(
        "SELECT 1 FROM zeek_verification_steps WHERE invocation_id=? AND ordinal=? AND reply_json IS NOT NULL"
    )?.exists(params![invocation,ordinal-1])?{return Err(conflict())}
    db.execute(
        "INSERT INTO zeek_verification_steps(invocation_id,ordinal,fingerprint,claim_token,created_at) VALUES(?,?,?,?,?)",
        params![invocation,ordinal,key,lease.token,req.now])?;
    Ok(Resume::Begin(Reservation {
        invocation: invocation.into(),
        ordinal,
        key,
        token: lease.token.clone(),
    }))
}

pub fn settle_step(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    reservation: Reservation,
    reply: &Value,
) -> Result<()> {
    let slot = reservation;
    check(db, req, lease, &slot.invocation)?;
    let answer = serde_json::to_string(reply)?;
    if slot.token != lease.token || !reply.is_object() || answer.len() > 4 * 1024 * 1024 {
        return Err(conflict());
    }
    if db.execute("UPDATE zeek_verification_steps SET reply_json=?,reply_digest=?,claim_token=NULL
        WHERE invocation_id=? AND ordinal=? AND fingerprint=? AND claim_token=? AND reply_json IS NULL",
        params![answer,digest(reply),slot.invocation,slot.ordinal,slot.key,lease.token])?!=1 {
        return Err(conflict())
    }
    Ok(())
}
