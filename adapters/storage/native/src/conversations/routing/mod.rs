//! Route a direct auto-send before the original turn transaction. Never put
//! a classification placeholder in the conversation or infer a model decision
//! from a timeout, an unavailable source, or a busy session.
mod candidates;
mod decision;
mod scope;

use super::{admission, conflict, current, digest, nonempty, parameter, require_session};
use crate::{Call, Error, Reply, RequestKey, Result, Store, inference::direct, new_id};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    sync::{Arc, Mutex, Weak},
    time::Duration,
};
use tokio::sync::{Mutex as AsyncMutex, OwnedMutexGuard};

const CONFIDENCE: f64 = 0.20;
const LIMIT: Duration = Duration::from_secs(120);

fn changed() -> Error {
    conflict("The session, model or active task changed while classifying this request.")
        .details(json!({"phase":"task_routing","reason":"routing_changed","turn_submitted":false}))
}
fn failure(reason: &str, retryable: bool) -> Error {
    let mut result=Error::new(503,"dependency_unavailable",
        "Task routing failed. Your message has not been submitted. Check the selected model and try again.")
        .details(json!({"phase":"task_routing","reason":reason,"turn_submitted":false}));
    result.retryable = retryable;
    result
}
fn classify_error(err: Error) -> Error {
    if err.code == "operation_result_unknown" {
        return err.details(json!({"phase":"task_routing","reason":"routing_result_unknown","turn_submitted":false}));
    }
    if err.status == 412 {
        return changed();
    }
    if err.status != 503 {
        return err;
    }
    let reason = err.details["reason"]
        .as_str()
        .unwrap_or("model_response_failed");
    failure(reason, err.retryable)
}

#[derive(Default)]
pub(crate) struct Locks(Mutex<BTreeMap<String, Weak<AsyncMutex<()>>>>);

impl Locks {
    async fn acquire(&self, signature: &str) -> Result<OwnedMutexGuard<()>> {
        let gate = {
            let mut locks = self.0.lock().map_err(|_| Error::unavailable())?;
            locks.retain(|_, v| v.strong_count() != 0);
            let slot = locks.entry(signature.into()).or_default();
            if let Some(existing) = slot.upgrade() {
                existing
            } else {
                let gate = Arc::new(AsyncMutex::new(()));
                *slot = Arc::downgrade(&gate);
                gate
            }
        };
        Ok(gate.lock_owned().await)
    }
}

pub(crate) fn automatic(call: &Call) -> bool {
    call.operation == "createTurn"
        && call.body["development_action"].as_str().unwrap_or("auto") == "auto"
        && call.body["development_id"].is_null()
}

pub(super) fn visible(db: &Connection, session: &str) -> Result<bool> {
    let epoch: u64 = db.query_row(
        "SELECT context_epoch FROM zeek_sessions WHERE id=?",
        [session],
        |r| r.get(0),
    )?;
    candidates::available(db, session, epoch)
}

pub(super) fn consume(db: &Connection, req: &Call) -> Result<()> {
    scope::consume(db, req)
}

type Admission = std::result::Result<(Call, RequestKey), Reply>;
enum Plan {
    Bypass(Admission),
    Resolve(Call, RequestKey, Box<scope::Selection>, Value),
}

fn initial(
    db: &Connection,
    mut req: Call,
    key: RequestKey,
    prepare: impl FnOnce(&Connection, &mut Call) -> Result<()>,
) -> Result<Plan> {
    if let Some(previous) = key.saved(db)? {
        return Ok(Plan::Bypass(Err(previous)));
    }
    let session = parameter(&req, "session_id")?.to_owned();
    require_session(db, &session, true)?;
    admission::check_busy(db, &req, &current(db, "session", &session)?)?;
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_developments WHERE session_id=? AND
          status NOT IN ('completed','cancelled')",
        )?
        .exists([&session])?
        || !visible(db, &session)?
    {
        return Ok(Plan::Bypass(Ok((req, key))));
    }
    // Use precisely the normal workspace, attachment and execution preflight
    // before a model can see this input. It runs again after classification.
    prepare(db, &mut req)?;
    if !req.prepared["continued_assignment"].is_null() {
        return Err(changed());
    }
    let config = &req.prepared["config"];
    let model = config["model_ref"]
        .as_str()
        .ok_or_else(|| failure("routing_unavailable", true))?;
    let selected = scope::Selection::capture(db, &session, model)?;
    let material = candidates::data(db, &session, selected.epoch, &req.body)?;
    if material["candidates"]
        .as_array()
        .is_none_or(|v| v.is_empty())
    {
        return Err(changed());
    }
    Ok(Plan::Resolve(req, key, Box::new(selected), material))
}

enum Reserve {
    Start(String),
    Ready(String),
    PreviouslySubmitted(Reply),
}

fn reserve(
    db: &Connection,
    selected: &scope::Selection,
    key: &RequestKey,
    body: &str,
) -> Result<Reserve> {
    if let Some(saved) = key.saved(db)? {
        return Ok(Reserve::PreviouslySubmitted(saved));
    }
    selected.validate(db)?;
    let [method, path, secret, _] = key.recovery_parts();
    let request = digest(&json!([method, path, secret]))?;
    let state = db
        .prepare_cached(
            "SELECT id,status,capture_digest,body_digest FROM zeek_development_routes
         WHERE command_digest=? AND status<>'failed'",
        )?
        .query_row([&request], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
                r.get::<_, String>(3)?,
            ))
        })
        .optional()?;
    if let Some((id, status, stamp, prior_body)) = state {
        if prior_body != body {
            return Err(Error::new(
                409,
                "idempotency_conflict",
                "This send identity belongs to a different message.",
            ));
        }
        if status == "pending" {
            if db
                .prepare_cached(
                    "SELECT 1 FROM zeek_direct_requests WHERE route_id=? AND receipt_json IS NULL",
                )?
                .exists([&id])?
            {
                return Err(classify_error(Error::outstanding()));
            }
            // No live owner can hold this lock. A crash before any admission
            // is safely recoverable. Do not replay a response lost after send.
            if db
                .prepare_cached("SELECT 1 FROM zeek_direct_requests WHERE route_id=?")?
                .exists([&id])?
            {
                return Err(classify_error(Error::outstanding()));
            }
            db.execute(
                "DELETE FROM zeek_development_routes WHERE id=? AND status='pending'",
                [id],
            )?;
        } else if status == "ready" && stamp == selected.stamp {
            return Ok(Reserve::Ready(id));
        } else {
            return Err(changed());
        }
    }
    let ready = db
        .prepare_cached(
            "SELECT id FROM zeek_development_routes WHERE session_id=?
       AND capture_digest=? AND body_digest=? AND status='ready' ORDER BY created_at DESC LIMIT 1",
        )?
        .query_row(params![selected.session, selected.stamp, body], |r| {
            r.get::<_, String>(0)
        })
        .optional()?;
    if let Some(id) = ready {
        return Ok(Reserve::Ready(id));
    }
    let id = new_id("relationship");
    db.execute(
        "INSERT INTO zeek_development_routes(id,session_id,capture_digest,command_digest,
           body_digest,status,created_at) VALUES(?,?,?,?,?,'pending',?)",
        params![
            id,
            selected.session,
            selected.stamp,
            request,
            body,
            crate::utc_now()
        ],
    )?;
    Ok(Reserve::Start(id))
}

async fn decide(
    store: &Store,
    selected: scope::Selection,
    owner: String,
    material: Value,
    body: String,
) -> Result<String> {
    let target = selected.target();
    let outcome = tokio::time::timeout(LIMIT, decision::classify(store, &target, &owner, material))
        .await
        .unwrap_or_else(|_| Err(failure("model_timeout", true)));
    store.write(move|db|{
        match outcome{
            Err(error)=>{
                let pending=db.prepare_cached("SELECT 1 FROM zeek_direct_requests
                      WHERE route_id=? AND receipt_json IS NULL")?.exists([&owner])?;
                if !pending{
                    db.execute("UPDATE zeek_development_routes SET status='failed' WHERE id=? AND status='pending'",
                          [&owner])?;
                }
                Ok(Err(error))
            }
            Ok(decision)=>{
                (target.validate)(db,&owner)?;
                direct::verify(db,&target,&owner)?;
                let raw=scope::payload(db,&owner,&selected,&body,decision)?;
                if db.execute("UPDATE zeek_development_routes SET decision=?,status='ready'
                    WHERE id=? AND status='pending'",params![raw,owner])?!=1{return Err(changed())}
                Ok(Ok(owner))
            }
        }
    }).await?
}

pub async fn resolve(
    store: &Store,
    req: Call,
    key: RequestKey,
    prepare: impl FnOnce(&Connection, &mut Call) -> Result<()> + Send + 'static,
) -> Result<Admission> {
    if !automatic(&req) {
        return Ok(Ok((req, key)));
    }
    let id = parameter(&req, "session_id")?.to_string();
    let body = digest(&req.body)?;
    let guard = digest(&json!([id, body]))?;
    let _held = store.route_locks.acquire(&guard).await?;
    let (mut req, key, selected, data) =
        match store.read(move |db| initial(db, req, key, prepare)).await? {
            Plan::Bypass(result) => return Ok(result),
            Plan::Resolve(req, key, selected, data) => (req, key, *selected, data),
        };
    let guard = selected.clone();
    let (key, ready, body) = store
        .write(move |db| {
            let ready = reserve(db, &guard, &key, &body)?;
            Ok((key, ready, body))
        })
        .await?;
    let owner = match ready {
        Reserve::PreviouslySubmitted(reply) => return Ok(Err(reply)),
        Reserve::Ready(id) => id,
        Reserve::Start(id) => decide(store, selected, id, data, body).await?,
    };
    store
        .read(move |db| {
            if let Some(reply) = key.saved(db)? {
                return Ok(Err(reply));
            }
            scope::stage(db, &owner, &mut req)?;
            Ok(Ok((req, key)))
        })
        .await
}
