//! Promote only host-verified evidence from the exact assigned message.
//! Progress, model summaries and terminal process states do not confer a pass.
use super::*;
use crate::verification;
use std::collections::{BTreeMap, BTreeSet};

fn disposition(db: &Connection, task: &Value) -> Result<Option<Value>> {
    let run = field(task, "run_id")?;
    let mut stmt=db.prepare_cached(
        "SELECT d.decision,d.source_id,m.id,m.version,m.content_digest,m.content_json,i.message_id
         FROM zeek_run_dispositions d JOIN zeek_runs r ON r.id=d.run_id AND r.generation=d.generation
          AND d.config_digest=json_extract(r.snapshot_json,'$.config_digest')
         JOIN zeek_hyper_instructions i ON i.run_id=r.id AND i.session_id=r.session_id AND i.work_item_id=?1
         JOIN zeek_messages m ON m.id=json_extract(d.details_json,'$.final_message_id')
          AND m.turn_id=r.turn_id AND m.owner_session_id=r.session_id AND m.role='assistant' AND m.status='completed'
         WHERE d.run_id=?2 AND d.generation=?3")?;
    let mut rows = stmt.query(params![
        field(task, "id")?,
        run,
        task["execution"]["generation"].as_i64()
    ])?;
    let Some(r) = rows.next()? else {
        return Ok(None);
    };
    let raw: String = r.get(5)?;
    if crate::conversations::digest(&serde_json::from_str(&raw)?)? != r.get::<_, String>(4)? {
        return Err(conflict("final_message_changed"));
    }
    Ok(Some(
        json!({"decision":r.get::<_,String>(0)?,"source":r.get::<_,String>(1)?,
        "message_id":r.get::<_,String>(2)?,"message_version":r.get::<_,i64>(3)?,
        "message_digest":r.get::<_,String>(4)?,"answer":tasks::text(&raw)?,"instruction":r.get::<_,String>(6)?}),
    ))
}

fn bind(
    db: &Connection,
    task: &Value,
    mandate: &Value,
    proof: &Value,
    out: &Value,
    report: &Value,
) -> Result<()> {
    let requirements: verification::Requirements =
        serde_json::from_value(proof["requirements"].clone())?;
    let checked = proof["checkpoint"]["acceptance_items"]
        .as_array()
        .ok_or_else(Error::unavailable)?;
    let bindings = proof["receipt"]["source_bindings"]
        .as_array()
        .ok_or_else(Error::unavailable)?;
    if requirements.passages.len() != bindings.len() {
        return Err(conflict("missing_source_bindings"));
    }
    let mut pos = 0usize;
    let work = field(task, "id")?;
    let linked = field(out, "instruction")?;
    for claim in mandate["source_passages"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        let original = field(claim, "text")?;
        let text = claim["local"].as_str().unwrap_or(original);
        let end = pos + text.chars().count();
        if requirements
            .original
            .get(linked)
            .is_none_or(|src| !src.chars().skip(pos).take(end - pos).eq(text.chars()))
        {
            return Err(conflict("assigned_text_changed"));
        }
        let mut processes = BTreeSet::new();
        let mut notes = Vec::new();
        let mut used = BTreeSet::new();
        for (p, binding) in requirements.passages.iter().zip(bindings) {
            if p.input_id != linked || p.end <= pos || p.start >= end {
                continue;
            }
            if p.start < pos
                || p.end > end
                || p.work_item_id.as_deref() != Some(work)
                || p.owner != task["workspace_id"]
                || binding["criterion_id"] != p.criterion_id()
                || binding["input_id"] != linked
                || binding["start"] != p.start
                || binding["end"] != p.end
            {
                return Err(conflict("assignment_binding_changed"));
            }
            for index in binding["observations"]
                .as_array()
                .filter(|b| !b.is_empty())
                .ok_or_else(|| conflict("unbound_requirement"))?
            {
                let idx = index
                    .as_u64()
                    .and_then(|n| usize::try_from(n).ok())
                    .ok_or_else(Error::unavailable)?;
                if !used.insert(idx) {
                    continue;
                }
                let item = checked
                    .get(idx)
                    .ok_or_else(|| conflict("unbound_observation"))?;
                if item["status"] != "passed" {
                    return Err(conflict("unverified_observation"));
                }
                notes.push(field(item, "evidence")?);
                for id in item["process_ids"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(Value::as_str)
                {
                    processes.insert(id);
                }
            }
        }
        pos = end + 1;
        if notes.is_empty() {
            continue;
        }
        let id = field(claim, "id")?;
        let (owner, raw): (String, String) = db.query_row(
            "SELECT a.owner_task_id,a.detail_json FROM zeek_hyper_requirements a
             JOIN zeek_hyper_inputs i ON i.id=a.source_input_id AND i.objective_id=a.objective_id
             WHERE a.id=? AND a.objective_id=? AND a.source_input_id=? AND a.start=? AND a.end=?
               AND substr(i.text,a.start+1,a.end-a.start)=? AND a.required=1",
            params![
                id,
                field(task, "objective_id")?,
                field(task, "source_input_id")?,
                claim["start"].as_i64(),
                claim["end"].as_i64(),
                original
            ],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )?;
        let mut doc: Value = serde_json::from_str(&raw)?;
        if doc["participants"] != claim["participants"] || doc["text"] != original {
            return Err(conflict("assignment_changed"));
        }
        if claim["owner"] != (owner == work) {
            if claim["owner"] == true && handoffs::inquiry::released(db, task, id, &owner)? {
                continue;
            }
            return Err(conflict("assignment_changed"));
        }
        let evidence = json!({"task_id":work,"session_id":task["session_id"],"run_id":task["run_id"],
            "generation":task["execution"]["generation"],"snapshot_id":proof["snapshot_id"],
            "snapshot_digest":proof["snapshot_digest"],"message_id":out["message_id"],
            "message_version":out["message_version"],"message_digest":out["message_digest"],
            "summary_digest":report["digest"],"check":"acceptance","process_ids":processes});
        let entry = json!({"evidence":evidence,"reply":reports::reference(report),"source":out["source"],
            "verification_summary":notes.join("\n")});
        db.execute(
            "INSERT INTO zeek_hyper_local_checks(requirement_id,work_item_id,run_id,receipt)
            VALUES(?,?,?,?) ON CONFLICT(requirement_id,work_item_id) DO UPDATE
             SET receipt=excluded.receipt,run_id=excluded.run_id",
            params![id, work, field(task, "run_id")?, entry.to_string()],
        )?;
        if owner == work {
            doc["evidence"] = evidence;
        }
        let joint = doc["participants"].as_array().is_some_and(|p| p.len() > 1);
        db.execute(
            "UPDATE zeek_hyper_requirements SET state=?,detail_json=? WHERE id=?",
            params![
                if joint {
                    "joint_evidence_required"
                } else {
                    "local_verified"
                },
                doc.to_string(),
                id
            ],
        )?;
    }
    Ok(())
}

pub(super) fn complete(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    let current = objectives::get(db, goal)?;
    if current["intent"] != "active"
        || current["closure"] != "open"
        || current["review_required"] == true
    {
        return Ok(());
    }
    handoffs::reconcile(db, req, goal)?;
    if db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_requirements WHERE objective_id=?1 AND required=1
         AND state NOT IN ('local_verified','joint_verified','replaced')
         UNION ALL SELECT 1 FROM zeek_hyper_work_items WHERE objective_id=?1 AND management_state='managed'
            AND (intent<>'active' OR run_id IS NULL OR json_extract(detail_json,'$.closure')<>'completed')")?.exists([goal])?{
        return Ok(())
    }
    if !handoffs::ready_to_close(db, goal)? {
        return Ok(());
    }
    let mut joint_reports = BTreeMap::new();
    let mut outcomes = Vec::new();
    let mut sources = Vec::new();
    let mut checked = BTreeSet::new();
    let mut q=db.prepare_cached(
        "SELECT h.id,h.state,h.detail_json,h.required,c.receipt,c.run_id FROM zeek_hyper_requirements h
         LEFT JOIN zeek_hyper_local_checks c ON c.requirement_id=h.id AND c.work_item_id=h.owner_task_id
         WHERE h.objective_id=? AND h.state<>'replaced' ORDER BY h.ordinal")?;
    let mut rows = q.query([goal])?;
    while let Some(row) = rows.next()? {
        let Some(raw) = row.get::<_, Option<String>>(4)? else {
            return Ok(());
        };
        let receipt: Value = serde_json::from_str(&raw)?;
        let claim: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let run: String = row.get(5)?;
        if receipt["evidence"] != claim["evidence"] || receipt["reply"]["run_id"] != run {
            return Ok(());
        }
        if checked.insert(run.clone()) {
            if verification::require_pass(db, &run, field(&receipt, "source")?).is_err() {
                return Ok(());
            }
            sources.push(reports::notification_source(&receipt["reply"]));
        }
        let mut result = json!({"id":row.get::<_,String>(0)?,"state":row.get::<_,String>(1)?,
            "required":row.get::<_,bool>(3)?,"requirement":claim["text"],"reply":receipt["reply"],
            "check":"acceptance","verification_summary":receipt["verification_summary"],
            "source_citations_verified":true,"snapshot_digest":claim["evidence"]["snapshot_digest"],
            "process_ids":claim["evidence"]["process_ids"]});
        if result["state"] == "joint_verified" {
            let observed = &claim["evidence"]["joint"];
            let pid = field(observed, "process_id")?.to_owned();
            joint_reports.insert(
                pid.clone(),
                json!({"task_id":claim["evidence"]["task_id"],
                "process_id":pid,"artifact_id":observed["report_artifact_id"]}),
            );
            result["joint_check"] = observed["check"].clone();
            result["file_version"] = copy(
                &observed["source"],
                &[
                    "handoff_id",
                    "producer_task_id",
                    "publication_id",
                    "publication_version",
                    "digest",
                    "path",
                ],
            );
        }
        if let Some(peers) = claim.get("peer_evidence") {
            result["peer_evidence"] = peers.clone();
        }
        crate::configuration::validate_api("HyperDeliveryOutcome", &result)?;
        outcomes.push(result);
    }
    if outcomes.is_empty()
        || !validity::current(db, goal, &mut outcomes)?
        || !synthesis::finish(db, req, goal, &mut outcomes)?
    {
        return Ok(());
    }
    let id = new_id("delivery");
    let mut notice = json!({"id":id,"input_revision":current["input_revision"],"published_at":req.now,
        "requirements_revision":current["requirements_revision"],"outcome_count":outcomes.len()});
    if let Some(summary) = outcomes.last().and_then(|i| i.get("synthesis")) {
        notice["synthesis"] = summary.clone();
    }
    if !joint_reports.is_empty() {
        notice["joint_reports"] = json!(joint_reports.into_values().collect::<Vec<_>>());
    }
    db.execute(
        "INSERT INTO zeek_hyper_deliveries(id,objective_id,input_revision,requirements_revision,
        notice_json,results_json) VALUES(?,?,?,?,?,?)",
        params![
            id,
            goal,
            current["input_revision"].as_i64(),
            current["requirements_revision"].as_i64(),
            notice.to_string(),
            serde_json::to_string(&outcomes)?
        ],
    )?;
    db.execute(
        "UPDATE zeek_hyper_objectives SET closure='completed',summary_json=? WHERE id=?",
        params![notice.to_string(), goal],
    )?;
    db.execute(
        "UPDATE zeek_hyper_inputs SET delivery_json=json_set(delivery_json,
         '$.completions',json_array(json(?))) WHERE objective_id=? AND input_revision=?",
        params![notice.to_string(), goal, current["input_revision"].as_i64()],
    )?;
    notices::publish(db, req, goal, "final", &id, "recorded", &sources)?;
    crate::memory::experience::enqueue(db, req, goal)
}

/// A provisional sibling cursor can only be restored from a terminal,
/// formally verified read of the same physical workspace and source order.
/// Restoration retains the sibling's original signed snapshot. A candidate
/// tree or an intermediate capture can never confirm another order.
fn confirm_readers(db: &Connection, task: &Value, proof: &Value) -> Result<()> {
    if task["run_permission"] != "workspace_readonly" {
        return Ok(());
    }
    db.execute(
        "UPDATE zeek_copy_snapshot_cursors AS c SET
             snapshot_epoch=CASE WHEN x.matches THEN c.effect_epoch ELSE NULL END,
             snapshot_id=CASE WHEN x.matches THEN c.snapshot_id ELSE NULL END
         FROM (
             SELECT old.id,prev.working_copy_id,
                json_extract(old.snapshot_json,'$.root_identity')=json_extract(now.snapshot_json,'$.root_identity')
                AND json_extract(old.snapshot_json,'$.manifest')=json_extract(now.snapshot_json,'$.manifest')
                AND json_extract(old.snapshot_json,'$.kind')=json_extract(now.snapshot_json,'$.kind')
                AND json_extract(old.snapshot_json,'$.head') IS json_extract(now.snapshot_json,'$.head') AS matches
             FROM zeek_hyper_work_items self
             JOIN zeek_workspaces w ON w.id=self.workspace_id
             JOIN zeek_sessions s ON s.id=self.session_id AND s.workspace_id=w.id
             JOIN zeek_copy_snapshot_cursors latest ON latest.working_copy_id=s.working_copy_id
                AND latest.snapshot_epoch=latest.effect_epoch
             JOIN zeek_snapshots now ON now.id=latest.snapshot_id AND now.workspace_id=w.id
                AND json_extract(now.snapshot_json,'$.root_identity')=json(w.root_identity)
             JOIN zeek_capture_links checked ON checked.snapshot_id=?1 AND checked.stage='current'
               AND checked.run_id=self.run_id AND checked.generation=?2 AND checked.working_copy_id=s.working_copy_id
             JOIN zeek_capture_links live ON live.snapshot_id=now.id AND live.stage='current'
               AND live.owner_digest=checked.owner_digest AND live.run_id=checked.run_id
               AND live.working_copy_id=s.working_copy_id AND live.generation=checked.generation
             JOIN zeek_hyper_work_items sibling ON sibling.workspace_id=w.id AND sibling.id<>self.id
                AND sibling.objective_id=self.objective_id AND sibling.source_input_id=self.source_input_id
                AND sibling.management_state='managed' AND sibling.intent='active'
             JOIN zeek_sessions other ON other.id=sibling.session_id AND other.workspace_id=w.id
             JOIN zeek_copy_snapshot_cursors prev ON prev.working_copy_id=other.working_copy_id
               AND prev.snapshot_epoch IS NULL AND prev.snapshot_id IS NOT NULL
             JOIN zeek_snapshots old ON old.id=prev.snapshot_id AND old.workspace_id=w.id
             JOIN zeek_capture_links original ON original.snapshot_id=old.id AND original.stage='current'
               AND original.run_id=sibling.run_id AND original.working_copy_id=other.working_copy_id
             WHERE self.id=?3 AND json_extract(now.snapshot_json,'$.manifest.digest')=?4
               AND NOT EXISTS(SELECT 1 FROM zeek_candidate_inputs ci WHERE ci.snapshot_id IN (now.id,old.id,?1))
               AND NOT EXISTS (
                 SELECT 1 FROM zeek_sessions s JOIN zeek_runs r ON r.session_id=s.id
                 JOIN zeek_operations o ON o.run_id=r.id AND o.status IN ('running','unknown')
                 WHERE s.workspace_id=w.id AND s.active_run_id IS NOT NULL
               )
         ) x WHERE c.working_copy_id=x.working_copy_id AND c.snapshot_id=x.id AND c.snapshot_epoch IS NULL",
        params![field(proof,"snapshot_id")?,task["execution"]["generation"].as_i64(),
            field(task,"id")?,field(proof,"snapshot_digest")?],
    )?;
    Ok(())
}

fn close(db: &Connection, req: &Call, task: &Value, cfg: &Value) -> Result<()> {
    let work = field(task, "id")?;
    let run = field(task, "run_id")?;
    let goal = field(task, "objective_id")?;
    let Some(out) = disposition(db, task)? else {
        return Err(conflict("missing_disposition"));
    };
    let proof = match out["decision"].as_str() {
        Some("verified") => Some(verification::passed_document(
            db,
            run,
            field(&out, "source")?,
        )?),
        Some("not_required") if verification::self_directed(cfg) => None,
        _ => return Err(conflict("no_final_verification")),
    };
    let report = reports::append(
        db,
        req,
        task,
        "delivery",
        &json!({"kind":"delivery","summary":out["answer"]}),
    )?;
    let mut delivery = copy(&out, &["message_id", "message_version", "message_digest"]);
    delivery["verification_status"] = json!(if proof.is_some() {
        "completed"
    } else {
        "not_applicable"
    });
    let changes = execution::recorded_changes(db, run)?;
    delivery["file_count"] = json!(
        changes["files"]
            .as_array()
            .ok_or_else(Error::unavailable)?
            .len()
    );
    let Some(proof) = proof else {
        // Retain a navigable reply, never a passed check, formal report,
        // release of a dependency or permission to read another workspace.
        db.execute("UPDATE zeek_hyper_work_items SET version=version+1,
            detail_json=json_set(json_remove(detail_json,'$.verification_snapshot_id','$.checks','$.reason'),
                '$.closure','completed','$.delivery',json(?)) WHERE id=?",
            params![delivery.to_string(),work])?;
        return Ok(());
    };
    db.execute("UPDATE zeek_hyper_work_items SET version=version+1,detail_json=json_set(detail_json,
        '$.closure','completed','$.delivery',json(?),'$.verification_snapshot_id',?,'$.checks',json(?))
        WHERE id=?",params![delivery.to_string(),field(&proof,"snapshot_id")?,
        json!([{"name":"acceptance","status":"passed","required":true}]).to_string(),work])?;
    for prior in followup::earlier(db, run, field(task, "session_id")?)? {
        let mut earlier = task.clone();
        earlier["source_input_id"] = prior["input_id"].clone();
        let mut response = out.clone();
        response["instruction"] = prior["message_id"].clone();
        bind(db, &earlier, &prior["mandate"], &proof, &response, &report)?;
    }
    bind(db, task, &cfg["mandate"], &proof, &out, &report)?;
    handoffs::published(db, req, task, &proof, &out)?;
    confirm_readers(db, task, &proof)?;
    complete(db, req, goal)?;
    Ok(())
}

pub(crate) fn transition(db: &Connection, req: &Call, run: &Value, cfg: &Value) -> Result<()> {
    let work = field(&run["execution_limit"], "work_item_id")?;
    let task = tasks::get(db, work)?;
    if task["run_id"] != run["id"] || task["management_state"] != "managed" {
        return Ok(());
    }
    let goal = field(&task, "objective_id")?;
    let status = field(run, "status")?;
    let mut source = copy(run, &["id", "generation", "version", "session_id"]);
    source["kind"] = json!("run");
    source["task_id"] = json!(work);
    source["workspace_id"] = task["workspace_id"].clone();
    source["workspace_name"] = task["workspace_name"].clone();
    source["run_id"] = run["id"].clone();
    match status {
        "succeeded" => match acceptance::live(db, run, cfg) {
            Ok(()) => close(db, req, &task, cfg)?,
            Err(error) if error.status < 500 => {
                db.execute("UPDATE zeek_hyper_work_items SET version=version+1,detail_json=json_set(detail_json,
                    '$.closure','incomplete','$.reason','assignment_scope_changed') WHERE id=?",[work])?;
                notices::publish(db, req, goal, "blocked", work, "pending", &[source])?;
            }
            Err(error) => return Err(error),
        },
        "waiting_input" | "waiting_approval" => {
            let (name, purpose) = if status == "waiting_input" {
                ("questions", "question")
            } else {
                ("approvals", "approval")
            };
            for subject in task["execution"][name].as_array().into_iter().flatten() {
                source["id"] = subject["id"].clone();
                source["version"] = subject["version"].clone();
                source["kind"] = json!(purpose);
                notices::publish(
                    db,
                    req,
                    goal,
                    purpose,
                    field(subject, "id")?,
                    "pending",
                    &[source.clone()],
                )?;
            }
        }
        "failed" | "cancelled" | "paused" | "recovery_required" => {
            source["label"] = run["reason"].clone();
            if matches!(status, "failed" | "cancelled") {
                db.execute("UPDATE zeek_hyper_work_items SET version=version+1,detail_json=json_set(detail_json,
                    '$.closure','incomplete','$.reason',?) WHERE id=?",params![run["reason"].as_str(),work])?;
            }
            notices::publish(
                db,
                req,
                goal,
                "blocked",
                work,
                if status == "cancelled" {
                    "recorded"
                } else {
                    "pending"
                },
                &[source],
            )?;
        }
        _ => {}
    }
    if matches!(status, "succeeded" | "failed" | "cancelled") {
        followup::advance(db, req, work)?;
        settled(db, req, goal)?;
    }
    event(
        db,
        req,
        "hyper.task.changed",
        json!({"objective_id":goal,"task_id":work,"status":status}),
    )?;
    objectives::changed(db, req, goal)?;
    Ok(())
}

// A live transfer leaves the private configuration and its hash untouched.
// Only its authenticated adoption for this exact generation may supply the
// effective mandate. A stale transfer suppresses the summary, not settlement.
fn adopted(db: &Connection, row: &rusqlite::Row<'_>, goal: &str, input: &str) -> Result<bool> {
    let run: Value = serde_json::from_str(&row.get::<_, String>(14)?)?;
    let mut cfg: Value = serde_json::from_str(&row.get::<_, String>(15)?)?;
    if run["config_digest"] != crate::conversations::digest(&cfg)?
        || run["id"] != row.get::<_, String>(4)?
        || run["generation"] != row.get::<_, i64>(6)?
        || run["session_id"] != row.get::<_, String>(3)?
        || !cfg["execution_limit"].is_null()
    {
        return Ok(false);
    }
    if let Err(err) = handover::restore(db, &run, &mut cfg) {
        return if err.status == 403 {
            Ok(false)
        } else {
            Err(err)
        };
    }
    let grant = &cfg["mandate"];
    Ok(grant["objective_id"] == goal
        && grant["input_id"] == input
        && grant["task_id"] == row.get::<_, String>(0)?
        && grant["workspace_id"] == row.get::<_, String>(1)?
        && grant["location_epoch"] == row.get::<_, i64>(16)?)
}

/// An ordinary summary records terminal execution. Only verified deliveries
/// can publish a formal result, evidence, or a dependency release.
pub(super) fn settled(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    // A draft's Goal setting applies to new work only. Adopted tasks keep
    // their own frozen strategy, checked below for every participating run.
    let Some((revision,input,ordinary))=db.prepare_cached(
        "SELECT g.input_revision,i.id,
           coalesce(json_extract(i.request_json,'$.execution_settings.verification_strategy'),'standard')='standard'
         FROM zeek_hyper_objectives g
         JOIN zeek_hyper_inputs i ON g.id=i.objective_id AND i.input_revision=g.input_revision
         JOIN zeek_hyper_conversations c ON c.id=g.conversation_id AND c.deleted_at IS NULL
         WHERE g.id=? AND g.intent='active' AND g.review_required=0 AND i.issuer_kind='user'
           AND json_extract(i.planning_json,'$.status')='proposed'"
    )?.query_row([goal],|r|Ok((r.get::<_,i64>(0)?,r.get::<_,String>(1)?,r.get::<_,bool>(2)?))).optional()?else{return Ok(())};
    let mut select=db.prepare_cached(
        "SELECT t.id,t.workspace_id,w.display_name,t.session_id,r.id,r.status,r.generation,t.intent,t.management_state,
           d.decision,m.id,
           c.digest=json_extract(r.snapshot_json,'$.config_digest')
            AND json_extract(r.snapshot_json,'$.execution_limit.work_item_id')=t.id
            AND (json_extract(c.snapshot_json,'$.mandate') IS NULL OR (
               json_extract(r.snapshot_json,'$.execution_limit.mandate_id')=json_extract(c.snapshot_json,'$.mandate.id')
               AND json_extract(c.snapshot_json,'$.mandate.task_id')=t.id
               AND json_extract(c.snapshot_json,'$.mandate.objective_id')=?1
               AND json_extract(c.snapshot_json,'$.mandate.input_id')=?2
               AND json_extract(c.snapshot_json,'$.mandate.workspace_id')=w.id
               AND json_extract(c.snapshot_json,'$.mandate.location_epoch')=w.location_epoch))
            AND json_extract(c.snapshot_json,'$.verification_policy.strategy')='standard'
            AND coalesce(json_extract(v.snapshot_json,'$.verification_policy.strategy'),'standard')='standard'
            AND x.status='settled',
           w.id IS NOT NULL AND (t.session_id IS NULL OR s.id IS NOT NULL) AND t.intent<>'paused'
            AND coalesce(json_extract(t.detail_json,'$.legacy'),0)=0
            AND coalesce(json_extract(t.detail_json,'$.requested_settings.verification_strategy'),'standard')='standard',
           json_extract(t.detail_json,'$.delivery.message_digest')=m.content_digest
            AND json_extract(t.detail_json,'$.delivery.message_version')=m.version
            AND json_extract(t.detail_json,'$.delivery.message_id')=m.id,
           CASE WHEN json_extract(c.snapshot_json,'$.mandate') IS NULL THEN r.snapshot_json END,
           CASE WHEN json_extract(c.snapshot_json,'$.mandate') IS NULL THEN c.snapshot_json END,
           w.location_epoch,m.version,m.content_digest
         FROM zeek_hyper_targets p
         LEFT JOIN zeek_hyper_work_items t ON t.id=p.work_item_id AND t.objective_id=p.objective_id
            AND t.source_input_id=p.input_id AND t.input_revision=?3
         LEFT JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
            AND w.archived_at IS NULL AND w.deleted_at IS NULL
         LEFT JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=w.id AND s.deleted_at IS NULL AND s.archived_at IS NULL
         LEFT JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=s.id
         LEFT JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
         LEFT JOIN zeek_developments v ON v.id=t.development_id AND v.session_id=s.id
         LEFT JOIN zeek_development_executions x ON x.run_id=r.id AND x.development_id=v.id
         LEFT JOIN zeek_run_dispositions d ON d.run_id=r.id AND d.generation=r.generation AND d.config_digest=c.digest
         LEFT JOIN zeek_messages m ON m.id=json_extract(d.details_json,'$.final_message_id')
            AND m.turn_id=r.turn_id AND m.owner_session_id=s.id AND m.role='assistant' AND m.status='completed'
         WHERE p.objective_id=?1 AND p.input_id=?2 ORDER BY p.proposal_index"
    )?;
    let mut rows = select.query(params![goal, &input, revision])?;
    let mut identity = Vec::new();
    let mut results = Vec::new();
    let mut replies = Vec::new();
    let mut seen = BTreeSet::new();
    while let Some(row) = rows.next()? {
        let Some(id) = row.get::<_, Option<String>>(0)? else {
            return Ok(());
        };
        if !row.get::<_, Option<bool>>(12)?.unwrap_or(false) {
            return Ok(());
        }
        if !seen.insert(id.clone()) {
            continue;
        }
        let run: Option<String> = row.get(4)?;
        let status: Option<String> = row.get(5)?;
        let intent: String = row.get(7)?;
        let managed: String = row.get(8)?;
        let session: Option<String> = row.get(3)?;
        if let Some(run) = run.as_deref() {
            if !matches!(
                status.as_deref(),
                Some("succeeded" | "failed" | "cancelled")
            ) || row.get::<_, Option<bool>>(11)? != Some(true)
                || (row.get_ref(14)? != rusqlite::types::ValueRef::Null
                    && !adopted(db, row, goal, &input)?)
            {
                return Ok(());
            }
            match crate::effects::ensure_settled(db, Some(run), None) {
                Ok(()) => {}
                Err(e) if e.status == 409 => return Ok(()),
                Err(e) => return Err(e),
            }
        } else if session.is_some() || intent != "stopped" {
            return Ok(());
        }
        let mut result = json!({"task_id":id,"workspace_id":row.get::<_,String>(1)?,
            "workspace_name":row.get::<_,String>(2)?,"session_id":session,"status":"incomplete"});
        if intent != "stopped" && managed == "managed" {
            let decision: Option<String> = row.get(9)?;
            match status.as_deref() {
                Some("failed") => {
                    result["status"] = json!("failed");
                    if let Some(issue @ ("failed" | "blocked")) = decision.as_deref() {
                        result["verification_status"] = json!("incomplete");
                        result["verification_issue"] = json!(issue);
                    }
                }
                Some("succeeded") if row.get::<_, Option<String>>(10)?.is_some() => {
                    result["status"] = json!("completed");
                    result["verification_status"] = json!(match decision.as_deref() {
                        Some("verified") if row.get::<_, Option<bool>>(13)? == Some(true) =>
                            "completed",
                        Some("not_required") if row.get::<_, Option<bool>>(13)? == Some(true) =>
                            "not_applicable",
                        _ => "incomplete",
                    });
                }
                _ => {}
            }
        }
        if result["verification_status"] == "not_applicable" && replies.len() < 3 {
            let mut source = copy(
                &result,
                &["workspace_id", "workspace_name", "session_id", "task_id"],
            );
            source["kind"] = json!("message");
            source["id"] = json!(row.get::<_, String>(10)?);
            source["version"] = json!(row.get::<_, i64>(17)?);
            source["digest"] = json!(row.get::<_, String>(18)?);
            source["run_id"] = json!(run);
            source["generation"] = json!(row.get::<_, i64>(6)?);
            replies.push(source);
        }
        identity.push(json!([
            id,
            run,
            row.get::<_, Option<i64>>(6)?,
            status,
            intent,
            managed
        ]));
        results.push(result);
    }
    if results.is_empty()
        || (!ordinary && replies.is_empty())
        || !handoffs::ready_to_close(db, goal)?
    {
        return Ok(());
    }
    // A mixed batch can finish only after every assigned item has its own
    // matching response. Keep formal completion (summary_json) separate.
    if results
        .iter()
        .any(|r| r["verification_status"] == "not_applicable")
        && results.iter().all(|r| {
            r["status"] == "completed"
                && matches!(
                    r["verification_status"].as_str(),
                    Some("completed" | "not_applicable")
                )
        })
    {
        db.execute(
            "UPDATE zeek_hyper_objectives SET closure='completed'
             WHERE id=?1 AND input_revision=?2 AND closure='open' AND summary_json IS NULL
             AND NOT EXISTS(SELECT 1 FROM zeek_hyper_dependencies WHERE objective_id=?1)
             AND NOT EXISTS(SELECT 1 FROM zeek_hyper_work_items WHERE objective_id=?1
                AND (management_state<>'managed' OR intent<>'active'
                    OR json_extract(detail_json,'$.closure') IS NOT 'completed'))
             AND NOT EXISTS(SELECT 1 FROM zeek_hyper_requirements h WHERE h.objective_id=?1
                AND h.required=1 AND h.state NOT IN ('local_verified','joint_verified','replaced')
                AND NOT (h.state='awaiting_evidence' AND json_array_length(h.detail_json,'$.participants') IS 1
                    AND EXISTS(SELECT 1 FROM zeek_hyper_work_items t WHERE t.id=h.owner_task_id
                        AND t.objective_id=h.objective_id AND t.input_revision>=h.input_revision
                        AND json_extract(t.detail_json,'$.delivery.verification_status')='not_applicable')))",
            params![goal,revision],
        )?;
    }
    notices::summary(
        db,
        req,
        goal,
        revision,
        &Value::Array(identity),
        &results,
        &replies,
    )
}
