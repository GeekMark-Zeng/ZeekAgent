//! Explicit recovery is distinct from historical replay. It reclaims the
//! same execution line only when its authority, effects, development and
//! file boundary can still be verified. Terminal workers never auto-resume.
use super::{
    Action, Lease, Status, checkpoints, conflict, control, copies::review, field, queue, recovery,
    runs::Run,
};
use crate::{Call, Error, Reply, RequestKey, Result, Store, new_id};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_kernel::Outcome;
use zeekagent_models::client::Cancellation;

mod boundary;
mod files;

fn blocked(reason: &str, message: &str) -> Error {
    conflict(message).details(json!({"reason":reason}))
}

// Only this module can construct the exception to the ordinary terminal-state rule.
pub(super) struct Permit(());

fn reopen(
    db: &Connection,
    req: &Call,
    mut run: Run,
    expected: Value,
    files: Option<review::Inspection>,
) -> Result<Reply> {
    if expected != boundary::inspect(db, req, &run)? || files.is_some() != run.copy.is_some() {
        return Err(blocked(
            "continuation_boundary_changed",
            "The recovery boundary changed during inspection.",
        ));
    }
    if let Some(scan) = &files {
        scan.verify(db)?;
    }
    let actor = field(&expected["state"], "actor")?;
    if db.execute(
        "UPDATE zeek_invocations SET status='running',updated_at=?1,version=version+1,
             snapshot_json=json_set(snapshot_json,'$.status','running','$.updated_at',?1,
                '$.version',version+1,'$.summary',NULL)
         WHERE id=?2 AND run_id=?3 AND generation=?4 AND parent_id IS NULL AND status=?5
          AND json_extract(snapshot_json,'$.structured_result') IS NULL",
        params![req.now, actor, run.id, run.generation, run.status.as_str()],
    )? != 1
    {
        return Err(blocked(
            "continuation_owner_changed",
            "The saved request belongs to a different invocation.",
        ));
    }
    let signature = json!({"manifest":files.as_ref().map(|item|&item.digest),
        "effect_epoch":expected["files"]["effect_epoch"]});
    run.reopen(db, req, Permit(()))?;
    let id = run.id.clone();
    checkpoints::publish_recovery(db, req, run, expected["state"].clone(), signature)?;
    let reopened = Run::load(db, &id)?;
    queue::schedule(db, req, &reopened, "explicit")?;
    Ok(control::accepted(&reopened))
}

pub async fn continue_request(store: &Store, mut req: Call, key: RequestKey) -> Result<Reply> {
    if req.epoch.is_empty() {
        req.epoch = store.epoch().to_owned();
    }
    if req.epoch != store.epoch()
        || req.operation != "resumeRun"
        || req.body["action"] != "continue"
    {
        return Err(conflict(
            "Review the current database and continuation request.",
        ));
    }
    let prepared = store
        .read(move |db| {
            if let Some(cached) = key.saved(db)? {
                return Ok(Err(cached));
            }
            let run = Run::load(db, req.parameter("run_id").ok_or_else(Error::missing)?)?;
            let proof = if matches!(run.status, Status::Failed | Status::Cancelled) {
                let signature = boundary::inspect(db, &req, &run)?;
                let ledger = files::ledger(db, &run, &signature["files"])?;
                Some((signature, ledger))
            } else {
                None
            };
            Ok(Ok((req, key, run, proof)))
        })
        .await?;
    let (req, key, run, proof) = match prepared {
        Ok(v) => v,
        Err(cached) => return Ok(cached),
    };
    let reviewed = if let Some((signature, ledger)) = proof {
        let scan = files::inspect(store, &req, &run, &signature, ledger).await?;
        Some((signature, scan))
    } else {
        None
    };
    let id = run.id;
    store
        .write(move |db| {
            if let Some(cached) = key.saved(db)? {
                return Ok(cached);
            }
            super::transaction(db, &req)?;
            let result = if let Some((signature, scan)) = reviewed {
                reopen(db, &req, Run::load(db, &id)?, signature, scan)?
            } else {
                control::resume(db, &req)?
            };
            key.save(db, &result)?;
            Ok(result)
        })
        .await
}

fn authorizations(db: &Connection, req: &Call, lease: &Lease) -> Result<Value> {
    let run = Run::leased(db, req, lease)?;
    let current = checkpoints::confirmed(db, &run)?;
    let guard = current
        .get("terminal_boundary")
        .filter(|v| v.is_object())
        .ok_or_else(|| conflict("The recovery checkpoint was replaced."))?;
    recovery::require_boundary(db, &run, &current)?;
    if current["permission_revision"] != super::permission_revision(db, &run.session)?
        || current["epoch"] != req.epoch
        || current["verification"] != crate::verification::checkpoint(db, &run.id)?
    {
        return Err(conflict(
            "Authority or verification changed before continuation.",
        ));
    }
    boundary::managed(db, &run)?;
    run.current_authority(db)?;
    if let Some(copy) = &run.copy {
        let epoch: Option<i64> = db.query_row(
            "SELECT (SELECT effect_epoch FROM zeek_copy_snapshot_cursors WHERE working_copy_id=?)",
            [copy],
            |r| r.get(0),
        )?;
        if guard["effect_epoch"] != json!(epoch) || !guard["manifest"].is_string() {
            return Err(conflict("A workspace effect invalidated the continuation."));
        }
    } else if !guard["manifest"].is_null() {
        return Err(conflict("The original workspace is no longer available."));
    }
    Ok(guard.clone())
}

fn recheck<T>(decision: Result<T>) -> Result<Option<T>> {
    match decision {
        Ok(value) => Ok(Some(value)),
        Err(error) if error.status < 500 => Ok(None),
        Err(error) => Err(error),
    }
}

/// A queued continuation might not be claimed immediately. Recheck its
/// manifest before allowing the worker to open the saved agent or any tool.
pub async fn verify_continuation(
    store: &Store,
    owner: &Lease,
    stop: &Cancellation,
) -> Result<bool> {
    let lease = owner.clone();
    let mut req = Call::new("verifyContinuation");
    req.epoch = lease.epoch.clone();
    let mut input = Call::new("verifyContinuation");
    input.epoch = lease.epoch.clone();
    let guard = store
        .read(move |db| {
            if !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_run_checkpoints WHERE checkpoint_id=? AND run_id=?
             AND json_type(snapshot_json,'$.terminal_boundary')='object'",
                )?
                .exists(params![
                    lease.run["checkpoint_ref"]["checkpoint_id"].as_str(),
                    lease.run_id
                ])?
            {
                return Ok(None);
            }
            Ok(Some(authorizations(db, &input, &lease)))
        })
        .await?;
    let Some(decision) = guard else {
        return Ok(true);
    };
    let expected = recheck(decision)?;
    let read = if expected.is_some() && owner.working_copy_id.is_some() {
        let capture = review::Capture {
            source: review::Source::Claimed(Box::new(owner.clone())),
            id: new_id("snapshot"),
            epoch: req.epoch.clone(),
        };
        recheck(review::inspect(store, capture, stop).await)?
    } else {
        None
    };
    if stop.cancelled() {
        return Err(conflict("Continuation was interrupted."));
    }
    let lease = owner.clone();
    store.write(move|db|{
        let run=Run::leased(db,&req,&lease)?;
        let same=expected.is_some() && recheck(authorizations(db,&req,&lease))?==expected;
        let matches=match (&read,&run.copy) {
            (Some(scan),Some(_))=>expected.as_ref().is_some_and(|v|v["manifest"]==scan.digest)
               && recheck(scan.verify(db))?.is_some(),
            (None,None)=>true,
            _=>false,
        };
        if same && matches { return Ok(true); }
        recovery::close_idle(db,&req,&run,"failed")?;
        control::apply(db,&req,&lease,Action::Finish{
            outcome:Outcome::Failed,
            reason:Some("The authorization or workspace changed while continuation was queued. Review before replaying.".into())
        })?;
        Ok(false)
    }).await
}
