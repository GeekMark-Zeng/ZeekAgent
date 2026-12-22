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
        if doc["participants"] != claim["participants"]
            || doc["text"] != original
            || claim["owner"] != (owner == work)
        {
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
    notices::publish(db, req, goal, "final", &id, "recorded", &sources)
}

fn close(db: &Connection, req: &Call, task: &Value, cfg: &Value) -> Result<()> {
    let work = field(task, "id")?;
    let run = field(task, "run_id")?;
    let goal = field(task, "objective_id")?;
    let Some(out) = disposition(db, task)? else {
        return Err(conflict("missing_disposition"));
    };
    if out["decision"] != "verified" {
        return Err(conflict("no_final_verification"));
    }
    let proof = verification::passed_document(db, run, field(&out, "source")?)?;
    let report = reports::append(
        db,
        req,
        task,
        "delivery",
        &json!({"kind":"delivery","summary":out["answer"]}),
    )?;
    let mut delivery = copy(&out, &["message_id", "message_version", "message_digest"]);
    delivery["verification_status"] = json!("completed");
    let changes = execution::recorded_changes(db, run)?;
    delivery["file_count"] = json!(
        changes["files"]
            .as_array()
            .ok_or_else(Error::unavailable)?
            .len()
    );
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
        "succeeded" => close(db, req, &task, cfg)?,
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
