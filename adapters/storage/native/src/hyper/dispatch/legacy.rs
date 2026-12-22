//! A displayed historical instruction is not a reusable mandate. Only an
//! explicit retry or confirmed replay of the current effective execution may
//! ask for a fresh, no-broader assignment. The archived receipt stays intact.
use super::*;
use crate::inference::direct::history::{issued_limit, require_route};

fn original(db: &Connection, table: &str, column: &str, key: &str) -> Result<Value> {
    let mut found = None;
    crate::history::retained(db, table, |record| {
        if record[column] == key && found.replace(record).is_some() {
            return Err(denied());
        }
        Ok(())
    })?;
    found.ok_or_else(denied)
}

fn authority(
    db: &Connection,
    req: &Call,
    run: &Value,
    cfg: &Value,
    ticket: &Ticket,
) -> Result<zeekagent_security::PermissionLevel> {
    let current = &run["execution_limit"];
    let source = field(run, "id")?;
    let adopted = cfg["execution_limit"]
        .is_null()
        .then(|| original(db, "zeek_hyper_run_grants", "run_id", source))
        .transpose()?;
    let issued = &issued_limit(cfg, run, adopted.as_ref())?;
    if let Some(record) = adopted {
        let selected = (req.operation == "resumeRun").then_some(&req.body["checkpoint_ref"]);
        crate::execution::legacy::verify_adoption(db, source, &record, selected)?;
    }
    let assign = original(db, "zeek_hyper_assignments", "run_id", source)?;
    let prior = original(
        db,
        "zeek_hyper_mandates",
        "id",
        field(current, "mandate_id")?,
    )?;
    let scopes: Value = serde_json::from_str(field(&prior, "scope_refs")?)?;
    let routes: Value = serde_json::from_str(field(&prior, "allowed_model_routes")?)?;
    let old = original(db, "zeek_hyper_work_items", "id", &ticket.task)?;
    if current["work_item_id"] != ticket.task
        || current["id"] != run["execution_limit_ref"]
        || current["source_passages_verified"] != true
        || current["development_history_only"] == true
        || issued["source_passages_verified"] != true
        || issued["development_history_only"] == true
        || ["id", "work_item_id", "mandate_id"]
            .iter()
            .any(|&k| !issued[k].is_string() || current[k] != issued[k])
        || current["mandate_revision"].as_i64().ok_or_else(denied)?
            < issued["mandate_revision"].as_i64().ok_or_else(denied)?
        || assign["mandate_revision"] != current["mandate_revision"]
        || prior["version"] != current["mandate_revision"]
        || assign["run_limit_ref"] != current["id"]
        || assign["generation"] != run["generation"]
        || assign["work_item_id"] != ticket.task
        || assign["config_digest"] != run["config_digest"]
        || assign["status"] != "active"
        || assign["control_epoch"] != ticket.detail["control_epoch"]
        || assign["settings_revision"] != ticket.detail["settings_revision"]
        || assign["input_revision"] != old["input_revision"]
        || prior["status"] != "active"
        || prior["objective_id"] != ticket.goal
        || prior["issuer_ref"] != ticket.input
        || !prior["work_item_id"].is_null() && prior["work_item_id"] != ticket.task
        || scopes[0] != ticket.input
        || old["objective_id"] != ticket.goal
        || old["session_id"] != run["session_id"]
        || old["workspace_id"] != ticket.workspace
        || old["development_id"] != run["development_id"]
        || old["intent"] != "active"
        || old["management_state"] != "managed"
        || prior["verification_strategy"] == "goal"
            && cfg["verification_policy"]["strategy"] != "goal"
    {
        return Err(conflict("unverified_historical_assignment"));
    }
    let active = current["allowed_model_routes"]
        .as_object()
        .ok_or_else(denied)?;
    if active.is_empty()
        || active.iter().any(|(k, v)| {
            !v.is_string() || issued["allowed_model_routes"][k] != *v || routes[k] != *v
        })
    {
        return Err(denied());
    }
    let mut authority = preferences::level(&prior["permission_ceiling"])?;
    for grant in [issued, current] {
        authority = authority.min(preferences::level(&grant["permission_level"])?);
        if let Some(cap) = grant.get("authorized_permission").filter(|v| !v.is_null()) {
            authority = authority.min(preferences::level(cap)?);
        }
    }
    Ok(authority)
}

pub(super) fn reissue(db: &Connection, req: &Call, run: &Value, cfg: &Value) -> Result<Assignment> {
    let source = field(run, "id")?;
    let owner = field(&run["execution_limit"], "work_item_id")?;
    let model = field(cfg, "model_ref")?;
    if !matches!(req.operation.as_str(), "resumeRun" | "retryTurn")
        || req.body["model_ref"].as_str().is_some_and(|s| s != model)
    {
        return Err(conflict("review_the_original_checkpoint"));
    }
    let mut stmt=db.prepare_cached(
       "SELECT i.id,i.version,i.objective_id,i.workspace_id,i.source_input_id,i.detail_json,
              g.control_epoch,c.version,s.execution_mode
          FROM zeek_hyper_work_items i JOIN zeek_hyper_objectives g ON g.id=i.objective_id
          JOIN zeek_hyper_config c ON c.id=1 AND c.enabled
          JOIN zeek_hyper_conversations chat ON chat.id=g.conversation_id AND chat.deleted_at IS NULL
          JOIN zeek_sessions s ON s.id=i.session_id AND s.workspace_id=i.workspace_id
          JOIN zeek_workspaces w ON w.id=i.workspace_id AND w.deleted_at IS NULL AND w.archived_at IS NULL
          JOIN zeek_hyper_instructions h ON h.run_id=i.run_id AND h.work_item_id=i.id AND h.session_id=s.id
             AND h.objective_id=g.id AND h.input_id=i.source_input_id
          JOIN zeek_hyper_inputs j ON j.id=i.source_input_id AND j.objective_id=g.id AND j.issuer_kind='user'
          JOIN zeek_messages m ON m.id=h.message_id AND m.content_digest=h.message_digest AND m.version=h.message_version
             AND m.role='user' AND m.owner_session_id=i.session_id AND m.turn_id=?3 AND m.status='completed'
             AND m.source_ids=json_array(j.id)
          WHERE i.run_id=?1 AND i.id=?2 AND i.management_state='managed' AND i.state='dispatched'
            AND i.intent='active' AND g.intent='active' AND g.review_required=0 AND g.input_revision=i.input_revision
            AND i.development_id=?4 AND j.input_revision=i.input_revision AND s.context_epoch=?5
            AND w.location_epoch=json_extract(i.detail_json,'$.location_epoch')
            AND json_extract(i.detail_json,'$.legacy')=1 AND json_extract(h.mandate_json,'$.archived')=1
            AND EXISTS(SELECT 1 FROM zeek_history_route_fences f WHERE f.session_id=i.session_id
               AND f.message_id=m.id AND f.source_version=m.version AND f.context_epoch=s.context_epoch)
            AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake WHERE workspace_id=w.id AND intake='paused')")?;
    let mut rows = stmt.query(params![
        source,
        owner,
        field(run, "turn_id")?,
        field(run, "development_id")?,
        cfg["context_epoch"].as_i64()
    ])?;
    let mut ticket = read_ticket(
        rows.next()?
            .ok_or_else(|| conflict("original_instruction_changed"))?,
    )?;
    if rows.next()?.is_some() {
        return Err(denied());
    }
    let previous = authority(db, req, run, cfg, &ticket)?;
    let binding = providers::load_binding(db, Some(&ticket.workspace), model)?;
    require_route(
        db,
        field(run, "session_id")?,
        cfg["context_epoch"].as_u64().ok_or_else(denied)?,
        &binding,
    )?;
    let (claims, lines) = passages(db, &ticket, true)?;
    let requested = &ticket.detail["requested_settings"];
    let granted = preferences::original(requested, &lines.join("\n"))?
        .min(preferences::limit(&ticket.detail)?)
        .min(previous);
    ticket.detail["permission_ceiling"] = json!(granted);
    let mut next = issue(db, &ticket, claims, granted, model)?;
    next.mandate["reissued_from"] = json!(source);
    Ok(next)
}

pub(super) fn record(
    db: &Connection,
    req: &Call,
    source: &str,
    run: &str,
    grant: &Assignment,
    replay: bool,
) -> Result<()> {
    let input = field(&grant.mandate, "input_id")?;
    let task = field(&grant.mandate, "task_id")?;
    let count = if replay {
        db.execute("INSERT INTO zeek_hyper_instructions(id,objective_id,work_item_id,input_id,session_id,run_id,
          message_id,message_version,message_digest,mandate_json,created_at)
          SELECT ?1,h.objective_id,h.work_item_id,h.input_id,h.session_id,r.id,
              m.id,m.version,m.content_digest,?2,?3
           FROM zeek_hyper_instructions h JOIN zeek_runs r ON r.id=?4 AND r.session_id=h.session_id
           JOIN zeek_messages m ON m.owner_session_id=r.session_id AND m.turn_id=r.turn_id
           WHERE h.run_id=?5 AND h.work_item_id=?6 AND h.input_id=?7 AND json_extract(h.mandate_json,'$.archived')=1
             AND m.role='user' AND m.status='completed' AND m.source_ids=json_array(?7)",
         params![new_id("instruction"),grant.mandate.to_string(),req.now,run,source,task,input])?
    } else {
        db.execute("UPDATE zeek_hyper_instructions SET run_id=?,mandate_json=? WHERE work_item_id=? AND run_id=?
          AND input_id=? AND json_extract(mandate_json,'$.archived')=1",
          params![run,grant.mandate.to_string(),task,source,input])?
    };
    if count != 1 {
        return Err(conflict("original_instruction_changed"));
    }
    Ok(())
}
