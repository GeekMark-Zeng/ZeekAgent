//! The step log contains only accepted, typed messages and tool outputs for
//! reconstructing a review. Never persist provider payloads or private traces.
use crate::{Call,Error,Result,execution::{self,Lease}};
use super::{conflict,digest,evidence::{self},input_revision};
use rusqlite::{Connection,OptionalExtension,params};
use serde_json::{Value,json};
use zeekagent_verification::Role;

pub enum Resume {
    Begin(Reservation),
    Recorded(Value),
}

pub struct Reservation {
    invocation:String,
    ordinal:u64,
    key:String,
    token:String,
}

fn check(db:&Connection,req:&Call,lease:&Lease,invocation:&str)->Result<()>{
    execution::validate_lease(db,req,lease)?;
    let active=execution::get_invocation(db,invocation)?;
    let revision=execution::permission_revision(db,&lease.session_id)?;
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

pub fn reserve_step(db:&Connection,req:&Call,lease:&Lease,invocation:&str,ordinal:u64,fingerprint:&str)
    ->Result<Resume>{
    check(db,req,lease,invocation)?;
    if !fingerprint.starts_with("sha256:") || fingerprint.len()!=71{return Err(conflict())}
    let key=digest(&json!(["review-step/1",lease.run_id,lease.generation,invocation,ordinal,fingerprint]));
    let prior:Option<(String,Option<String>,Option<String>)>=db.prepare_cached(
        "SELECT fingerprint,reply_json,reply_digest FROM zeek_verification_steps WHERE invocation_id=? AND ordinal=?"
    )?.query_row(params![invocation,ordinal],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
    if let Some((expected,raw,hash))=prior {
        if expected!=key {return Err(conflict())}
        let raw=raw.ok_or_else(Error::outstanding)?;
        let reply:Value=serde_json::from_str(&raw)?;
        if digest(&reply)!=hash.ok_or_else(conflict)? {return Err(conflict())}
        return Ok(Resume::Recorded(reply))
    }
    if ordinal!=0 && !db.prepare_cached(
        "SELECT 1 FROM zeek_verification_steps WHERE invocation_id=? AND ordinal=? AND reply_json IS NOT NULL"
    )?.exists(params![invocation,ordinal-1])?{return Err(conflict())}
    db.execute(
        "INSERT INTO zeek_verification_steps(invocation_id,ordinal,fingerprint,claim_token,created_at) VALUES(?,?,?,?,?)",
        params![invocation,ordinal,key,lease.token,req.now])?;
    Ok(Resume::Begin(Reservation{invocation:invocation.into(),ordinal,key,token:lease.token.clone()}))
}

pub fn settle_step(db:&Connection,req:&Call,lease:&Lease,reservation:Reservation,reply:&Value)->Result<()>{
    let slot=reservation;
    check(db,req,lease,&slot.invocation)?;
    let answer=serde_json::to_string(reply)?;
    if slot.token!=lease.token || !reply.is_object() || answer.len()>4*1024*1024 {
        return Err(conflict())
    }
    if db.execute("UPDATE zeek_verification_steps SET reply_json=?,reply_digest=?,claim_token=NULL
        WHERE invocation_id=? AND ordinal=? AND fingerprint=? AND claim_token=? AND reply_json IS NULL",
        params![answer,digest(reply),slot.invocation,slot.ordinal,slot.key,lease.token])?!=1 {
        return Err(conflict())
    }
    Ok(())
}
