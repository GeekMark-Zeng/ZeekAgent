use rusqlite::{Connection, params};
use serde_json::{Value, json};

use super::{
    current,
    pages::{Page, flag},
    parameter, public, require_session,
};
use crate::{Call, Error, Reply, Result};

fn developments(conn: &Connection, req: &Call) -> Result<Reply> {
    let session = parameter(req, "session_id")?;
    require_session(conn, session, false)?;
    let mut stmt = conn.prepare_cached(
        "SELECT snapshot_json FROM zeek_developments WHERE session_id=?
         ORDER BY json_extract(snapshot_json,'$.updated_at') DESC,id DESC",
    )?;
    let mut rows = stmt.query([session])?;
    let mut items = Vec::<Value>::new();
    while let Some(row) = rows.next()? {
        items.push(serde_json::from_str(&row.get::<_, String>(0)?)?);
    }
    Ok(Reply::json(200, json!({"items":items})))
}

pub(crate) fn list(conn: &Connection, req: &Call) -> Result<Reply> {
    let mut archived = None;
    let mut deleted = false;
    let mut owner = None;
    let mut relation = None;
    let mut visible_session = None;
    let mut latest = false;
    let kind = match req.operation.as_str() {
        "listWorkspaces" | "listSessions" => {
            archived = flag(req, "archived")?;
            deleted = flag(req, "deleted")?.unwrap_or(false);
            if req.operation == "listSessions" {
                owner = req.query.get("workspace_id").map(String::as_str);
                relation = req.query.get("parent_session_id").map(String::as_str);
                "session"
            } else {
                "workspace"
            }
        }
        "listTurns" => {
            let session = parameter(req, "session_id")?;
            require_session(conn, session, false)?;
            owner = Some(session);
            latest = flag(req, "latest_only")?.unwrap_or(false);
            "turn"
        }
        "listSessionRuns" => {
            let session = parameter(req, "session_id")?;
            require_session(conn, session, false)?;
            visible_session = Some(session);
            "run"
        }
        "listTurnRuns" => {
            let turn = parameter(req, "turn_id")?;
            current(conn, "turn", turn)?;
            relation = Some(turn);
            "run"
        }
        "listSessionDevelopments" => return developments(conn, req),
        "listChangeSets" => {
            owner = Some(parameter(req, "copy_id")?);
            "changeset"
        }
        "listAttempts" | "listInvocations" | "listRunInputs" | "listRunQuestions" => {
            let run = parameter(req, "run_id")?;
            crate::visible_run(conn, run)?;
            owner = Some(run);
            match req.operation.as_str() {
                "listAttempts" => "attempt",
                "listInvocations" => "invocation",
                "listRunInputs" => "input",
                _ => "question",
            }
        }
        _ => return Err(Error::missing()),
    };
    let page = Page::start(
        conn,
        req,
        json!([archived, deleted, owner, relation, visible_session, latest]),
    )?;
    let mut sql = String::from(
        "SELECT c.position,c.id,c.body FROM zeek_catalog_versions c
         WHERE c.kind=?1 AND c.revision<=?2 AND (c.superseded IS NULL OR c.superseded>?2)
         AND c.deleted=?3 AND (?4 IS NULL OR c.archived=?4)
         AND (c.position,c.id)>(?5,?6) ",
    );
    if owner.is_some() {
        sql.push_str("AND c.owner=?7 ");
    }
    if relation.is_some() {
        sql.push_str("AND c.relation=?8 ");
    }
    if kind == "session" && !deleted {
        sql.push_str(
            "AND (c.owner IS NULL OR EXISTS(
                SELECT 1 FROM zeek_workspaces w WHERE w.id=c.owner AND w.deleted_at IS NULL)) ",
        );
    }
    if visible_session.is_some() {
        // An inherited message can expose a prior turn, but never a deleted
        // ancestor's private run record.
        sql.push_str(
            "AND c.relation IN (SELECT m.turn_id FROM zeek_session_messages sm
                JOIN zeek_messages m ON m.id=sm.message_id
                WHERE sm.session_id=?9 AND sm.link_seq<=?10)
             AND EXISTS(SELECT 1 FROM zeek_sessions s LEFT JOIN zeek_workspaces w ON w.id=s.workspace_id
                WHERE s.id=c.owner AND s.deleted_at IS NULL AND w.deleted_at IS NULL) "
        );
    }
    if latest {
        sql.push_str("ORDER BY c.position DESC,c.id DESC LIMIT ?11");
    } else {
        sql.push_str("ORDER BY c.position,c.id LIMIT ?11");
    }
    let mut stmt = conn.prepare_cached(&sql)?;
    let mut rows = stmt.query(params![
        kind,
        page.catalog(),
        deleted,
        archived,
        page.position,
        page.key,
        owner,
        relation,
        visible_session,
        page.membership(),
        if latest { 1 } else { page.limit() + 1 }
    ])?;
    let mut items = Vec::new();
    let mut after = None;
    while let Some(row) = rows.next()? {
        if items.len() == page.limit() {
            return page.finish(conn, items, after);
        }
        after = Some((row.get::<_, String>(0)?, row.get::<_, String>(1)?));
        items.push(public(kind, row.get(2)?)?);
    }
    page.finish(conn, items, None)
}
