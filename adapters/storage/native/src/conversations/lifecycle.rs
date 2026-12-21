//! Stop, deletion and workspace relocation share one transaction-local
//! inventory. A stop request is never proof that a process or effect ended.
use super::{checked_version, conflict, current, nonempty, parameter, require_session};
use crate::{Call, Error, Reply, Result, execution};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::BTreeSet;

const INVENTORY: &str = include_str!("activity.sql");

pub(super) fn inventory(
    db: &Connection,
    owners: &[String],
    workspace: Option<&str>,
    excluding: Option<&str>,
) -> Result<Vec<Value>> {
    Ok(db.prepare_cached(INVENTORY)?
        .query_map(params![serde_json::to_string(owners)?,workspace,excluding],|r|
            Ok(json!({"kind":r.get::<_,String>(0)?,"id":r.get::<_,String>(1)?,"status":r.get::<_,String>(2)?})))?
        .collect::<rusqlite::Result<_>>()?)
}

fn blocks(item: &Value) -> bool {
    item["kind"] != "agent_task" || item["status"] != "blocked"
}

pub(super) fn require_idle(
    db: &Connection,
    sessions: &[String],
    workspace: Option<&str>,
    except: Option<&str>,
) -> Result<()> {
    let mut all = inventory(db, sessions, workspace, except)?;
    all.retain(blocks);
    if !all.is_empty() {
        return Err(conflict(
            "Settle active work and reconcile uncertain effects before continuing.",
        )
        .details(json!({"blocking_resources":all})));
    }
    Ok(())
}

fn session_activity(db: &Connection, session: &str) -> Result<Value> {
    let resources = inventory(db, &[session.into()], None, None)?;
    Ok(
        json!({"session_id":session,"can_delete":!resources.iter().any(blocks),"resources":resources}),
    )
}

pub(super) fn activity(db: &Connection, req: &Call) -> Result<Reply> {
    let session = parameter(req, "session_id")?;
    require_session(db, session, false)?;
    Ok(Reply::json(200, session_activity(db, session)?))
}

pub(super) fn stop(db: &Connection, req: &Call) -> Result<Reply> {
    let session = parameter(req, "session_id")?;
    if req.body["expected_version"].as_i64() != req.version {
        return Err(Error::invalid("If-Match and expected_version must agree."));
    }
    checked_version(req, &current(db, "session", session)?)?;
    let all = inventory(db, &[session.into()], None, None)?;
    crate::configuration::request_close_session(db, req, session)?;
    crate::delegations::stop_session(db, req, session)?;
    for job in all.iter().filter(|v| v["kind"] == "job") {
        execution::stop_job(db, req, nonempty(job, "id")?)?;
    }
    for task in all.iter().filter(|v| v["kind"] == "run") {
        let id = nonempty(task, "id")?;
        let (version, generation): (i64, i64) = db
            .prepare_cached("SELECT version,generation FROM zeek_runs WHERE id=? AND session_id=?")?
            .query_row([id, session], |r| Ok((r.get(0)?, r.get(1)?)))?;
        let mut stop = Call::new("cancelRun");
        stop.epoch = req.epoch.clone();
        stop.now = req.now.clone();
        stop.version = Some(version);
        stop.path.insert("run_id".into(), id.to_owned());
        stop.body = json!({"expected_version":version,"expected_generation":generation,"reason":"Stop all work in this session."});
        execution::handle(db, &stop)?;
    }
    Ok(Reply::json(202, session_activity(db, session)?))
}

pub(super) fn tree(db: &Connection, req: &Call) -> Result<Reply> {
    let session = parameter(req, "session_id")?;
    require_session(db, session, false)?;
    let max: usize = db
        .prepare_cached(
            "SELECT json_extract(body,'$.forks.max_tree_sessions') FROM zeek_settings WHERE id=1",
        )?
        .query_row([], |r| r.get(0))?;
    let mut root = session.to_owned();
    let mut seen = BTreeSet::new();
    let mut parent=db.prepare_cached(
        "SELECT s.parent_session_id FROM zeek_sessions s JOIN zeek_sessions p ON s.parent_session_id=p.id
           WHERE s.id=? AND s.deleted_at IS NULL AND p.deleted_at IS NULL"
    )?;
    loop {
        if !seen.insert(root.clone()) || seen.len() > max {
            return Err(conflict("The session ancestry is cyclic or too large."));
        }
        let Some(next) = parent
            .query_row([&root], |r| r.get::<_, String>(0))
            .optional()?
        else {
            break;
        };
        root = next;
    }
    let mut frontier = vec![root.clone()];
    let mut sessions = vec![current(db, "session", &root)?];
    seen.clear();
    seen.insert(root.clone());
    let mut children = db.prepare_cached(
        "SELECT s.id FROM json_each(?1) p JOIN zeek_sessions s ON s.parent_session_id=p.value
         WHERE s.deleted_at IS NULL ORDER BY s.id LIMIT ?2",
    )?;
    while !frontier.is_empty() {
        let mut next = vec![];
        let values = serde_json::to_string(&frontier)?;
        for row in children.query_map(
            params![values, max.saturating_sub(sessions.len()) + 1],
            |r| r.get::<_, String>(0),
        )? {
            let id = row?;
            if sessions.len() >= max {
                return Err(Error::new(
                    413,
                    "payload_too_large",
                    "The session tree exceeds its configured limit.",
                ));
            }
            if !seen.insert(id.clone()) {
                return Err(conflict("The session tree contains a cycle."));
            }
            sessions.push(current(db, "session", &id)?);
            next.push(id);
        }
        frontier = next;
    }
    let token = super::pages::Page::start(db, req, json!([session, "tree"]))?
        .finish(db, vec![], None)?
        .body;
    Ok(Reply::json(
        200,
        json!({"root_session_id":root,"sessions":sessions,"snapshot_cursor":token["snapshot_cursor"]}),
    ))
}

pub(super) fn abandon(db: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "development_id")?;
    let (source, revision, raw): (String, i64, String) = db
        .prepare_cached(
            "SELECT session_id,revision,snapshot_json FROM zeek_developments WHERE id=?",
        )?
        .query_row([id], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
        .optional()?
        .ok_or_else(Error::missing)?;
    require_session(db, &source, false)?;
    if req.version != Some(revision) {
        return Err(Error::new(
            412,
            "version_conflict",
            "The development version changed.",
        ));
    }
    let mut development: Value = serde_json::from_str(&raw)?;
    if development["revision"] != revision
        || development["id"] != id
        || development["session_id"] != source
    {
        return Err(Error::unavailable());
    }
    if development["status"] == "cancelled" {
        return Ok(Reply::json(200, development).version(revision));
    }
    if db.prepare_cached(
        "WITH runs AS (SELECT run_id FROM zeek_development_executions WHERE development_id=?1
               UNION SELECT run_id FROM zeek_delegations WHERE development_id=?1),
              jobs AS (SELECT id FROM zeek_jobs WHERE run_id IN runs)
         SELECT 1 FROM zeek_development_executions WHERE development_id=?1 AND status IN ('active','queued')
         UNION ALL SELECT 1 FROM zeek_delegations WHERE development_id=?1
            AND (status IN ('running','cancelling','unknown') OR lease_token IS NOT NULL)
         UNION ALL SELECT 1 FROM zeek_operations WHERE (run_id IN runs OR job_id IN jobs)
            AND status IN ('running','unknown')
         UNION ALL SELECT 1 FROM zeek_processes WHERE (run_id IN runs OR job_id IN jobs)
            AND status NOT IN ('exited','failed')
         UNION ALL SELECT 1 FROM zeek_runs WHERE id IN runs AND status NOT IN ('succeeded','cancelled','failed')
         UNION ALL SELECT 1 FROM zeek_approvals WHERE (run_id IN runs OR job_id IN jobs) AND status='pending'
         LIMIT 1"
    )?.exists([id])?{
        return Err(conflict("Settle all active or uncertain effects before abandoning this development."));
    }
    let next = revision.checked_add(1).ok_or_else(Error::unavailable)?;
    development["revision"] = json!(next);
    development["active_run_id"] = Value::Null;
    development["status"] = json!("cancelled");
    development["updated_at"] = json!(req.now);
    development["completed_at"] = json!(req.now);
    if db.execute(
        "UPDATE zeek_developments SET revision=?,status='cancelled',snapshot_json=?
        WHERE id=? AND revision=?",
        params![next, development.to_string(), id, revision],
    )? != 1
    {
        return Err(conflict("The original development changed."));
    }
    Ok(Reply::json(200, development).version(next))
}
