//! Public coordination receipts reference exactly what was selected. The
//! source endpoint omits message text. Only the scoped passages endpoint
//! resolves original text, and it always checks the source digest first.
use super::*;
use crate::conversations::digest;
use zeekagent_kernel::JobLease;

pub(super) fn user_source(id: &str, rev: i64, text: &str, cut: usize) -> Result<Value> {
    let excerpt = text.chars().take(cut).collect::<String>();
    let hash = digest(&json!(text))?;
    let mut row = json!({"kind":"user_input","resource_id":id,"version":rev,"digest":hash,
          "input_id":id,"input_revision":rev,"input_digest":hash,
          "policy_revision":1,"included":true,"has_planning_passages":true});
    if excerpt != text {
        row["start_offset"] = json!(0);
        row["end_offset"] = json!(excerpt.chars().count());
        row["projection_digest"] = json!(digest(&json!(excerpt))?);
    }
    Ok(row)
}

pub(super) fn record(
    db: &Connection,
    req: &Call,
    job: &JobLease,
    goal: &str,
    input: &str,
    sources: Vec<Value>,
) -> Result<()> {
    let info = objectives::get(db, goal)?;
    let p = &job.payload;
    let reference = field(p, "model_ref")?;
    let binding = providers::load_binding(db, None, reference)?;
    let mut row = json!({"id":new_id("decision"),"decision_id":input,"job_id":job.job_id,
        "kind":"planning","model_ref":reference,"provider_id":binding.source().id,
        "endpoint_ref":format!("sha256:{}",hex::encode(binding.fingerprint())),
        "input_revision":info["input_revision"],"context_epoch":info["context_epoch"],
        "control_epoch":info["control_epoch"],"requirements_revision":info["requirements_revision"],
        "source_count":sources.len(),"prepared_at":req.now});
    // A conversation creates its first instruction and receipt together on
    // publication. A restarted model attempt does not imply a prior input.
    // The pending-turn check and UNIQUE(job_id) still permit only one.
    match job.kind.as_str() {
        "hyper_conversation" => (),
        "hyper_coordination" if p["input_id"] == input && p["objective_id"] == goal => {}
        "hyper_review"
            if p["review_id"] == input
                && p["objective_id"] == goal
                && p["required_sources"].is_array() =>
        {
            row["kind"] = json!("report_review");
        }
        _ => return Err(conflict("coordination_context_changed")),
    }
    // Direct plans already own an input. Retain the original time and ID
    // on resume only when all selected sources and bindings still match.
    if job.kind != "hyper_conversation" && job.attempt > 1 {
        let saved = db
            .prepare_cached(
                "SELECT details_json FROM zeek_hyper_receipts
             WHERE job_id=? AND objective_id=? AND kind=?
               AND id=json_extract(details_json,'$.decision.id')
               AND created_at=json_extract(details_json,'$.decision.prepared_at')
               AND context_epoch=? AND input_revision=?",
            )?
            .query_row(
                params![
                    job.job_id,
                    goal,
                    row["kind"].as_str(),
                    info["context_epoch"].as_i64(),
                    info["input_revision"].as_i64()
                ],
                |record| record.get::<_, String>(0),
            )
            .optional()?;
        if let Some(raw) = saved {
            let existing: Value = serde_json::from_str(&raw)?;
            row["id"] = existing["decision"]["id"].clone();
            row["prepared_at"] = existing["decision"]["prepared_at"].clone();
            if existing != json!({"decision":row,"sources":sources}) {
                return Err(conflict("coordination_context_changed"));
            }
            return Ok(());
        }
        if job.payload.get("restart_after").is_some() {
            return Err(conflict("coordination_context_changed"));
        }
    }
    save(db, goal, &row, &sources)?;
    emit(
        db,
        req,
        "hyper.context.recorded",
        json!({
            "objective_id":goal, "decision_id":input, "context_epoch":row["context_epoch"]
        }),
        json!({"job_id":job.job_id}),
    )?;
    Ok(())
}

fn save(db: &Connection, goal: &str, decision: &Value, sources: &[Value]) -> Result<()> {
    if decision["source_count"] != sources.len() {
        return Err(invalid("context_source_count"));
    }
    let doc = json!({"decision":decision,"sources":sources});
    db.execute(
        "INSERT INTO zeek_hyper_receipts(id,objective_id,job_id,context_epoch,input_revision,
        created_at,kind,details_json) VALUES(?,?,?,?,?,?,?,?)",
        params![
            field(decision, "id")?,
            goal,
            field(decision, "job_id")?,
            decision["context_epoch"].as_i64(),
            decision["input_revision"].as_i64(),
            field(decision, "prepared_at")?,
            field(decision, "kind")?,
            doc.to_string()
        ],
    )?;
    Ok(())
}

pub(super) fn import_history(db: &Connection) -> Result<()> {
    let mut refs = std::collections::BTreeMap::<String, Vec<Value>>::new();
    crate::history::retained(db, "zeek_hyper_context_sources", |row| {
        let mut source: Value = serde_json::from_str(field(&row, "reference")?)?;
        if source["kind"] == "user_input" {
            source["has_planning_passages"] = json!(true)
        }
        refs.entry(field(&row, "receipt_id")?.into())
            .or_default()
            .push(source);
        Ok(())
    })?;
    crate::history::retained(db, "zeek_hyper_context_decisions", |row| {
        let doc = copy(
            &row,
            &[
                "id",
                "decision_id",
                "job_id",
                "kind",
                "model_ref",
                "provider_id",
                "endpoint_ref",
                "input_revision",
                "context_epoch",
                "control_epoch",
                "requirements_revision",
                "source_count",
                "prepared_at",
            ],
        );
        let items = refs.remove(field(&row, "id")?).unwrap_or_default();
        save(db, field(&row, "objective_id")?, &doc, &items)
    })?;
    if !refs.is_empty() {
        return Err(invalid("orphaned_coordination_receipt"));
    }
    Ok(())
}

fn clear(db: &Connection, req: &Call, goal: &str, doc: &Value) -> Result<Reply> {
    let epoch = doc["context_epoch"]
        .as_i64()
        .ok_or_else(Error::unavailable)?;
    version(req, epoch)?;
    db.execute(
        "UPDATE zeek_hyper_objectives SET context_epoch=context_epoch+1 WHERE id=?",
        [goal],
    )?;
    // Local questions and directory messages advance the input log without
    // advancing the active planning revision. Clear the entire visible log.
    db.execute("INSERT INTO zeek_hyper_context_resets(objective_id,first_input,first_turn)
         SELECT id,(SELECT coalesce(max(i.input_revision),g.input_revision)+1 FROM zeek_hyper_inputs i
            WHERE i.objective_id=g.id),(SELECT coalesce(max(ordinal),0)+1 FROM zeek_hyper_turns
            WHERE conversation_id=g.conversation_id) FROM zeek_hyper_objectives g WHERE id=?
            ON CONFLICT(objective_id) DO UPDATE SET first_input=excluded.first_input,first_turn=excluded.first_turn",
            [goal])?;
    let mut restarted = 0;
    if doc["intent"] == "active" && doc["review_required"] == false && config::enabled(db)? {
        let pending:Option<(String,i64)>=db.prepare_cached(
            "SELECT i.id,i.input_revision FROM zeek_hyper_inputs i JOIN zeek_jobs j
             ON j.id=json_extract(i.planning_json,'$.job_id') JOIN zeek_hyper_objectives g ON i.objective_id=g.id
             WHERE g.id=? AND i.input_revision=g.input_revision AND j.status IN('queued','running')
               AND json_extract(i.planning_json,'$.status') IN('queued','planning')")?
               .query_row([goal],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
        if let Some((input, revision)) = pending {
            jobs::queue(
                db,
                req,
                &json!({"objective_id":goal,"input_id":input,"input_revision":revision}),
            )?;
            restarted = 1;
        }
    }
    objectives::changed(db, req, goal)?;
    Ok(
        ok(json!({"objective_id":goal,"context_epoch":epoch+1,"restarted_decisions":restarted}))
            .version(epoch + 1),
    )
}

/// Only reuse the original user passage from a successful plan prepared
/// for this route. Local messages and restored history remain readable in
/// the UI without becoming instructions on a later request.
pub(super) fn prior(
    db: &Connection,
    job: &JobLease,
    goal: &str,
    first: i64,
    excluding: Option<&str>,
) -> Result<Vec<(String, i64, String)>> {
    let p = &job.payload;
    let mut stmt = db.prepare_cached(
        "SELECT i.id,i.input_revision,i.text,json_extract(c.details_json,'$.sources[0]')
         FROM zeek_hyper_inputs i
         JOIN zeek_jobs j ON j.id=json_extract(i.planning_json,'$.job_id')
           AND j.status='succeeded' AND j.kind IN ('hyper_coordination','hyper_conversation')
         JOIN zeek_hyper_receipts c ON c.job_id=j.id AND c.objective_id=i.objective_id
           AND c.input_revision=i.input_revision AND c.kind='planning'
         WHERE i.objective_id=?1 AND i.input_revision>=?2 AND i.id IS NOT ?3 AND i.issuer_kind='user'
           AND json_extract(i.request_json,'$.database_epoch')=?4 AND c.context_epoch=?5
           AND json_extract(i.request_json,'$.text')=i.text
           AND json_extract(j.payload_json,'$.model_ref')=?6 AND json_extract(j.payload_json,'$.fingerprint')=?7
           AND json_extract(c.details_json,'$.decision.model_ref')=?6
           AND json_extract(c.details_json,'$.decision.endpoint_ref')='sha256:'||?7
           AND json_extract(c.details_json,'$.decision.decision_id')=i.id
         ORDER BY i.input_revision DESC LIMIT 8",
    )?;
    let mut rows = stmt.query(params![
        goal,
        first,
        excluding,
        job.epoch,
        p["context_epoch"].as_i64(),
        field(p, "model_ref")?,
        field(p, "fingerprint")?
    ])?;
    let mut prior = Vec::new();
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let revision = row.get(1)?;
        let text: String = row.get(2)?;
        let source: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
        if user_source(&id, revision, &text, usize::MAX)? != source {
            return Err(conflict("coordination_context_changed"));
        }
        prior.push((id, revision, text));
    }
    Ok(prior)
}

pub(super) fn boundary(db: &Connection, id: &str) -> Result<(i64, i64)> {
    Ok(db
        .prepare_cached(
            "SELECT first_input,first_turn FROM zeek_hyper_context_resets WHERE objective_id=?",
        )?
        .query_row([id], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?
        .unwrap_or((1, 1)))
}

fn input(db: &Connection, goal: &str, source: &Value) -> Result<Option<String>> {
    let key = source["input_id"]
        .as_str()
        .or_else(|| source["resource_id"].as_str());
    let text: Option<String> = db
        .prepare_cached(
            "SELECT text FROM zeek_hyper_inputs WHERE objective_id=? AND id=? AND input_revision=?",
        )?
        .query_row(
            params![
                goal,
                key,
                source["input_revision"]
                    .as_i64()
                    .or_else(|| source["version"].as_i64())
            ],
            |r| r.get(0),
        )
        .optional()?;
    if let Some(s) = text {
        let hash = digest(&json!(s))?;
        if source["input_digest"]
            .as_str()
            .or_else(|| source["digest"].as_str())
            == Some(&hash)
        {
            return Ok(Some(s));
        }
    }
    Ok(None)
}

fn sources(db: &Connection, req: &Call, goal: &str, review: bool) -> Result<Reply> {
    let raw: String = db
        .prepare_cached(
            "SELECT details_json FROM zeek_hyper_receipts WHERE objective_id=? AND id=?",
        )?
        .query_row([goal, path(req, "receipt_id")?], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    let mut doc: Value = serde_json::from_str(&raw)?;
    let mut list: Vec<Value> = serde_json::from_value(doc["sources"].take())?;
    if req.operation == "listHyperContextSources" {
        for row in &mut list {
            let id = row["resource_id"].as_str();
            row["available"]=json!(match row["kind"].as_str(){
                Some("user_input")=>input(db,goal,row)?.is_some(),
                Some("memory") if !review =>
                    crate::memory::preference_available(db, &req.epoch, &doc["decision"], row)?,
                Some("file_handoff")=>!review && db.prepare_cached("SELECT 1 FROM zeek_hyper_file_rules
                    WHERE id=? AND objective_id=? AND status='active' AND version=? AND origin_epoch=?")?
                    .exists(params![id,goal,row["version"].as_i64(),req.epoch])?,
                Some("workspace_report")=>!review && db.prepare_cached("SELECT 1 FROM zeek_hyper_workspace_reports r
                    JOIN zeek_hyper_work_items t ON t.id=r.work_item_id AND t.management_state='managed'
                      AND t.intent<>'stopped' AND t.run_id=r.run_id
                    JOIN zeek_runs b ON b.id=t.run_id AND b.generation=r.generation AND b.session_id=t.session_id
                    JOIN zeek_turns v ON v.id=b.turn_id AND v.effective_run_id=b.id
                    JOIN zeek_sessions s ON s.id=b.session_id AND s.archived_at IS NULL AND s.deleted_at IS NULL
                    JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.archived_at IS NULL AND w.deleted_at IS NULL
                      AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
                    WHERE r.id=? AND r.objective_id=? AND json_extract(r.detail_json,'$.digest')=?")?
                    .exists(params![id,goal,row["digest"].as_str()])?,
                Some("work_item")=>db.prepare_cached("SELECT 1 FROM zeek_hyper_work_items WHERE id=? AND objective_id=?
                    AND management_state<>'source_retired'")?.exists(params![id,goal])?,
                Some("requirement")=>db.prepare_cached("SELECT 1 FROM zeek_hyper_requirements WHERE id=? AND objective_id=?")?
                    .exists(params![id,goal])?,
                Some("delivery")=>db.prepare_cached("SELECT 1 FROM zeek_hyper_deliveries WHERE id=? AND objective_id=?")?
                    .exists(params![id,goal])?,
                _=>false
            });
            if row["available"] == false {
                row.as_object_mut()
                    .ok_or_else(Error::unavailable)?
                    .remove("report");
            }
        }
        return Ok(ok(page(db, req, list)?));
    }
    let source = path(req, "input_id")?;
    let mut passages = vec![];
    let mut revision = Value::Null;
    let mut all = false;
    for row in list {
        if row["kind"] != "user_input"
            || row["included"] != true
            || (row["input_id"] != source && row["resource_id"] != source)
        {
            continue;
        }
        let text = input(db, goal, &row)?.ok_or_else(Error::missing)?;
        let length = text.chars().count();
        let start = row["start_offset"].as_u64().unwrap_or(0) as usize;
        let end = row["end_offset"]
            .as_u64()
            .map(|e| e as usize)
            .unwrap_or(length);
        if start >= end || end > length {
            return Err(conflict("invalid_context_source"));
        }
        revision = row["input_revision"]
            .as_i64()
            .map_or_else(|| row["version"].clone(), Value::from);
        all |= start == 0 && end == length;
        let fragment = text
            .chars()
            .skip(start)
            .take(end - start)
            .collect::<String>();
        passages.push(json!({"start":start,"end":end,"text":fragment}));
    }
    if passages.is_empty() {
        return Err(Error::missing());
    }
    let mut doc = page(db, req, passages)?;
    doc["input_id"] = json!(source);
    doc["input_revision"] = revision;
    doc["mode"] = json!(if all { "full" } else { "excerpts" });
    Ok(ok(doc))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let goal = path(req, "objective_id")?;
    let current = objectives::get(db, goal)?;
    match req.operation.as_str() {
        "clearHyperObjectiveContext" => return clear(db, req, goal, &current),
        "getHyperObjectiveContext" => (),
        _ => return sources(db, req, goal, current["review_required"] != false),
    }
    let mut stmt=db.prepare_cached("SELECT json_extract(details_json,'$.decision') FROM zeek_hyper_receipts
        WHERE objective_id=?1 AND (?2 IS NULL OR json_extract(details_json,'$.decision.decision_id')=?2)
        ORDER BY ordinal DESC")?;
    let mut rows = stmt.query(params![goal, query(req, "decision_id")])?;
    let mut entries = vec![];
    while let Some(r) = rows.next()? {
        entries.push(serde_json::from_str(&r.get::<_, String>(0)?)?)
    }
    let epoch = current["context_epoch"]
        .as_i64()
        .ok_or_else(Error::unavailable)?;
    let mut doc = page(db, req, entries)?;
    doc["objective_id"] = json!(goal);
    doc["database_epoch"] = json!(req.epoch);
    doc["context_epoch"] = json!(epoch);
    Ok(ok(doc).version(epoch))
}
