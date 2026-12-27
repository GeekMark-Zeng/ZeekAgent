//! Admission uses the same configuration binder, copy job and effect journal
//! as direct sessions. No provider call or path probe runs under the writer.
use super::*;
use crate::{Store, configuration, conversations as sessions};
use std::sync::Arc;
use tokio::sync::watch;

mod legacy;
pub(crate) mod live;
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
  AND i.state='ready' AND ((i.session_id IS NULL AND i.run_id IS NULL) OR
      (i.session_id IS NOT NULL AND i.run_id=json_extract(i.detail_json,'$.predecessor')))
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
    read_ticket(row).map(Some)
}

fn read_ticket(row: &rusqlite::Row<'_>) -> Result<Ticket> {
    Ok(Ticket {
        task: row.get(0)?,
        revision: row.get(1)?,
        goal: row.get(2)?,
        workspace: row.get(3)?,
        input: row.get(4)?,
        detail: serde_json::from_str(&row.get::<_, String>(5)?)?,
        epoch: row.get(6)?,
        config: row.get(7)?,
        mode: row.get(8)?,
    })
}

pub(crate) struct Assignment {
    mandate: Value,
    limit: Value,
}

impl Assignment {
    pub(crate) fn instruction_index(
        &self,
        db: &Connection,
        source: &str,
        transcript: &Value,
    ) -> Result<Option<usize>> {
        super::replay::require_instruction(
            db,
            source,
            field(&self.mandate, "task_id")?,
            self.origin()?,
            transcript,
        )
    }
    pub(crate) fn origin(&self) -> Result<&str> {
        field(&self.mandate, "input_id")
    }
    pub(crate) fn bind(&self, db: &Connection, session: &str, config: &mut Value) -> Result<()> {
        if self.mandate["workspace_id"] != config["workspace_id"] {
            return Err(denied());
        }
        let mut limit = self.limit.clone();
        let cap = preferences::level(&limit["authorized_permission"])?;
        let mut allowed = cap
            .min(preferences::level(&limit["permission_level"])?)
            .min(preferences::level(&config["permission_level"])?);
        if let Some(id) = self.mandate["task_id"].as_str() {
            let raw: String = db.query_row(
                "SELECT detail_json FROM zeek_hyper_work_items WHERE id=?",
                [id],
                |r| r.get(0),
            )?;
            let meta: Value = serde_json::from_str(&raw)?;
            allowed = allowed.min(preferences::limit(&meta)?);
            if meta["settings_source"] == "work_item" {
                config["reasoning_effort"] = meta["requested_settings"]["reasoning_effort"].clone();
            }
        }
        config["permission_level"] = json!(allowed);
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
        || preferences::level(&limit["permission_level"])?
            > preferences::level(&limit["authorized_permission"])?
        || limit["permission_epoch"]
            .as_u64()
            .is_none_or(|e| e == 0 || e > i64::MAX as u64)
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
        LEFT JOIN zeek_detached_executions d ON d.run_id=?1 AND d.task_id=t.id AND d.source_run_id=h.run_id
        WHERE (h.run_id=?1 OR d.run_id IS NOT NULL) AND h.session_id=?2 AND t.id=?3 AND t.workspace_id=?4 AND h.input_id=?5
           AND m.role='user' AND m.status='completed' AND m.version=h.message_version AND m.content_digest=h.message_digest
           AND w.location_epoch=?6 AND t.intent<>'stopped'
           AND ((t.management_state='managed' AND g.intent<>'stopped' AND g.review_required=0
                AND t.state='dispatched' AND c.deleted_at IS NULL)
                OR (t.management_state='detached' AND d.run_id IS NOT NULL))
           AND t.development_id=?7 AND s.permission_revision>=?8"
    )?.query_row(params![field(run,"id")?,field(run,"session_id")?,field(limit,"work_item_id")?,
        field(config,"workspace_id")?,field(assignment,"input_id")?,
        assignment["location_epoch"].as_i64(),field(config,"development_id")?,limit["permission_epoch"].as_i64()],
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
    if run["status"] == "running" {
        acceptance::live(db, run, config)?;
    }
    handoffs::validate_mandate(db, run, config)
}

fn passages(db: &Connection, ticket: &Ticket, reissue: bool) -> Result<(Vec<Value>, Vec<String>)> {
    let mut claims = Vec::new();
    let mut lines = Vec::new();
    let assigned = ticket
        .detail
        .get("pending_acceptance")
        .map(|turn| acceptance::validate(db, &ticket.task, turn))
        .transpose()?;
    let mut stmt = db.prepare_cached(
        "SELECT a.id,a.start,a.end,a.detail_json,a.owner_task_id,i.text
          FROM zeek_hyper_requirements a JOIN zeek_hyper_inputs i ON a.source_input_id=i.id
         WHERE a.objective_id=? AND i.id=? AND a.required=1 AND (a.state IN ('awaiting_evidence','joint_evidence_required')
             OR (?4 AND a.state IN ('local_verified','evidence_stale')))
          AND (a.owner_task_id=?3 OR coalesce(json_extract(a.detail_json,'$.separate_acceptance'),0)=1)
          AND EXISTS(SELECT 1 FROM json_each(a.detail_json,'$.participants') p
                     WHERE json_extract(p.value,'$.task_id')=?3) ORDER BY a.start",
    )?;
    let mut rows = stmt.query(params![ticket.goal, ticket.input, ticket.task, reissue])?;
    while let Some(row) = rows.next()? {
        if let Some(keys) = &assigned
            && !keys.contains(&row.get::<_, String>(0)?)
        {
            continue;
        }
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
        let recipients: Vec<_> = evidence["participants"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|p| p["workspace_name"].as_str())
            .collect();
        let local = if evidence["separate_acceptance"] == true {
            zeekagent_coordination::contribution(&original, &line, &recipients)
        } else {
            None
        };
        lines.push(local.as_ref().unwrap_or(&line).clone());
        claims.push(
            json!({"id":row.get::<_,String>(0)?,"text":line,"local":local,"start":start,"end":end,
            "owner":row.get::<_,String>(4)?==ticket.task,"participants":evidence["participants"]}),
        );
    }
    if lines.is_empty() || assigned.is_some_and(|ids| ids.len() != lines.len()) {
        return Err(denied());
    }
    Ok((claims, lines))
}

fn issue(
    db: &Connection,
    ticket: &Ticket,
    claims: Vec<Value>,
    permission: zeekagent_security::PermissionLevel,
    routed: &str,
) -> Result<Assignment> {
    let base = &ticket.detail;
    let mandate_id = new_id("mandate");
    let mandate = json!({"id":mandate_id,"task_id":ticket.task,"workspace_id":ticket.workspace,
        "location_epoch":base["location_epoch"],"objective_id":ticket.goal,"input_id":ticket.input,
        "source_passages":claims,"objective_control_epoch":ticket.epoch,"settings_revision":base["settings_revision"],
        "outcome":base["outcome"],"files":handoffs::declarations(db,&ticket.task,routed)?});
    let limit = json!({"id":new_id("run_limit"),"work_item_id":ticket.task,"mandate_id":mandate_id,
        "mandate_revision":base["settings_revision"],"permission_level":permission,"authorized_permission":base["permission_ceiling"],
        "source_passages_verified":true,"development_history_only":false});
    Ok(Assignment { mandate, limit })
}

fn grant(db: &Connection, ticket: &Ticket, epoch: &str, live: bool) -> Result<(Call, Assignment)> {
    let (claims, lines) = passages(db, ticket, false)?;
    let mode = &ticket.mode;
    let base = &ticket.detail;
    let mut preferences = base["requested_settings"].clone();
    let prior = if live {
        None
    } else {
        adoption::predecessor(db, &ticket.task, base)?
    };
    if let Some(existing) = &prior
        && preferences["model_ref"].is_null()
    {
        preferences["model_ref"] = json!(existing.model);
    }
    let prefs = &preferences;
    let text = lines.join("\n");
    let permission = preferences::original(prefs, &text)?.min(preferences::limit(base)?);
    let routed = preferences::validate_route(
        db,
        &ticket.workspace,
        prior.as_ref().map(|v| v.model.as_str()),
        prefs,
    )?;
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
        "input":{"content_blocks":[{"type":"text","text":text}],"attachments":[]}});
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
    // Work that must publish a verified handoff cannot use an unverified
    // reply as its authority. Select Standard before admission, never add a
    // reviewer behind the back of an already-running minimal worker.
    if prior.is_none()
        && !live
        && (claims
            .iter()
            .any(|c| c["participants"].as_array().is_some_and(|v| v.len() > 1))
            || db
                .prepare_cached(
                    "SELECT 1 FROM zeek_hyper_dependencies WHERE upstream=?1 OR downstream=?1",
                )?
                .exists([&ticket.task])?)
    {
        req.body["harness_mode"] = json!("standard");
    }
    req.body["model_ref"] = json!(routed);
    if live {
        if prefs["model_ref"] != routed {
            return Err(denied());
        }
    } else if let Some(existing) = &prior {
        req.operation = "createTurn".into();
        req.path
            .insert("session_id".into(), existing.session.clone());
        req.body = json!({"model_ref":routed,"input":req.body["input"],"development_action":"continue",
            "development_id":existing.development,"busy_action":"reject"});
        req.prepared = sessions::admission::prepare(db, &req)?;
    } else {
        sessions::prepare(db, &mut req)?;
    }
    let mut grant = issue(db, ticket, claims, permission, &routed)?;
    if let Some(turn) = base.get("pending_acceptance") {
        let pin = &turn["binding"];
        let selected = providers::load_binding(db, Some(&ticket.workspace), &routed)?;
        if live
            || routed != pin["model"]
            || format!("sha256:{}", hex::encode(selected.fingerprint())) != pin["binding"]
            || prior.as_ref().is_none_or(|existing| {
                existing.session != pin["session"]
                    || existing.development != pin["development"]
                    || existing.model != routed
            })
        {
            return Err(conflict("assignment_scope_changed"));
        }
        grant.mandate["acceptance"] = turn.clone();
        grant.mandate["outcome"] = json!("Verify the newly assigned acceptance passages only.");
        grant.limit["authorized_permission"] = json!("workspace_readonly");
        grant.limit["permission_level"] = json!("workspace_readonly");
    }
    Ok((req, grant))
}

fn admit(db: &Connection, ticket: &Ticket, req: Call, assignment: Assignment) -> Result<()> {
    if candidate(db)?.as_ref() != Some(ticket) {
        return Ok(());
    }
    if let Some(turn) = ticket.detail.get("pending_acceptance") {
        acceptance::validate(db, &ticket.task, turn)?;
    }
    if assignment.mandate["files"]
        != handoffs::declarations(db, &ticket.task, field(&req.body, "model_ref")?)?
    {
        return Err(denied());
    }
    let prior = adoption::predecessor(db, &ticket.task, &ticket.detail)?;
    let answer = sessions::admission::admit_managed(db, &req, &assignment)?.body;
    let (session, run) = if let Some(existing) = &prior {
        if req.parameter("session_id") != Some(&existing.session)
            || req.body["development_id"] != existing.development
        {
            return Err(conflict("followup_binding_changed"));
        }
        (existing.session.as_str(), field(&answer, "run_id")?)
    } else {
        (
            field(&answer["session"], "id")?,
            field(&answer["run"], "run_id")?,
        )
    };
    record_dispatch(db, ticket, &req, &assignment, session, run)
}

fn record_dispatch(
    db: &Connection,
    ticket: &Ticket,
    req: &Call,
    assignment: &Assignment,
    session: &str,
    run: &str,
) -> Result<()> {
    let (development,message,version,hash):(String,String,i64,String)=db.query_row(
        "SELECT json_extract(r.snapshot_json,'$.development_id'),m.id,m.version,m.content_digest
         FROM zeek_runs r JOIN zeek_messages m ON r.turn_id=m.turn_id AND m.owner_session_id=r.session_id
         WHERE r.id=? AND r.session_id=? AND m.role='user' AND m.status='completed'
            AND m.source_ids=json_array(?)",[run,session,ticket.input.as_str()],
        |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))?;
    db.execute("INSERT INTO zeek_hyper_instructions(id,objective_id,work_item_id,input_id,session_id,run_id,
        message_id,message_version,message_digest,mandate_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        params![new_id("instruction"),ticket.goal,ticket.task,ticket.input,session,run,message,version,hash,
            assignment.mandate.to_string(),req.now])?;
    adoption::received(db, &ticket.task, &ticket.detail)?;
    let ceiling = if assignment.mandate["acceptance"].is_object() {
        field(&ticket.detail, "permission_ceiling")?
    } else {
        field(&assignment.limit, "authorized_permission")?
    };
    db.execute(
        "UPDATE zeek_hyper_work_items SET version=version+1,state='dispatched',
        session_id=?,development_id=?,run_id=?,detail_json=json_set(json_remove(detail_json,
        '$.predecessor','$.adoption_resolution','$.pending_acceptance'),'$.permission_ceiling',?)
        WHERE id=?",
        params![session, development, run, ceiling, ticket.task],
    )?;
    if assignment.mandate["acceptance"].is_object() {
        db.execute(
            "UPDATE zeek_hyper_work_items SET detail_json=json_set(json_remove(detail_json,
           '$.delivery','$.verification_snapshot_id','$.checks'),'$.closure','open') WHERE id=?",
            [&ticket.task],
        )?;
    }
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
        req,
        "hyper.dispatch.changed",
        json!({"task_id":ticket.task,"objective_id":ticket.goal,"state":"dispatched"}),
    )?;
    objectives::changed(db, req, &ticket.goal)?;
    Ok(())
}

async fn dispatch(store: &Store, ticket: Arc<Ticket>) -> Result<()> {
    configuration::refresh_resources(store, Some(&ticket.workspace), None).await?;
    let epoch = store.epoch().to_string();
    let spec = ticket.clone();
    let (mut req, assignment) = store
        .read(move |db| grant(db, &spec, &epoch, false))
        .await?;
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
        let (restart, next) = store
            .read(|db| Ok((replacement::pending(db)?, candidate(db)?)))
            .await?;
        if let Some(job) = restart {
            replacement::apply(&store, job).await?;
            continue;
        }
        let Some(next) = next else {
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

/// A local follow-up belongs to the selected development, never to every
/// conversation sharing its workspace. Recheck this selection at commit.
pub(crate) fn continuation(db: &Connection, req: &Call) -> Result<Value> {
    if req.body["development_action"] == "new" {
        return Ok(Value::Null);
    }
    let session = path(req, "session_id")?;
    let pair: Option<(String, String, String)> = db
        .prepare_cached(
            "SELECT t.id,t.run_id,t.development_id FROM zeek_hyper_work_items t
         JOIN zeek_developments d ON d.id=t.development_id AND d.session_id=t.session_id
         WHERE t.session_id=?1 AND t.management_state IN('managed','detached')
          AND (t.development_id=?2 OR (?2 IS NULL AND d.status NOT IN ('completed','cancelled')))
          ORDER BY t.ordinal DESC LIMIT 1",
        )?
        .query_row(params![session, req.body["development_id"].as_str()], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?))
        })
        .optional()?;
    let Some((task, source, dev)) = pair else {
        return Ok(Value::Null);
    };
    let item = tasks::get(db, &task)?;
    if item["model_change_status"].is_string() {
        return Err(conflict("restart_pending"));
    }
    let prefs = &item["requested_settings"];
    let target = prefs["model_ref"]
        .as_str()
        .or_else(|| item["current_model_ref"].as_str())
        .ok_or_else(denied)?;
    if req.body["model_ref"].as_str().is_some_and(|v| v != target) {
        return Err(conflict("coordinator_model_change_required"));
    }
    Ok(
        json!({"task":task,"source":source,"development_id":dev,"model_ref":target,
        "revision":item["settings_revision"],"epoch":item["control_epoch"]}),
    )
}

/// A retry replaces just the current execution binding. The old run keeps
/// its original immutable config, receipts and report for history.
pub(crate) fn retry_assignment(db: &Connection, req: &Call, source: &str) -> Result<Assignment> {
    let allowed=db.prepare_cached(
        "SELECT 1 FROM zeek_runs r
         JOIN zeek_turns t ON t.effective_run_id=r.id AND t.id=r.turn_id AND t.session_id=r.session_id
         LEFT JOIN zeek_detached_executions a ON a.run_id=r.id
         JOIN zeek_hyper_work_items w ON w.run_id=coalesce(a.source_run_id,r.id) AND w.session_id=r.session_id
         JOIN zeek_hyper_objectives g ON g.id=w.objective_id
         JOIN zeek_hyper_config f ON f.id=1
         WHERE r.id=? AND r.status IN ('succeeded','failed','cancelled') AND w.intent='active'
           AND ((w.management_state='managed' AND g.intent='active' AND g.review_required=0 AND f.enabled
                 AND w.input_revision=g.input_revision)
              OR (w.management_state='detached' AND a.task_id=w.id))
           AND NOT EXISTS(SELECT 1 FROM zeek_run_inputs WHERE run_id=r.id
                 AND (status='pending' OR (status='applied' AND ?2=0)))
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_dependencies e JOIN zeek_hyper_work_items u ON u.id=e.downstream
                          WHERE e.upstream=w.id AND u.run_id IS NOT NULL)")?
        .exists(params![source,req.operation=="resumeRun"])?;
    if !allowed {
        return Err(conflict("managed_assignment_superseded"));
    }
    let (run, mut cfg) = execution::managed_source(db, source)?;
    if run["graph_version"] != "zeek-native-v1" {
        return legacy::reissue(db, req, &run, &cfg);
    }
    validate_mandate(db, &run, &cfg)?;
    let task = tasks::get(db, field(&cfg["mandate"], "task_id")?)?;
    let requested = &task["requested_settings"];
    if req
        .body
        .get("model_ref")
        .is_some_and(|v| *v != cfg["model_ref"] && v != &requested["model_ref"])
    {
        return Err(conflict("coordinator_model_change_required"));
    }
    if req.body["model_ref"].is_string() && req.body["model_ref"] != cfg["model_ref"] {
        let selected = preferences::validate_route(
            db,
            field(&task, "workspace_id")?,
            cfg["model_ref"].as_str(),
            requested,
        )?;
        if req.body["model_ref"] != selected {
            return Err(denied());
        }
    }
    let mut limit = cfg["execution_limit"].take();
    limit["id"] = json!(new_id("run_limit"));
    Ok(Assignment {
        mandate: cfg["mandate"].take(),
        limit,
    })
}

enum Renewal<'a> {
    Retry,
    Replay(&'a Value),
    Personal,
}

pub(crate) fn bind_replay(
    db: &Connection,
    req: &Call,
    source: &str,
    grant: &Assignment,
    run: &str,
    transcript: &Value,
) -> Result<()> {
    bind_next(db, req, source, grant, run, Renewal::Replay(transcript))
}

pub(crate) fn bind_retry(
    db: &Connection,
    req: &Call,
    source: &str,
    grant: &Assignment,
    run: &str,
) -> Result<()> {
    bind_next(db, req, source, grant, run, Renewal::Retry)
}

pub(crate) fn bind_continuation(
    db: &Connection,
    req: &Call,
    source: &str,
    grant: &Assignment,
    run: &str,
) -> Result<()> {
    bind_next(db, req, source, grant, run, Renewal::Personal)
}

fn bind_next(
    db: &Connection,
    req: &Call,
    source: &str,
    grant: &Assignment,
    run: &str,
    renewal: Renewal<'_>,
) -> Result<()> {
    let task = field(&grant.mandate, "task_id")?;
    let goal = field(&grant.mandate, "objective_id")?;
    let original = field(&grant.mandate, "input_id")?;
    let (replay,before,after,same_owner):(bool,String,String,bool)=db.query_row(
        "SELECT old.turn_id<>fresh.turn_id,a.input_json,b.input_json,
                json_extract(old.snapshot_json,'$.development_id') IS NOT NULL AND
                json_extract(old.snapshot_json,'$.development_id')=json_extract(fresh.snapshot_json,'$.development_id')
         FROM zeek_runs old JOIN zeek_runs fresh ON old.session_id=fresh.session_id
         JOIN zeek_turns a ON a.id=old.turn_id AND a.session_id=old.session_id
         JOIN zeek_turns b ON b.id=fresh.turn_id AND b.session_id=fresh.session_id
         WHERE old.id=? AND fresh.id=?",[source,run],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))
    ).optional()?.ok_or_else(||conflict("retry_input_changed"))?;
    let personal = matches!(renewal, Renewal::Personal);
    let parse = |text: &str| {
        zeekagent_domain::strict_json(text).map_err(|_| conflict("retry_input_changed"))
    };
    let mut renewed_input = false;
    match renewal {
        Renewal::Personal if replay && same_owner => {}
        Renewal::Retry if !replay && (before == after || parse(&before)? == parse(&after)?) => {}
        Renewal::Replay(transcript)
            if replay && same_owner && parse(&after)? == transcript["input"] =>
        {
            renewed_input = grant.instruction_index(db, source, transcript)?.is_some();
        }
        _ => return Err(conflict("retry_input_changed")),
    }
    if db.execute("INSERT INTO zeek_detached_executions(run_id,task_id,source_run_id)
        SELECT ?1,a.task_id,a.source_run_id FROM zeek_detached_executions a JOIN zeek_hyper_work_items w
        ON w.id=a.task_id AND w.run_id=a.source_run_id AND w.management_state='detached'
        WHERE a.run_id=?2 AND a.task_id=?3",[run,source,task])?==1{
        return Ok(())
    }
    handoffs::rebind(db, req, goal, task, source)?;
    if grant.mandate["reissued_from"]==source{
        if personal{return Err(denied())}
        legacy::record(db,req,source,run,grant,replay)?;
    }else if renewed_input{
        if db.execute("INSERT INTO zeek_hyper_instructions(id,objective_id,work_item_id,input_id,session_id,run_id,
            message_id,message_version,message_digest,mandate_json,created_at)
            SELECT ?1,h.objective_id,h.work_item_id,h.input_id,h.session_id,r.id,
                m.id,m.version,m.content_digest,h.mandate_json,?2
            FROM zeek_hyper_instructions h JOIN zeek_runs r ON r.id=?3 AND r.session_id=h.session_id
            JOIN zeek_messages m ON m.owner_session_id=r.session_id AND m.turn_id=r.turn_id
            WHERE h.run_id=?4 AND h.work_item_id=?5 AND h.input_id=?6 AND h.mandate_json=?7
              AND m.role='user' AND m.status='completed' AND m.source_ids=json_array(?6)",
            params![new_id("instruction"),req.now,run,source,task,original,grant.mandate.to_string()])?!=1{
            return Err(conflict("replay_input_changed"))
        }
    }else if db.execute(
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
