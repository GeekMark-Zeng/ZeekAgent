//! Bind restricted input to the original endpoint and its approved dependent
//! providers. A fork inherits only this ceiling. It cannot copy a credential,
//! open a grant, change the workspace identity or route a retired source anew.
use crate::{Error, Result, conversations::digest, hyper::handoffs, providers};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_models::Binding;

mod legacy;
pub(crate) use legacy::{import_history, issued_limit};

fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The selected model cannot read this execution history.",
    )
    .details(json!({"reason":"required_source_route_denied"}))
}

fn identity(db: &Connection, session: &str) -> Result<String> {
    let raw: String = db
        .prepare_cached(
            "SELECT json_array(s.workspace_id,w.location_epoch,w.root_identity)
       FROM zeek_sessions s JOIN zeek_workspaces w ON w.id=s.workspace_id
       WHERE s.id=? AND s.deleted_at IS NULL AND w.deleted_at IS NULL",
        )?
        .query_row([session], |row| row.get(0))
        .map_err(|_| denied())?;
    digest(&json!(raw))
}

fn routes(model: &Binding) -> Result<Value> {
    let mut targets = json!({});
    for item in std::iter::once(model).chain(model.dependencies().values()) {
        let source = item.source();
        let hash =
            providers::activation(item.definition().as_json(), source.workspace_id.as_deref());
        if !targets[&source.id].is_null() && targets[&source.id] != hash {
            return Err(denied());
        }
        targets[&source.id] = json!(hash);
    }
    Ok(targets)
}

/// Check the primary before accepting a turn. Repeat at the exact model send
/// boundary, including alternate models, child invocations and direct calls.
pub(crate) fn require_route(
    db: &Connection,
    session: &str,
    epoch: u64,
    model: &Binding,
) -> Result<()> {
    handoffs::check_route(db, session, model)?;
    let mut q = db.prepare_cached(
        "SELECT f.workspace_identity,f.destinations,f.require_handoff,
        f.source_version=coalesce(l.frozen_version,m.version) AND f.context_epoch=l.context_epoch
        FROM zeek_history_route_fences f JOIN zeek_session_messages l
          ON l.session_id=f.session_id AND l.message_id=f.message_id
        JOIN zeek_messages m ON m.id=l.message_id
        WHERE f.session_id=? AND f.context_epoch=?",
    )?;
    let mut rows = q.query(params![session, epoch])?;
    let mut checks = None;
    let mut handoff = false;
    while let Some(row) = rows.next()? {
        if !row.get::<_, bool>(3)? {
            return Err(denied());
        }
        if checks.is_none() {
            current_sources(db, session, epoch)?;
            checks = Some((identity(db, session)?, routes(model)?))
        }
        let (location, enabled) = checks.as_ref().ok_or_else(denied)?;
        let allowed: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        if row.get::<_, String>(0)? != *location
            || enabled
                .as_object()
                .ok_or_else(denied)?
                .iter()
                .any(|(k, v)| allowed[k] != *v)
        {
            return Err(denied());
        }
        handoff |= row.get::<_, bool>(2)?;
    }
    if handoff && !handoffs::has_history(db, session)? {
        return Err(denied());
    }
    Ok(())
}

/// Current moderation and retirement bind the original instruction even if
/// this conversation is a fork. Reapproval may reopen the original route but
/// does not replace any of the frozen destination fingerprints.
fn current_sources(db: &Connection, session: &str, epoch: u64) -> Result<()> {
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_history_route_fences f
         JOIN zeek_messages m ON m.id=f.message_id
         JOIN zeek_hyper_instructions h ON h.session_id=m.owner_session_id AND h.message_id=m.id
         LEFT JOIN zeek_hyper_work_items t ON t.id=h.work_item_id AND t.session_id=h.session_id
             AND t.objective_id=h.objective_id
         LEFT JOIN zeek_hyper_objectives g ON g.id=h.objective_id
         LEFT JOIN zeek_hyper_conversations c ON c.id=g.conversation_id
         WHERE f.session_id=? AND f.context_epoch=? AND
            (m.role<>'user' OR m.status<>'completed' OR m.version<>h.message_version
             OR m.content_digest<>h.message_digest OR t.id IS NULL OR g.id IS NULL OR c.id IS NULL
             OR t.management_state='source_retired' OR t.intent='stopped'
             OR (t.management_state='managed' AND
                 (g.review_required<>0 OR g.intent='stopped' OR c.deleted_at IS NOT NULL)))",
        )?
        .exists(params![session, epoch])?
    {
        return Err(denied());
    }
    Ok(())
}

/// Freeze the grant on the first input of a managed turn. An inherited
/// prefix containing any of its answers always contains this anchor.
pub(crate) fn record(db: &Connection, session: &str, turn: &str, cfg: &Value) -> Result<()> {
    record_input(db, session, turn, cfg, None)
}

/// A live transfer appends an instruction to a private turn. Only the
/// appended message and descendants are covered by that additional grant.
pub(crate) fn record_input(
    db: &Connection,
    session: &str,
    turn: &str,
    cfg: &Value,
    input: Option<&str>,
) -> Result<()> {
    let name = cfg["model_ref"].as_str().ok_or_else(denied)?;
    let selected = providers::load_binding(db, cfg["workspace_id"].as_str(), name)?;
    if cfg["model_binding_digest"] != format!("sha256:{}", hex::encode(selected.fingerprint()))
        || cfg["model_source_id"] != selected.source().id
        || cfg["model_revision"] != selected.source().version
    {
        return Err(denied());
    }
    let epoch = cfg["context_epoch"].as_u64().ok_or_else(denied)?;
    require_route(db, session, epoch, &selected)?;
    let (message, version): (String, u64) = db
        .prepare_cached(
            "SELECT m.id,m.version
        FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
        WHERE l.session_id=?1 AND m.owner_session_id=?1 AND l.context_epoch=?2
           AND m.turn_id=?3 AND m.role='user' AND m.status='completed'
           AND l.inherited_from IS NULL AND l.frozen_version IS NULL AND l.context_visible=1
           AND (?4 IS NULL OR (m.id=?4 AND ?5 IS NOT NULL AND m.source_ids=json_array(?5)))
        ORDER BY (m.source_ids=json_array(?5)) DESC,l.ordinal LIMIT 1",
        )?
        .query_row(
            params![
                session,
                epoch,
                turn,
                input,
                cfg["mandate"]["input_id"].as_str()
            ],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .map_err(|_| denied())?;
    db.execute("INSERT INTO zeek_history_route_fences(session_id,message_id,context_epoch,source_version,
       workspace_identity,destinations,require_handoff) VALUES(?,?,?,?,?,?,0) ON CONFLICT DO NOTHING",
       params![session,message,epoch,version,identity(db,session)?,routes(&selected)?.to_string()])?;
    Ok(())
}

pub(crate) fn inherit(db: &Connection, source: &str, child: &str) -> Result<()> {
    db.execute("INSERT INTO zeek_history_route_fences(session_id,message_id,context_epoch,source_version,
       workspace_identity,destinations,require_handoff)
       SELECT ?2,f.message_id,l.context_epoch,f.source_version,f.workspace_identity,f.destinations,
            f.require_handoff OR EXISTS(SELECT 1 FROM zeek_hyper_handoff_reads h WHERE h.turn_id=m.turn_id)
            OR EXISTS(SELECT 1 FROM zeek_hyper_retained_reads h WHERE h.turn_id=m.turn_id)
       FROM zeek_history_route_fences f JOIN zeek_session_messages l
         ON l.session_id=?2 AND l.inherited_from=?1 AND l.message_id=f.message_id
       JOIN zeek_messages m ON m.id=f.message_id WHERE f.session_id=?1",params![source,child])?;
    Ok(())
}
