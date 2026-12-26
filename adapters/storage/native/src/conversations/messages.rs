use std::collections::HashSet;

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{
    digest, invalid, nonempty, pages::Page, parameter, require_session, versioned, workspaces::fold,
};
use crate::{Call, Error, Reply, Result, new_id};

/// Internal append request. Only the service may construct a non-user message.
pub struct NewMessage<'a> {
    pub session_id: &'a str,
    pub turn_id: Option<&'a str>,
    pub invocation_id: Option<&'a str>,
    pub attempt_id: Option<&'a str>,
    pub role: &'a str,
    pub agent_name: Option<&'a str>,
    pub status: &'a str,
    pub blocks: Vec<Value>,
    pub source_ids: Vec<String>,
}

pub fn append_message(conn: &Connection, req: &Call, entry: NewMessage<'_>) -> Result<Value> {
    super::require_transaction(conn)?;
    let session = entry.session_id;
    require_session(conn, session, false)?;
    if let Some(turn) = entry.turn_id
        && !conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM zeek_turns WHERE id=? AND session_id=?)",
            [turn, session],
            |row| row.get::<_, bool>(0),
        )?
    {
        return Err(invalid("The turn does not belong to this session."));
    }
    let blocks = Value::Array(entry.blocks);
    let checksum = digest(&blocks)?;
    let id = new_id("msg");
    let snapshot = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,
        "session_id":session,"turn_id":entry.turn_id,"invocation_id":entry.invocation_id,
        "attempt_id":entry.attempt_id,"role":entry.role,"agent_name":entry.agent_name,
        "content_blocks":blocks,"status":entry.status,"source_ids":entry.source_ids,
        "content_digest":checksum
    });
    conn.execute(
        "INSERT INTO zeek_messages(id,version,created_at,updated_at,owner_session_id,
         turn_id,invocation_id,attempt_id,role,agent_name,content_json,content_digest,status,source_ids)
         VALUES(?1,1,?2,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12)",
        params![id,req.now,session,entry.turn_id,entry.invocation_id,entry.attempt_id,entry.role,
            entry.agent_name,blocks.to_string(),checksum,entry.status,serde_json::to_string(&entry.source_ids)?]
    )?;
    // A clear affects later turns, even if an earlier provider reply or tool
    // arrives afterwards. The first user message precedes its run admission.
    conn.execute(
        "INSERT INTO zeek_session_messages(session_id,ordinal,message_id,context_epoch)
         SELECT ?1,coalesce((SELECT max(ordinal) FROM zeek_session_messages WHERE session_id=?1),0)+1,
                ?2,coalesce((SELECT json_extract(cfg.snapshot_json,'$.context_epoch')
                     FROM zeek_turns t JOIN zeek_runs r ON r.id=t.effective_run_id AND r.session_id=t.session_id
                     JOIN zeek_config_snapshots cfg ON cfg.id=r.config_snapshot_id
                     WHERE t.id=?3 AND t.session_id=?1),s.context_epoch)
         FROM zeek_sessions s WHERE s.id=?1",
        params![session,id,entry.turn_id]
    )?;
    save_version(conn, &snapshot)?;
    Ok(snapshot)
}

pub(crate) fn text(message: &Value) -> Result<String> {
    let blocks = message["content_blocks"]
        .as_array()
        .ok_or_else(Error::unavailable)?;
    Ok(blocks
        .iter()
        .filter_map(|block| block["text"].as_str())
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join("\n"))
}

pub(super) fn cjk(ch: char) -> bool {
    matches!(ch,'\u{3400}'..='\u{4dbf}'|'\u{4e00}'..='\u{9fff}')
}

pub(crate) fn tokens(value: &str) -> Vec<String> {
    let mut seen = HashSet::new();
    let mut output = Vec::new();
    let mut emit = |token: String| {
        if !token.is_empty() && seen.insert(token.clone()) {
            output.push(token);
        }
    };
    let mut word = String::new();
    let mut ideographs = Vec::new();
    for ch in fold(value).chars().chain(std::iter::once(' ')) {
        if cjk(ch) {
            emit(std::mem::take(&mut word));
            ideographs.push(ch);
        } else {
            if !ideographs.is_empty() {
                for c in &ideographs {
                    emit(c.to_string());
                }
                for pair in ideographs.windows(2) {
                    emit(pair.iter().collect());
                }
                ideographs.clear();
            }
            if ch.is_alphanumeric() {
                word.push(ch);
            } else {
                emit(std::mem::take(&mut word));
            }
        }
    }
    output
}

/// Append immutable, addressable versions. Maintenance must invalidate any
/// outstanding snapshot before collecting an unreferenced version.
pub(crate) fn save_version(conn: &Connection, snapshot: &Value) -> Result<()> {
    let terms = tokens(&text(snapshot)?);
    let search_id: i64 = conn.query_row(
        "INSERT INTO zeek_message_versions(message_id,version,snapshot_json,token_count)
         VALUES(?,?,?,?) RETURNING search_id",
        params![
            nonempty(snapshot, "id")?,
            super::version(snapshot)?,
            snapshot.to_string(),
            terms.len()
        ],
        |r| r.get(0),
    )?;
    conn.execute(
        "INSERT INTO zeek_message_search(rowid,tokens) VALUES(?,?)",
        params![search_id, terms.join(" ")],
    )?;
    super::forks::boundaries::message(conn, snapshot)?;
    Ok(())
}

// Native assignments keep the user's original text and role. Attribute the
// visible envelope only when that message version is the recorded dispatch.
// Join by the unique (session_id, message_id) key in the page query.
const DISPATCH: &str = "LEFT JOIN zeek_hyper_instructions i
    ON m.role='user' AND m.agent_name IS NULL AND m.status='completed'
    AND m.invocation_id IS NULL AND m.attempt_id IS NULL
    AND i.session_id=m.owner_session_id AND i.message_id=m.id
    AND i.message_version=v.version AND v.version=m.version AND i.message_digest=m.content_digest";

fn display(raw: &str, origin: Option<String>) -> Result<Value> {
    let mut message: Value = serde_json::from_str(raw)?;
    if let Some(input) = origin
        && message["source_ids"]
            .as_array()
            .is_some_and(|ids| matches!(ids.as_slice(), [id] if id == &input))
    {
        message["agent_name"] = json!("HyperAgent");
    }
    Ok(message)
}

pub(super) fn get(conn: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "message_id")?;
    let (raw, origin): (String, Option<String>) = conn.prepare_cached(&format!(
        "SELECT v.snapshot_json, i.input_id FROM zeek_session_messages sm
         JOIN zeek_sessions s ON s.id=sm.session_id
         LEFT JOIN zeek_workspaces w ON w.id=s.workspace_id
         JOIN zeek_messages m ON m.id=sm.message_id
         JOIN zeek_message_versions v ON m.id=v.message_id AND v.version=coalesce(sm.frozen_version,m.version)
         {DISPATCH}
         WHERE sm.message_id=? AND s.deleted_at IS NULL AND w.deleted_at IS NULL
         AND (s.workspace_id IS NULL OR w.id IS NOT NULL) ORDER BY v.version DESC LIMIT 1"
    ))?.query_row([id], |row| Ok((row.get(0)?,row.get(1)?))).optional()?.ok_or_else(Error::missing)?;
    versioned(display(&raw, origin)?)
}

pub(super) fn role(req: &Call) -> Result<Option<&str>> {
    let role = req.query.get("role").map(String::as_str);
    if let Some(value) = role
        && !matches!(
            value,
            "assistant" | "user" | "tool" | "system" | "coordinator"
        )
    {
        return Err(invalid("Invalid message role."));
    }
    Ok(role)
}

pub(super) fn list(conn: &Connection, req: &Call) -> Result<Reply> {
    let session = parameter(req, "session_id")?;
    require_session(conn, session, false)?;
    let role = role(req)?;
    let invocation = req.query.get("invocation_id");
    let page = Page::start(conn, req, json!([role, invocation]))?;
    let mut statement=conn.prepare_cached(&format!(
        "SELECT sm.ordinal,v.snapshot_json,i.input_id FROM zeek_session_messages sm
         JOIN zeek_messages m ON m.id=sm.message_id
         LEFT JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(sm.frozen_version,
            (SELECT v2.version FROM zeek_message_versions v2
             WHERE v2.message_id=sm.message_id AND v2.search_id<=?1 ORDER BY v2.search_id DESC LIMIT 1))
         {DISPATCH}
         WHERE sm.session_id=?2 AND sm.link_seq<=?3 AND sm.ordinal>?4
         AND (?5 IS NULL OR m.role=?5) AND (?6 IS NULL OR m.invocation_id=?6)
         ORDER BY sm.ordinal LIMIT ?7"
    ))?;
    let mut rows = statement.query(params![
        page.version(),
        session,
        page.membership(),
        page.ordinal()?,
        role,
        invocation,
        page.limit() + 1
    ])?;
    let mut items = Vec::<Value>::new();
    let mut last = 0;
    while let Some(row) = rows.next()? {
        if items.len() == page.limit() {
            return page.finish(conn, items, Some((last.to_string(), String::new())));
        }
        last = row.get::<_, i64>(0)?;
        let body = row
            .get::<_, Option<String>>(1)?
            .ok_or_else(|| Error::new(410, "snapshot_expired", "The list snapshot expired."))?;
        items.push(display(&body, row.get(2)?)?);
    }
    page.finish(conn, items, None)
}
