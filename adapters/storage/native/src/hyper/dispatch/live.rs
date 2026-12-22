//! Transfer the selected private execution at a confirmed boundary. The
//! coordinator gets a mandate for its own input, never the private transcript.
//! The private configuration and all of its checkpoint digests stay unchanged.
use super::*;
use sessions::digest;

fn pending(db: &Connection, run: &str) -> Result<Option<Ticket>> {
    let mut stmt=db.prepare_cached(
       "SELECT i.id,i.version,i.objective_id,i.workspace_id,i.source_input_id,i.detail_json,
               g.control_epoch,h.version,s.execution_mode
          FROM zeek_hyper_adoptions a
          JOIN zeek_hyper_work_items i ON i.id=a.task_id AND i.objective_id=a.objective_id
          JOIN zeek_hyper_targets x ON x.id=a.resolution_id AND x.work_item_id=i.id
          JOIN zeek_hyper_objectives g ON g.id=i.objective_id AND i.input_revision=g.input_revision
          JOIN zeek_hyper_conversations c ON c.id=g.conversation_id AND c.deleted_at IS NULL
          JOIN zeek_hyper_config h ON h.id=1 AND h.enabled AND h.dispatch_enabled
          JOIN zeek_runs r ON r.id=a.run_id
          JOIN zeek_sessions s ON s.id=r.session_id AND s.workspace_id=i.workspace_id
          WHERE a.run_id=? AND a.state='selected' AND i.state='waiting_session'
            AND i.intent='active' AND i.management_state='managed' AND i.run_id IS NULL
            AND g.closure='open' AND g.intent='active' AND g.review_required=0
            AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake WHERE workspace_id=i.workspace_id AND intake='paused')
            AND NOT EXISTS(SELECT 1 FROM zeek_hyper_dependencies WHERE downstream=i.id AND evidence_json IS NULL)")?;
    let mut rows = stmt.query([run])?;
    rows.next()?.map(read_ticket).transpose()
}

pub(crate) fn requested(db: &Connection, run: &str) -> Result<bool> {
    if !db
        .prepare_cached("SELECT 1 FROM zeek_hyper_adoptions WHERE run_id=? AND state='selected'")?
        .exists([run])?
    {
        return Ok(false);
    }
    Ok(pending(db, run)?.is_some())
}

pub(crate) fn invalidate(db: &Connection, req: &Call, run: &str) -> Result<()> {
    if db.execute(
        "UPDATE zeek_hyper_adoptions SET state='released' WHERE run_id=? AND state='selected'",
        [run],
    )? == 0
    {
        return Ok(());
    }
    let mut stmt = db.prepare_cached(
        "UPDATE zeek_hyper_work_items SET state='dispatch_blocked',version=version+1,
             detail_json=json_set(detail_json,'$.dispatch_reason','adoption_source_changed')
          WHERE id IN (SELECT task_id FROM zeek_hyper_adoptions WHERE run_id=? AND state='released')
          AND state='waiting_session' AND intent<>'stopped' AND management_state='managed'
          RETURNING id,objective_id",
    )?;
    let rows = stmt
        .query_map([run], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (id, goal) in rows {
        event(
            db,
            req,
            "hyper.dispatch.changed",
            json!({"objective_id":goal,"task_id":id,
            "state":"dispatch_blocked","reason":"adoption_source_changed"}),
        )?;
        objectives::changed(db, req, &goal)?;
    }
    Ok(())
}

/// The effective execution limit may only narrow the initial configuration.
/// The exact activated grant is pinned independently from the moveable task
/// pointer, so retry or detach cannot change a past generation's authority.
pub(crate) fn restore(db: &Connection, run: &Value, config: &mut Value) -> Result<()> {
    if !config["execution_limit"].is_null() {
        return Ok(());
    }
    let raw: Option<String> = db
        .prepare_cached(
            "SELECT detail_json FROM zeek_hyper_adoptions
        WHERE run_id=? AND state='accepted' AND json_type(detail_json,'$.effective')='object'",
        )?
        .query_row([field(run, "id")?], |r| r.get(0))
        .optional()?;
    let Some(raw) = raw else {
        return if run["execution_limit"].is_null() {
            Ok(())
        } else {
            Err(denied())
        };
    };
    let detail: Value = serde_json::from_str(&raw)?;
    let effective = &detail["effective"];
    let mandate = &effective["mandate"];
    let limit = &effective["execution_limit"];
    if detail["session_id"] != run["session_id"]
        || detail["development_id"] != config["development_id"]
        || detail["workspace_id"] != config["workspace_id"]
        || effective["base"] != run["config_digest"]
        || effective["run"] != run["id"]
        || detail["digest"] != digest(effective)?
        || effective["generation"] != run["generation"]
        || limit != &run["execution_limit"]
        || mandate["workspace_id"] != config["workspace_id"]
        || mandate["id"] != limit["mandate_id"]
        || preferences::level(&limit["permission_level"])?
            > preferences::level(&config["permission_level"])?
    {
        return Err(denied());
    }
    config["execution_limit"] = limit.clone();
    config["permission_level"] = limit["permission_level"].clone();
    config["mandate"] = mandate.clone();
    Ok(())
}

pub(crate) fn begin(db: &Connection, req: &Call, lease: &execution::Lease) -> Result<Value> {
    let ticket = pending(db, &lease.run_id)?.ok_or_else(denied)?;
    let id = field(&ticket.detail, "adoption_resolution")?;
    let stamp: String = db.query_row(
        "SELECT source_version FROM zeek_hyper_adoptions WHERE task_id=? AND resolution_id=?
         AND state='selected' AND run_id=?",
        [&ticket.task, id, &lease.run_id],
        |r| r.get(0),
    )?;
    let source = adoption::checked(db, &lease.run_id, &stamp, Some(id))?;
    if !source.live
        || source.public["session_id"] != lease.session_id
        || source.public["development_id"] != lease.configuration["development_id"]
    {
        return Err(denied());
    }
    let (call, assignment) = grant(db, &ticket, &req.epoch, true)?;
    let mut config = lease.configuration.clone();
    if call.body["model_ref"] != config["model_ref"] || ticket.mode != config["execution_mode"] {
        return Err(denied());
    }
    let binding =
        providers::load_binding(db, Some(&ticket.workspace), field(&config, "model_ref")?)?;
    handoffs::check_route(db, &lease.session_id, &binding)?;
    assignment.bind(db, &lease.session_id, &mut config)?;
    if config["reasoning_effort"] != lease.configuration["reasoning_effort"] {
        return Err(denied());
    }
    let next = lease.generation.checked_add(1).ok_or_else(denied)?;
    let effective = json!({"base":lease.run["config_digest"],"run":lease.run_id,"generation":next,
        "execution_limit":config["execution_limit"],"mandate":config["mandate"]});
    if db.execute("UPDATE zeek_hyper_adoptions SET detail_json=json_set(detail_json,'$.effective',json(?),'$.digest',?)
        WHERE task_id=? AND run_id=? AND resolution_id=? AND state='selected'",
        params![effective.to_string(),digest(&effective)?,ticket.task,lease.run_id,id])?!=1{return Err(denied())}
    let msg = sessions::append_message(
        db,
        req,
        sessions::NewMessage {
            session_id: &lease.session_id,
            turn_id: Some(&lease.turn_id),
            invocation_id: None,
            attempt_id: None,
            role: "user",
            agent_name: None,
            status: "completed",
            blocks: sessions::admission::message_blocks(&call.body["input"])?,
            source_ids: vec![ticket.input.clone()],
        },
    )?;
    crate::inference::direct::history::record_input(
        db,
        &lease.session_id,
        &lease.turn_id,
        &config,
        Some(field(&msg, "id")?),
    )?;
    crate::emit(
        db,
        req,
        "message.completed",
        json!({"message_id":msg["id"],"content_digest":msg["content_digest"],
        "message_url":format!("/api/v1/messages/{}",field(&msg,"id")?)}),
        json!({"run_id":lease.run_id,"turn_id":lease.turn_id,"session_id":lease.session_id,"generation":next}),
    )?;
    record_dispatch(
        db,
        &ticket,
        req,
        &assignment,
        &lease.session_id,
        &lease.run_id,
    )?;
    Ok(config["execution_limit"].clone())
}
