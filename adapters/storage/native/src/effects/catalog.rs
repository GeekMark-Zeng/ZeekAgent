use super::{conflict, digest, get, ledger::check_visibility};
use crate::{
    Call, Error, Reply, Result, conversations::pages::Page, cursor::Signing, visible_job,
    visible_run,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

fn parameter<'a>(req: &'a Call, key: &str) -> Result<&'a str> {
    req.parameter(key).ok_or_else(Error::missing)
}

fn query<'a>(req: &'a Call, key: &str) -> Option<&'a str> {
    req.query.get(key).map(String::as_str)
}
fn check_scope(db: &Connection, scope: Option<&str>, id: Option<&str>) -> Result<()> {
    match (scope, id) {
        (Some("user"), Some("user"))
        | (None, None)
        | (Some("user" | "workspace" | "session"), None) => Ok(()),
        (Some("session"), Some(id)) => crate::conversations::require_session(db, id, false),
        (Some("workspace"), Some(id))
            if db
                .prepare_cached("SELECT 1 FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL")?
                .exists([id])? =>
        {
            Ok(())
        }
        _ => Err(Error::missing()),
    }
}

fn safe(db: &Connection, kind: &str, value: &Value) -> Result<()> {
    if kind == "grant" {
        check_scope(db, value["scope"].as_str(), value["scope_id"].as_str())
    } else {
        check_visibility(db, value)
    }
}

pub(super) fn current(db: &Connection, kind: &str, id: &str) -> Result<Value> {
    if kind == "operation" {
        return get(db, id);
    }
    let raw:String=db.prepare_cached(
        "SELECT body FROM zeek_catalog_versions WHERE kind=? AND id=? AND superseded IS NULL AND deleted=0"
    )?.query_row([kind,id],|r|r.get(0)).optional()?.ok_or_else(Error::missing)?;
    let row: Value = serde_json::from_str(&raw)?;
    if row["id"] != id {
        return Err(Error::unavailable());
    }
    safe(db, kind, &row)?;
    Ok(row)
}
fn response(doc: Value) -> Result<Reply> {
    let version = doc["version"].as_i64().ok_or_else(Error::unavailable)?;
    Ok(Reply::json(200, doc).version(version))
}
fn page(db: &Connection, req: &Call, kind: &str) -> Result<Reply> {
    let (owner, relation, status) = if kind == "grant" {
        let scope = query(req, "scope");
        let id = query(req, "scope_id");
        check_scope(db, scope, id)?;
        (scope, id, None)
    } else {
        let run = req.parameter("run_id").or_else(|| query(req, "run_id"));
        let job = req.parameter("job_id").or_else(|| query(req, "job_id"));
        if let Some(id) = run {
            visible_run(db, id)?;
        }
        if let Some(id) = job {
            visible_job(db, id)?;
        }
        if run.is_some() && job.is_some() {
            return Err(Error::invalid("Choose one owner for a page."));
        }
        (run, job, query(req, "status"))
    };
    let page = Page::start(db, req, json!([owner, relation, status]))?;
    let mut sql=String::from(
        "SELECT c.id,c.body FROM zeek_catalog_versions c WHERE c.kind=?1 AND c.revision<=?2
        AND (c.superseded IS NULL OR c.superseded>?2) AND c.deleted=0 AND (c.position,c.id)>(?3,?4) "
    );
    if owner.is_some() {
        sql.push_str("AND c.owner=?5 ");
    }
    if relation.is_some() {
        sql.push_str("AND c.relation=?6 ");
    }
    if status.is_some() {
        sql.push_str("AND json_extract(c.body,'$.status')=?7 ");
    }
    // Filter live owners at read time. A catalog snapshot never revives a deleted owner.
    if owner.is_none() && relation.is_none() && kind == "approval" {
        sql.push_str(
            "AND (c.owner IS NULL OR EXISTS(
            SELECT 1 FROM zeek_runs r JOIN zeek_sessions s ON s.id=r.session_id
            LEFT JOIN zeek_workspaces w ON s.workspace_id=w.id
            WHERE r.id=c.owner AND s.deleted_at IS NULL AND w.deleted_at IS NULL)) ",
        );
    }
    sql.push_str("ORDER BY c.position,c.id LIMIT ?8");
    let mut statement = db.prepare_cached(&sql)?;
    let mut source = statement.query(params![
        kind,
        page.catalog(),
        page.position,
        page.key,
        owner,
        relation,
        status,
        page.limit() + 1
    ])?;
    let mut items = Vec::new();
    let mut cursor = None;
    while let Some(row) = source.next()? {
        if items.len() == page.limit() {
            return page.finish(db, items, cursor);
        }
        let id: String = row.get(0)?;
        let item: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        if item["id"] != id {
            return Err(Error::unavailable());
        }
        safe(db, kind, &item)?;
        items.push(item);
        cursor = Some((id.clone(), id));
    }
    page.finish(db, items, None)
}

pub fn approval_page(db: &Connection, req: &Call) -> Result<Reply> {
    page(db, req, "approval")
}

fn changed() -> Error {
    conflict("Reload the unresolved operations for this run.")
}

fn unknown(db: &Connection, req: &Call) -> Result<Reply> {
    let run = parameter(req, "run_id")?;
    let session = parameter(req, "session_id")?;
    visible_run(db, run)?;
    let generation: i64 = db
        .prepare_cached("SELECT generation FROM zeek_runs WHERE session_id=? AND id=?")?
        .query_row([session, run], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    let signer = Signing::load(db)?;
    if req.operation == "getRunUnknownOperation" {
        let current = get(db, parameter(req, "operation_id")?)?;
        if current["run_id"] != run {
            return Err(Error::missing());
        }
        let number = |name| {
            query(req, name)
                .and_then(|s| s.parse::<i64>().ok())
                .filter(|n| *n > 0)
        };
        if query(req, "database_epoch") != Some(&signer.epoch)
            || current["status"] != "unknown"
            || current["generation"] != generation
            || number("generation") != Some(generation)
            || number("version") != current["version"].as_i64()
            || query(req, "action_digest") != current["action_digest"].as_str()
        {
            return Err(changed());
        }
        return response(current);
    }
    let limit = query(req, "limit")
        .unwrap_or("50")
        .parse::<usize>()
        .ok()
        .filter(|l| (1..=200).contains(l))
        .ok_or_else(|| Error::invalid("Invalid page size."))?;
    let filter = digest(&json!(["unknown", session, run, generation]))?;
    // The compact cursor fits the public 256-byte limit. The signature binds
    // the exact profile, owner and generation. New effects appear on reload.
    let after = if let Some(cursor) = query(req, "cursor") {
        if cursor.len() > 256 {
            return Err(Error::invalid("Invalid cursor."));
        }
        let claims = signer.verify(cursor, changed)?;
        if claims["u"] != filter[7..39] {
            return Err(changed());
        }
        claims["p"]
            .as_i64()
            .filter(|p| *p > 0)
            .ok_or_else(changed)?
    } else {
        0
    };
    let has_running = db
        .prepare_cached("SELECT 1 FROM zeek_operations WHERE run_id=? AND status='running'")?
        .exists([run])?;
    let mut statement=db.prepare_cached(
        "SELECT rowid,id,created_at,version,generation,json_extract(snapshot_json,'$.action_digest'),
             json_extract(snapshot_json,'$.normalized_action.tool') FROM zeek_operations
         WHERE run_id=? AND status='unknown' AND rowid>? ORDER BY rowid LIMIT ?"
    )?;
    let mut rows = statement.query(params![run, after, limit + 1])?;
    let mut items = Vec::new();
    let mut last = after;
    let mut next = None;
    while let Some(row) = rows.next()? {
        if items.len() == limit {
            next = Some(
                signer.sign(&json!({"v":1,"epoch":signer.epoch,"u":&filter[7..39],"p":last}))?,
            );
            break;
        }
        last = row.get(0)?;
        items.push(
            json!({"id":row.get::<_,String>(1)?,"created_at":row.get::<_,String>(2)?,
            "version":row.get::<_,i64>(3)?,"generation":row.get::<_,i64>(4)?,
            "action_digest":row.get::<_,String>(5)?,"tool":row.get::<_,Option<String>>(6)?}),
        );
    }
    Ok(Reply::json(
        200,
        json!({"items":items,"database_epoch":signer.epoch,
        "has_running_operations":has_running,"next_cursor":next}),
    ))
}

pub fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    match req.operation.as_str() {
        "decideApproval" => super::approvals::decide(db, req),
        "revokeGrant" => super::approvals::revoke(db, req),
        "listRunUnknownOperations" | "getRunUnknownOperation" => unknown(db, req),
        "listRunOperations" | "listJobOperations" => page(db, req, "operation"),
        "listApprovals" => approval_page(db, req),
        "listGrants" => page(db, req, "grant"),
        "listRunProcesses" => page(db, req, "process"),
        "getApproval" => response(current(db, "approval", parameter(req, "approval_id")?)?),
        "getGrant" => response(current(db, "grant", parameter(req, "grant_id")?)?),
        "getOperation" => response(current(db, "operation", parameter(req, "operation_id")?)?),
        "getProcess" => response(current(db, "process", parameter(req, "process_id")?)?),
        "stopProcess" => super::processes::stop(db, req),
        "resolveOperation" => super::resolution::resolve(db, req),
        _ => Err(Error::missing()),
    }
}
