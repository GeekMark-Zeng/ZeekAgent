//! Convert a verified, explicit inactive boundary. Keep the existing run
//! identity, version the binding and publish an inert native checkpoint.
//! A completely separate request must resume, answer or decide the approval.
use super::{
    Run, authorities, digest, exchange, field, invalid, reference, retained, settle_answer,
};
use crate::{
    Call, Result,
    execution::{approvals, checkpoints, journal, permission_revision, recovery},
    new_id,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_history::{AnswerStep, Pending, Recovery};
use zeekagent_kernel::{EffectState, Status};
use zeekagent_runtime::Cursor;

fn problem(check: &str) -> crate::Error {
    invalid().details(json!({"check":check}))
}

fn settled(db: &Connection, req: &Call, step: &AnswerStep) -> Result<()> {
    let old:Option<String>=db.prepare_cached(
        "SELECT a.result_json FROM zeek_history_answers a JOIN zeek_run_inputs i ON i.id=a.input_id AND i.run_id=a.run_id
           JOIN zeek_run_questions q ON q.input_id=i.id AND q.status='answered' AND q.run_id=i.run_id
           WHERE a.run_id=? AND a.checkpoint_id=? AND a.dispatch_id=? AND i.status='applied'")?
        .query_row(params![step.source.run_id,step.source.checkpoint.checkpoint_id,step.dispatch_id],
            |r|r.get(0)).optional()?;
    match old {
        Some(raw) if serde_json::from_str::<AnswerStep>(&raw)? == *step => Ok(()),
        Some(_) => Err(invalid()),
        None => settle_answer(db, req, step),
    }
}

fn admit(db: &Connection, run: &Run, checked: &Recovery, applied: bool) -> Result<Value> {
    let expected = &checked.boundary;
    let id = &expected.checkpoint.checkpoint_id;
    let state = run.facts(db)?;
    if run.worker.is_some()
        || !run.slot
        || run.id != expected.run_id
        || run.session != expected.session_id
        || run.generation as u64 != expected.generation
        || (!applied && run.version as u64 != expected.version)
        || run.snapshot["checkpoint_ref"] != reference(run, id)
        || run.snapshot["graph_version"] != expected.graph_version
        || run.snapshot["config_digest"] != expected.config_digest
        || state.effects != EffectState::Clear
        || state.active_children
        || state.pending_input
        || state.awaiting_children
        || crate::delegations::unsettled(db, &run.id, run.generation)?
        || db
            .prepare_cached(
                "SELECT 1 FROM zeek_attempts WHERE run_id=?1 AND status='running'
             UNION ALL SELECT 1 FROM zeek_run_continuations WHERE run_id=?1
             UNION ALL SELECT 1 FROM zeek_invocations WHERE run_id=?1 AND id IS NOT ?2
                AND status NOT IN ('failed','succeeded','cancelled')
             UNION ALL SELECT 1 FROM zeek_messages WHERE turn_id=?3 AND status='streaming' LIMIT 1",
            )?
            .exists(params![run.id, checked.actor, run.turn])?
    {
        return Err(problem("not_quiescent"));
    }
    let status = match &checked.pending {
        Pending::Question {
            id, answer: None, ..
        } => {
            if !state.pending_question
                || state.pending_approval
                || !db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_run_questions WHERE id=? AND run_id=? AND generation=?
                    AND status='pending' AND input_id IS NULL",
                    )?
                    .exists(params![id, run.id, run.generation])?
            {
                return Err(problem("question_owner"));
            }
            Status::WaitingInput
        }
        Pending::Approval { id, .. } => {
            if state.pending_question || !state.pending_approval {
                return Err(problem("approval_owner"));
            }
            approvals::check(
                db,
                approvals::Owner {
                    run: Some(&run.id),
                    job: None,
                    generation: Some(run.generation),
                },
                std::slice::from_ref(id),
                true,
            )?;
            Status::WaitingApproval
        }
        _ if state.pending_question || state.pending_approval => {
            return Err(problem("pending_effects"));
        }
        Pending::Paused => Status::Paused,
        Pending::Question {
            answer: Some(_), ..
        } => Status::RecoveryRequired,
    };
    if run.status!=status||!db.prepare_cached(
        "SELECT 1 FROM zeek_history_runs WHERE run_id=? AND session_id=? AND held=1 AND held_reason=?"
    )?.exists(params![run.id,run.session,if applied{"answered"}else{"legacy_boundary"}])?{
        return Err(problem("held_owner"));
    }
    for item in &checked.completed {
        if !db.prepare_cached("SELECT 1 FROM zeek_operations WHERE id=? AND run_id=? AND logical_key=?
             AND status='succeeded' AND claim_token IS NULL AND json_extract(snapshot_json,'$.action_digest')=?")?
            .exists(params![item.operation_id,run.id,item.logical_key,item.action_digest])?{
            return Err(problem("prior_receipts"))
        }
    }
    retained(db, run, id)
}

fn bind_actor(
    db: &Connection,
    req: &Call,
    run: &Run,
    identity: Option<&str>,
) -> Result<(String, Value)> {
    let key = format!("main/{}", run.generation);
    if let Some(id) = identity {
        let mut snapshot = journal::invocation(db, run, id)?;
        if snapshot["model_ref"] != run.config["model_ref"]
            || snapshot["kind"] != "main_agent"
            || !snapshot["parent_id"].is_null()
            || !snapshot["task_id"].is_null()
            || !matches!(
                snapshot["status"].as_str(),
                Some("waiting_input" | "waiting_approval")
            )
        {
            return Err(invalid());
        }
        let version = snapshot["version"].as_u64().ok_or_else(invalid)?;
        snapshot["version"] = json!(version.checked_add(1).ok_or_else(invalid)?);
        snapshot["status"] = json!("running");
        snapshot["updated_at"] = json!(req.now);
        if db.execute("UPDATE zeek_invocations SET execution_key=?,snapshot_json=?,updated_at=?,status='running',
            version=version+1 WHERE run_id=? AND id=? AND version=? AND status IN ('waiting_input','waiting_approval')",
            params![key,snapshot.to_string(),req.now,run.id,id,version])?!=1{return Err(invalid());}
        return Ok((id.to_owned(), snapshot));
    }
    let id = new_id("invocation");
    let active = json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,"run_id":run.id,
        "parent_id":null,"kind":"main_agent","agent_ref":null,"task_id":null,"title":null,"depth":0,
        "generation":run.generation,"status":"running","model_ref":run.config["model_ref"],"summary":null,
        "structured_result":null,"artifact_ids":[],"usage":super::super::usage::empty(),"debug_capabilities":["events","context"]});
    db.execute("INSERT INTO zeek_invocations(id,version,created_at,updated_at,run_id,parent_id,ordinal,execution_key,
        generation,status,snapshot_json) SELECT ?1,1,?2,?2,?3,NULL,coalesce(max(ordinal),0)+1,?4,?5,'running',?6
        FROM zeek_invocations WHERE run_id=?3",params![id,req.now,run.id,key,run.generation,active.to_string()])?;
    Ok((id, active))
}

fn narrow_request(db: &Connection, run: &Run, req: &Call, id: &str, op: &str) -> Result<Value> {
    let mut approval = crate::conversations::current(db, "approval", id)?;
    let mut action = crate::effects::get(db, op)?;
    if approval["operation_id"] != op
        || approval["version"] != 1
        || approval["status"] != "pending"
        || action["status"] != "not_started"
        || action["run_id"] != run.id
        || !approval["expires_at"].is_null()
        || !approval["allowed_grant_scopes"]
            .as_array()
            .is_some_and(|m| m.iter().any(|v| v == "none"))
    {
        return Err(invalid());
    }
    let mut decisions = approval["allowed_decisions"]
        .as_array()
        .ok_or_else(invalid)?
        .clone();
    decisions.retain(|v| v == "reject" || v == "approve");
    if !decisions.iter().any(|v| v == "reject") {
        return Err(invalid());
    }
    approval["allowed_decisions"] = json!(decisions);
    approval["allowed_grant_scopes"] = json!(["none"]);
    approval["updated_at"] = json!(req.now);
    approval["version"] = json!(2);
    action["permission_epoch"] = json!(permission_revision(db, &run.session)?);
    if db.execute("UPDATE zeek_operations SET snapshot_json=? WHERE id=? AND status='not_started' AND claim_token IS NULL",
        params![action.to_string(),op])?!=1 ||db.execute("UPDATE zeek_approvals SET snapshot_json=?,version=2
        WHERE id=? AND version=1 AND operation_id=? AND status='pending' AND decision_json IS NULL",
        params![approval.to_string(),id,op])?!=1{return Err(invalid());}
    Ok(approval)
}

pub(crate) fn prepare(db: &Connection, req: &Call, verified: Recovery) -> Result<Value> {
    let applied = if let Pending::Question {
        answer: Some(step), ..
    } = &verified.pending
    {
        settled(db, req, step)?;
        true
    } else {
        false
    };
    let mut run = Run::load(db, &verified.boundary.run_id)?;
    let anchor = admit(db, &run, &verified, applied)?;
    let mut config = authorities::rebuild(db, req, &run, &anchor["reference"])?;
    let (actor, invocation) = bind_actor(db, req, &run, verified.actor.as_deref())?;
    let waiting = matches!(&verified.pending, Pending::Question { answer: None, .. });
    let approval = if let Pending::Approval { id, operation, .. } = &verified.pending {
        Some(narrow_request(db, &run, req, id, operation)?)
    } else {
        None
    };
    let expected = match &verified.pending {
        Pending::Approval { proposal, .. }
        | Pending::Question {
            proposal,
            answer: None,
            ..
        } => Some(proposal),
        _ => None,
    };
    let (messages, tool) = exchange::inspect(db, &run, &actor, expected)?;
    let stamp = &mut config["historical_boundary"];
    stamp["actor"] = json!(actor);
    stamp["agent_ref"] = invocation["agent_ref"].clone();
    stamp["title"] = invocation["title"].clone();
    stamp["generation"] = json!(run.generation);
    stamp["messages_digest"] = json!(digest(&messages)?);
    stamp["source_digest"] = anchor["source_digest"].clone();
    let cycles: u64 = db.query_row(
        "SELECT count(*) FROM zeek_attempts WHERE run_id=? AND kind='model'",
        [&run.id],
        |r| r.get(0),
    )?;
    let cursor = Cursor::handoff(
        &run.id,
        run.generation,
        &actor,
        cycles,
        tool.as_ref(),
        waiting,
        !verified.completed.is_empty(),
    )
    .map_err(|_| problem("invalid_cursor"))?;
    if let Some(approval) = &approval {
        let call = tool.as_ref().ok_or_else(invalid)?;
        if !stamp["allowed_tools"]
            .as_array()
            .is_some_and(|set| set.iter().any(|v| v == &call.name))
        {
            return Err(problem("tool_unavailable"));
        }
        stamp["approval_id"] = approval["id"].clone();
        stamp["action_digest"] = approval["action_digest"].clone();
        stamp["call_id"] = json!(call.call_id);
        stamp["call_digest"] = json!(digest(&json!([call.name, call.arguments]))?);
        stamp["approval_key"] = json!(cursor.tool_key());
    }
    let native_digest = digest(&config)?;
    let previous = &anchor["reference"];
    let body = &config["historical_boundary"];
    db.execute("INSERT INTO zeek_history_handoffs(run_id,checkpoint_id,invocation_id,previous_ref,source_digest,
        config_digest,journal_digest,source_messages,action_key,approval_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        params![run.id,field(previous,"checkpoint_id")?,actor,previous.to_string(),field(body,"source_digest")?,
            native_digest,recovery::watermark(db,&run)?,messages.to_string(),body["approval_key"].as_str(),
            body["approval_id"].as_str(),req.now])?;
    let config_id = new_id("config");
    db.execute(
        "INSERT INTO zeek_config_snapshots(id,digest,snapshot_json,created_at) VALUES(?,?,?,?)",
        params![config_id, native_digest, config.to_string(), req.now],
    )?;
    run.snapshot["config_digest"] = json!(native_digest);
    run.snapshot["graph_version"] = json!("zeek-native-v1");
    run.snapshot["checkpoint_ref"] = Value::Null;
    run.snapshot["checkpoint_sync"] = json!("unverified");
    if applied {
        run.status = Status::Paused;
        run.snapshot["reason"] = json!("The saved answer is available. Continue when ready.");
    }
    if db.execute("UPDATE zeek_runs SET config_snapshot_id=? WHERE id=? AND generation=? AND worker_owner IS NULL
        AND slot_session_id=session_id AND version=?",params![config_id,run.id,run.generation,run.version])?!=1
        ||db.execute("UPDATE zeek_graph_threads SET config_digest=?,graph_version='zeek-native-v1',status=?
            WHERE thread_id=? AND session_id=? AND config_digest=? AND graph_version=?",
            params![native_digest,run.status.as_str(),run.thread,run.session,field(previous,"config_digest")?,
                field(previous,"graph_version")?])?!=1
        ||db.execute("UPDATE zeek_history_runs SET held=0,held_reason='transferred' WHERE run_id=? AND held=1",
            [&run.id])?!=1{return Err(invalid());}
    run.save(db, req)?;
    let run = Run::load(db, &run.id)?;
    let state = cursor.checkpoint().map_err(|_| invalid())?;
    let result = json!({"run_id":run.id,"session_id":run.session,"status":run.status,
        "source_checkpoint_id":previous["checkpoint_id"],"generation":run.generation,
        "next":if waiting{"answer"}else if approval.is_some(){"approval"}else{"explicit_continue"}});
    checkpoints::publish(db, req, run, state)?;
    Ok(result)
}
