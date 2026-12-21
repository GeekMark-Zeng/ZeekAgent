//! Admission uses the same configuration binder, copy job and effect journal
//! as direct sessions. No provider call or path probe runs under the writer.
use super::*;
use crate::{Store, configuration, conversations as sessions};
use std::sync::Arc;
use tokio::sync::watch;

const NEXT:&str="
SELECT i.id,i.version,i.objective_id,i.workspace_id,i.source_input_id,i.detail_json,
       g.control_epoch,h.version,
       coalesce(json_extract(l.body,'$.execution_mode'),'trusted_local')
FROM zeek_hyper_work_items i JOIN zeek_hyper_objectives g ON g.id=i.objective_id
JOIN zeek_hyper_conversations c ON c.id=g.conversation_id
JOIN zeek_hyper_config h ON h.id=1
JOIN zeek_workspaces w ON w.id=i.workspace_id
LEFT JOIN zeek_workspace_settings l ON l.workspace_id=w.id
WHERE h.enabled=1 AND h.dispatch_enabled=1 AND c.deleted_at IS NULL AND g.review_required=0
  AND i.state='ready' AND i.session_id IS NULL AND i.run_id IS NULL
  AND i.management_state='managed' AND i.intent='active' AND g.intent='active' AND g.closure='open'
  AND w.archived_at IS NULL AND w.deleted_at IS NULL
  AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake WHERE workspace_id=w.id AND intake='paused')
  AND NOT EXISTS(SELECT 1 FROM zeek_hyper_dependencies WHERE downstream=i.id AND evidence_json IS NULL)
  AND NOT EXISTS(SELECT 1 FROM zeek_sessions s WHERE s.workspace_id=w.id AND s.active_run_id IS NOT NULL)
  AND NOT EXISTS(SELECT 1 FROM zeek_hyper_work_items peer JOIN zeek_runs r ON r.id=peer.run_id
      WHERE peer.workspace_id=w.id AND r.status NOT IN('succeeded','failed','cancelled'))
ORDER BY CASE WHEN i.priority='urgent' THEN 0 ELSE 1 END,
   coalesce((SELECT max(d.ordinal) FROM zeek_hyper_instructions d WHERE d.objective_id=i.objective_id),0),
   i.ready_since,i.ordinal LIMIT 1";

#[derive(PartialEq)]
struct Ticket {
    task: String,
    revision: i64,
    goal: String,
    workspace: String,
    input: String,
    detail: Value,
    epoch: i64,
    config: i64,
    mode: String,
}

fn candidate(db: &Connection) -> Result<Option<Ticket>> {
    let mut stmt = db.prepare_cached(NEXT)?;
    let mut q = stmt.query([])?;
    let Some(row) = q.next()? else {
        return Ok(None);
    };
    if config::capacity(db, &settings::read(db)?["limits"])?["available"] == 0 {
        return Ok(None);
    }
    Ok(Some(Ticket {
        task: row.get(0)?,
        revision: row.get(1)?,
        goal: row.get(2)?,
        workspace: row.get(3)?,
        input: row.get(4)?,
        detail: serde_json::from_str(&row.get::<_, String>(5)?)?,
        epoch: row.get(6)?,
        config: row.get(7)?,
        mode: row.get(8)?,
    }))
}

pub(crate) struct Assignment {
    mandate: Value,
    limit: Value,
}

impl Assignment {
    pub(crate) fn bind(&self, db: &Connection, session: &str, config: &mut Value) -> Result<()> {
        if self.mandate["workspace_id"] != config["workspace_id"] {
            return Err(denied());
        }
        let mut limit = self.limit.clone();
        limit["permission_epoch"] = json!(execution::permission_revision(db, session)?);
        limit["permission_level"] = config["permission_level"].clone();
        config["execution_limit"] = limit;
        config["mandate"] = self.mandate.clone();
        Ok(())
    }
}

/// Every operation checks the exact current session, workspace, instruction,
/// source revision and permission epoch. An archived or substituted binding
/// cannot become live merely by matching a public work item identifier.
pub fn validate_mandate(db: &Connection, run: &Value, config: &Value) -> Result<()> {
    let limit = &run["execution_limit"];
    if limit != &config["execution_limit"] {
        return Err(denied());
    }
    if limit.is_null() {
        if !config["mandate"].is_null() {
            return Err(denied());
        }
        return Ok(());
    }
    let assignment = &config["mandate"];
    if assignment["id"] != limit["mandate_id"]
        || assignment["task_id"] != limit["work_item_id"]
        || assignment["workspace_id"] != config["workspace_id"]
        || limit["permission_level"] != config["permission_level"]
        || limit["permission_epoch"]
            != execution::permission_revision(db, field(run, "session_id")?)?
        || limit["source_passages_verified"] != true
    {
        return Err(denied());
    }
    let found=db.prepare_cached(
        "SELECT h.mandate_json FROM zeek_hyper_instructions h
           JOIN zeek_hyper_work_items t ON t.id=h.work_item_id AND t.run_id=h.run_id AND t.session_id=h.session_id
           JOIN zeek_hyper_objectives g ON g.id=h.objective_id AND g.id=t.objective_id
           JOIN zeek_hyper_conversations c ON c.id=g.conversation_id
           JOIN zeek_workspaces w ON w.id=t.workspace_id
           JOIN zeek_sessions s ON s.id=h.session_id AND s.workspace_id=w.id
           JOIN zeek_messages m ON m.id=h.message_id AND m.owner_session_id=s.id
        WHERE h.run_id=? AND h.session_id=? AND t.id=? AND t.workspace_id=? AND h.input_id=?
           AND m.role='user' AND m.status='completed' AND m.version=h.message_version AND m.content_digest=h.message_digest
           AND w.location_epoch=? AND t.intent<>'stopped' AND g.intent<>'stopped' AND g.review_required=0
           AND t.management_state='managed' AND t.state='dispatched' AND c.deleted_at IS NULL
           AND t.development_id=?"
    )?.query_row(params![field(run,"id")?,field(run,"session_id")?,field(limit,"work_item_id")?,
        field(config,"workspace_id")?,field(assignment,"input_id")?,
        assignment["location_epoch"].as_i64(),field(config,"development_id")?],
        |r|r.get::<_,String>(0)).optional()?;
    if found
        .as_deref()
        .map(serde_json::from_str::<Value>)
        .transpose()?
        .as_ref()
        != Some(assignment)
    {
        return Err(denied());
    }
    Ok(())
}

fn grant(db: &Connection, ticket: &Ticket, epoch: &str) -> Result<(Call, Assignment)> {
    let mut claims = Vec::new();
    let mut lines = Vec::new();
    let mut stmt = db.prepare_cached(
        "SELECT a.id,a.start,a.end,a.detail_json,a.owner_task_id,i.text
          FROM zeek_hyper_requirements a JOIN zeek_hyper_inputs i ON a.source_input_id=i.id
         WHERE a.objective_id=? AND i.id=? AND a.required=1 AND a.state='awaiting_evidence'
          AND EXISTS(SELECT 1 FROM json_each(a.detail_json,'$.participants') p
                     WHERE json_extract(p.value,'$.task_id')=?) ORDER BY a.start",
    )?;
    let mut rows = stmt.query(params![ticket.goal, ticket.input, ticket.task])?;
    while let Some(row) = rows.next()? {
        let (start, end) = (row.get::<_, usize>(1)?, row.get::<_, usize>(2)?);
        let evidence: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
        let original = row.get::<_, String>(5)?;
        if end <= start || end > original.chars().count() {
            return Err(denied());
        }
        let line = original
            .chars()
            .skip(start)
            .take(end - start)
            .collect::<String>();
        if line != evidence["text"] {
            return Err(denied());
        }
        lines.push(line.clone());
        claims.push(
            json!({"id":row.get::<_,String>(0)?,"text":line,"start":start,"end":end,
            "owner":row.get::<_,String>(4)?==ticket.task,"participants":evidence["participants"]}),
        );
    }
    if lines.is_empty() {
        return Err(denied());
    }
    let mode = &ticket.mode;
    let base = &ticket.detail;
    let prefs = &base["requested_settings"];
    let text = lines.join("\n");
    let requested = prefs["permission_level"]
        .as_str()
        .unwrap_or("workspace_full");
    let permission = if zeekagent_coordination::requires_read_only(&text) {
        "workspace_readonly"
    } else {
        requested
    };
    let aligned: bool = db
        .prepare_cached(
            "SELECT 1 FROM zeek_workspaces WHERE id=? AND location_epoch=?
        AND canonical_root=? AND deleted_at IS NULL AND archived_at IS NULL",
        )?
        .exists(params![
            ticket.workspace,
            base["location_epoch"].as_i64(),
            field(base, "root_path")?
        ])?;
    if !aligned {
        return Err(conflict("workspace_identity_changed"));
    }
    let mut req = Call::new("createSessionFromMessage");
    req.epoch = epoch.into();
    req.body = json!({"workspace_id":ticket.workspace,"execution_mode":mode,"permission_level":permission,
        "input":{"content_blocks":[{"type":"text","text":text}]}});
    for key in [
        "model_ref",
        "reasoning_effort",
        "harness_mode",
        "verification_strategy",
    ] {
        if prefs[key].is_string() {
            req.body[key] = prefs[key].clone();
        }
    }
    sessions::prepare(db, &mut req)?;
    let mandate_id = new_id("mandate");
    let mandate = json!({"id":mandate_id,"task_id":ticket.task,"workspace_id":ticket.workspace,
        "location_epoch":base["location_epoch"],"objective_id":ticket.goal,"input_id":ticket.input,
        "source_passages":claims,"objective_control_epoch":ticket.epoch,"settings_revision":base["settings_revision"],
        "outcome":base["outcome"]});
    let limit = json!({"id":new_id("run_limit"),"work_item_id":ticket.task,"mandate_id":mandate_id,
        "mandate_revision":base["settings_revision"],"permission_level":permission,"authorized_permission":permission,
        "source_passages_verified":true,"development_history_only":false});
    Ok((req, Assignment { mandate, limit }))
}

fn admit(db: &Connection, ticket: &Ticket, req: Call, assignment: Assignment) -> Result<()> {
    if candidate(db)?.as_ref() != Some(ticket) {
        return Ok(());
    }
    let answer = sessions::admission::admit_managed(db, &req, &assignment)?.body;
    let session = field(&answer["session"], "id")?;
    let run = field(&answer["run"], "run_id")?;
    let (development,message,version,hash):(String,String,i64,String)=db.query_row(
        "SELECT json_extract(r.snapshot_json,'$.development_id'),m.id,m.version,m.content_digest
         FROM zeek_runs r JOIN zeek_messages m ON r.turn_id=m.turn_id AND m.owner_session_id=r.session_id
         WHERE r.id=? AND r.session_id=? AND m.role='user' AND m.status='completed'",[run,session],
        |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))?;
    db.execute("INSERT INTO zeek_hyper_instructions(id,objective_id,work_item_id,input_id,session_id,run_id,
        message_id,message_version,message_digest,mandate_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        params![new_id("instruction"),ticket.goal,ticket.task,ticket.input,session,run,message,version,hash,
            assignment.mandate.to_string(),req.now])?;
    db.execute("UPDATE zeek_hyper_work_items SET version=version+1,state='dispatched',
        session_id=?,development_id=?,run_id=?,detail_json=json_set(detail_json,'$.permission_ceiling',?)
        WHERE id=?",params![session,development,run,field(&assignment.limit,"authorized_permission")?,ticket.task])?;
    let raw: String = db.query_row(
        "SELECT delivery_json FROM zeek_hyper_inputs WHERE id=?",
        [&ticket.input],
        |r| r.get(0),
    )?;
    let mut delivered: Value = serde_json::from_str(&raw)?;
    let targets = delivered["deliveries"]
        .as_array_mut()
        .ok_or_else(Error::unavailable)?;
    let link = targets
        .iter_mut()
        .find(|n| n["work_item_id"] == ticket.task)
        .ok_or_else(Error::unavailable)?;
    link["session_id"] = json!(session);
    link["state"] = json!("delivered");
    if targets.iter().all(|n| n["state"] == "delivered") {
        delivered["delivery_state"] = json!("delivered");
    }
    db.execute(
        "UPDATE zeek_hyper_inputs SET delivery_json=? WHERE id=?",
        params![delivered.to_string(), ticket.input],
    )?;
    event(
        db,
        &req,
        "hyper.dispatch.changed",
        json!({"task_id":ticket.task,"objective_id":ticket.goal,"state":"dispatched"}),
    )?;
    objectives::changed(db, &req, &ticket.goal)?;
    Ok(())
}

async fn dispatch(store: &Store, ticket: Arc<Ticket>) -> Result<()> {
    configuration::refresh_resources(store, Some(&ticket.workspace), None).await?;
    let epoch = store.epoch().to_string();
    let spec = ticket.clone();
    let (mut req, assignment) = store.read(move |db| grant(db, &spec, &epoch)).await?;
    store
        .schedule(crate::Priority::Ready, move |db| {
            req.now = crate::utc_now();
            admit(db, &ticket, req, assignment)
        })
        .await
}

pub async fn drive(store: Arc<Store>, mut stop: watch::Receiver<bool>) -> Result<()> {
    let mut events = store.subscribe();
    while !*stop.borrow() {
        let Some(next) = store.read(candidate).await? else {
            tokio::select! {
                _=stop.changed()=>break,
                change=events.changed()=>change?,
            }
            continue;
        };
        let item = Arc::new(next);
        if let Err(e) = dispatch(&store, item.clone()).await {
            let mut req = Call::new("blockDispatch");
            req.epoch = store.epoch().to_string();
            store.write(move|db|{
                if candidate(db)?.as_ref()!=Some(item.as_ref()){return Ok(())}
                let reason=e.details["reason"].as_str().unwrap_or(&e.code);
                db.execute("UPDATE zeek_hyper_work_items SET state='dispatch_blocked',version=version+1,
                    detail_json=json_set(detail_json,'$.dispatch_reason',?) WHERE id=?",params![reason,item.task])?;
                event(db,&req,"hyper.dispatch.changed",json!({"objective_id":item.goal,"task_id":item.task,
                    "state":"dispatch_blocked","reason":reason}))?;
                objectives::changed(db,&req,&item.goal)?;
                Ok(())
            }).await?;
        }
    }
    Ok(())
}

/// A retry replaces just the current execution binding. The old run keeps
/// its original immutable config, receipts and report for history.
pub(crate) fn retry_assignment(db: &Connection, req: &Call, source: &str) -> Result<Assignment> {
    let (raw,frozen):(String,String)=db.prepare_cached(
        "SELECT r.snapshot_json,c.snapshot_json FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
         JOIN zeek_turns t ON t.effective_run_id=r.id AND t.id=r.turn_id AND t.session_id=r.session_id
         JOIN zeek_hyper_work_items w ON w.run_id=r.id AND w.session_id=r.session_id
         JOIN zeek_hyper_objectives g ON g.id=w.objective_id
         JOIN zeek_hyper_config f ON f.id=1
         WHERE r.id=? AND r.status IN ('succeeded','failed','cancelled') AND w.intent='active'
           AND w.management_state='managed' AND g.intent='active' AND g.review_required=0 AND f.enabled
           AND w.input_revision=g.input_revision
           AND NOT EXISTS(SELECT 1 FROM zeek_run_inputs WHERE run_id=r.id AND status IN ('pending','applied'))
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_dependencies e JOIN zeek_hyper_work_items u ON u.id=e.downstream
                          WHERE e.upstream=w.id AND u.run_id IS NOT NULL)")?
        .query_row([source],|r|Ok((r.get(0)?,r.get(1)?))).optional()?
        .ok_or_else(||conflict("managed_assignment_superseded"))?;
    let run: Value = serde_json::from_str(&raw)?;
    let mut cfg: Value = serde_json::from_str(&frozen)?;
    validate_mandate(db, &run, &cfg)?;
    if req
        .body
        .get("model_ref")
        .is_some_and(|v| *v != cfg["model_ref"])
    {
        return Err(conflict("coordinator_model_change_required"));
    }
    let mut limit = cfg["execution_limit"].take();
    limit["id"] = json!(new_id("run_limit"));
    Ok(Assignment {
        mandate: cfg["mandate"].take(),
        limit,
    })
}

pub(crate) fn bind_retry(
    db: &Connection,
    req: &Call,
    source: &str,
    grant: &Assignment,
    run: &str,
) -> Result<()> {
    let task = field(&grant.mandate, "task_id")?;
    let goal = field(&grant.mandate, "objective_id")?;
    let original = field(&grant.mandate, "input_id")?;
    if db.execute(
        "UPDATE zeek_hyper_instructions SET run_id=? WHERE work_item_id=? AND run_id=? AND input_id=?
         AND mandate_json=?",
         params![run,task,source,original,grant.mandate.to_string()])?!=1{return Err(conflict("retry_source_changed"))}
    if db.execute(
        "UPDATE zeek_hyper_work_items SET run_id=?1,version=version+1,
           detail_json=json_set(json_remove(detail_json,'$.reason','$.delivery','$.checks','$.verification_snapshot_id',
            '$.delivery_gap'),'$.closure','open')
         WHERE id=?2 AND run_id=?3 AND state='dispatched' AND management_state='managed'
         AND EXISTS(SELECT 1 FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
          WHERE r.id=?1 AND r.session_id=zeek_hyper_work_items.session_id AND r.status='queued'
           AND json_extract(c.snapshot_json,'$.mandate.id')=?4
           AND json_extract(c.snapshot_json,'$.development_id')=zeek_hyper_work_items.development_id
           AND json_extract(c.snapshot_json,'$.execution_limit.id')=?5)",
        params![run,task,source,field(&grant.mandate,"id")?,field(&grant.limit,"id")?])?!=1{
        return Err(conflict("retry_source_changed"))
    }
    db.execute("UPDATE zeek_hyper_requirements SET state='awaiting_evidence',
        detail_json=json_remove(detail_json,'$.evidence','$.peer_evidence','$.last_joint_attempt')
        WHERE source_input_id=? AND state<>'replaced' AND EXISTS(SELECT 1 FROM json_each(detail_json,'$.participants')
         WHERE json_extract(value,'$.task_id')=?)",[original,task])?;
    db.execute(
        "DELETE FROM zeek_hyper_local_checks WHERE work_item_id=? AND run_id=?",
        [task, source],
    )?;
    db.execute(
        "UPDATE zeek_hyper_dependencies SET evidence_json=NULL WHERE upstream=?",
        [task],
    )?;
    db.execute("UPDATE zeek_hyper_work_items SET state='waiting_dependency',version=version+1,ready_since=NULL
        WHERE id IN (SELECT downstream FROM zeek_hyper_dependencies WHERE upstream=?) AND run_id IS NULL",[task])?;
    db.execute(
        "UPDATE zeek_hyper_objectives SET summary_json=NULL,closure='open',
         requirements_revision=requirements_revision+1 WHERE id=?",
        [goal],
    )?;
    db.execute(
        "UPDATE zeek_hyper_notifications SET state='resolved',semantic_revision=semantic_revision+1
        WHERE objective_id=? AND (purpose IN ('final','execution_summary') OR subject_id=?)
            AND state IN ('pending','recorded')",
        [goal, task],
    )?;
    objectives::changed(db, req, goal)?;
    event(
        db,
        req,
        "hyper.task.changed",
        json!({"task_id":task,"objective_id":goal,"state":"dispatched"}),
    )
}
