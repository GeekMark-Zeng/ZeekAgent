//! Observations describe provider requests. Projections describe future
//! input and must never overwrite an observation or become evidence.
use crate::{Call, Error, Reply, Result, conversations, emit, new_id};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
mod capture;
mod generation;
pub mod instructions;
mod manual;
use crate::inference::direct as provider;
mod selection;
mod sources;
pub(crate) use sources::frontier;
pub(crate) mod summaries;
mod window;
pub use capture::{Activity, Capture};

pub(crate) const SCHEMA: &str = include_str!("schema.sql");
pub const PROJECTED: &[&str] = &["getSessionContextWindow", "compressContext"];

pub const OPERATIONS: &[&str] = &[
    "getSessionContextWindow",
    "compressContext",
    "clearContext",
    "getSessionContext",
    "getInvocationContext",
    "listSessionContexts",
];

fn changed() -> Error {
    Error::new(
        412,
        "version_conflict",
        "The selected context or one of its sources changed.",
    )
}

pub async fn dispatch(
    store: &crate::Store,
    req: Call,
    key: Option<crate::RequestKey>,
) -> Result<Reply> {
    let session = req
        .parameter("session_id")
        .ok_or_else(Error::missing)?
        .to_string();
    match req.operation.as_str() {
        "getSessionContextWindow" => window::read(store, session).await,
        "compressContext" => {
            manual::execute(
                store,
                req,
                key.ok_or_else(|| Error::invalid("An Idempotency-Key is required."))?,
                session,
            )
            .await
        }
        _ => Err(Error::missing()),
    }
}

fn observed(db: &Connection, session: &str) -> Result<Value> {
    conversations::require_session(db, session, false)?;
    let raw: String = db
        .prepare_cached(
            "SELECT c.snapshot_json FROM zeek_contexts c JOIN zeek_sessions s
         ON c.session_id=s.id AND c.context_epoch=s.context_epoch
         WHERE s.id=? ORDER BY c.ordinal DESC LIMIT 1",
        )?
        .query_row([session], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    Ok(serde_json::from_str(&raw)?)
}

fn verify(db: &Connection, req: &Call, session: &str) -> Result<Value> {
    conversations::require_session(db, session, true)?;
    let version = req
        .version
        .ok_or_else(|| Error::invalid("Select the observed context version."))?;
    if req.body["expected_context_version"] != version {
        return Err(Error::invalid(
            "If-Match must match expected_context_version.",
        ));
    }
    let old = observed(db, session)?;
    if old["version"] != version {
        return Err(Error::new(
            412,
            "version_conflict",
            "The observed context changed.",
        ));
    }
    Ok(old)
}

pub(crate) fn clear(db: &Connection, req: &Call) -> Result<Reply> {
    if db.is_autocommit() {
        return Err(Error::unavailable());
    }
    let session = req.parameter("session_id").ok_or_else(Error::missing)?;
    let old = verify(db, req, session)?;
    let (epoch, v, active): (i64, i64, bool) = db.query_row(
        "UPDATE zeek_sessions SET context_epoch=context_epoch+1,version=version+1,
           context_revision=context_revision+1,updated_at=?
         WHERE id=? RETURNING context_epoch,context_revision,active_run_id IS NOT NULL",
        params![req.now, session],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
    )?;
    let result = json!({"source_context_id":old["id"],"effective_at":if active{"next_turn"}else{"now"},
        "context":{"id":new_id("projection"),"kind":"projection","version":v,"session_id":session,
          "created_at":req.now,"updated_at":req.now,"context_epoch":epoch,"message_ids":[],"memory_ids":[],
          "skill_names":[],"usage":{"estimated":false,"source":"unavailable"},"max_input_tokens":null,
          "estimated_input_tokens":0,"input_digest":conversations::digest(&json!([]))?,
          "diagnostics":[{"code":"cleared_projection","severity":"info",
            "message":"Future turns start with an empty conversation. Memories are retrieved separately."}]}});
    emit(
        db,
        req,
        "configuration.changed",
        json!({"resource_id":session,"resource_kind":"context_epoch",
        "version":v,"config_digest":conversations::digest(&result)?}),
        json!({"session_id":session}),
    )?;
    Ok(Reply::json(200, result))
}

fn history(db: &Connection, req: &Call, session: &str) -> Result<Reply> {
    conversations::require_session(db, session, false)?;
    let parse = |name: &str, default: i64| -> Result<i64> {
        req.query
            .get(name)
            .map(|s| {
                s.parse::<i64>()
                    .map_err(|_| Error::invalid("Invalid context range."))
            })
            .transpose()
            .map(|v| v.unwrap_or(default))
    };
    let after = parse("after_version", 0)?;
    let limit = parse("limit", 50)?;
    if after < 0 || !(1..=200).contains(&limit) {
        return Err(Error::invalid("Invalid context range."));
    }
    let mut stmt = db.prepare_cached(
        "SELECT version,snapshot_json FROM zeek_contexts
         WHERE session_id=? AND version>? ORDER BY version LIMIT ?",
    )?;
    let mut rows = stmt.query(params![session, after, limit + 1])?;
    let mut items = Vec::new();
    let mut last = after;
    let mut more = false;
    while let Some(r) = rows.next()? {
        if items.len() == limit as usize {
            more = true;
            break;
        }
        items.push(serde_json::from_str::<Value>(&r.get::<_, String>(1)?)?);
        last = r.get(0)?;
    }
    Ok(Reply::json(
        200,
        json!({"items":items,"next_version":last,"has_more":more}),
    ))
}

pub fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let record = match req.operation.as_str() {
        "clearContext" => return clear(db, req),
        "listSessionContexts" => {
            return history(
                db,
                req,
                req.parameter("session_id").ok_or_else(Error::missing)?,
            );
        }
        "getSessionContext" => {
            observed(db, req.parameter("session_id").ok_or_else(Error::missing)?)?
        }
        "getInvocationContext" => {
            let (session,raw):(String,String)=db.prepare_cached(
                "SELECT session_id,snapshot_json FROM zeek_contexts WHERE invocation_id=? ORDER BY ordinal DESC LIMIT 1"
            )?.query_row([req.parameter("invocation_id").ok_or_else(Error::missing)?],
               |r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(Error::missing)?;
            conversations::require_session(db, &session, false)?;
            serde_json::from_str(&raw)?
        }
        _ => return Err(Error::missing()),
    };
    let v = record["version"].as_i64().ok_or_else(Error::unavailable)?;
    Ok(Reply::json(200, record).version(v))
}
