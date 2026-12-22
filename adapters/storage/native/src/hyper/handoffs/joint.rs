//! Joint acceptance is bound to the actual adopted service, a receipt for
//! the complete granted file, and the latest host-observed browser exchange.
//! Independent local checks cannot substitute for the exchange or vice versa.
use super::*;

fn version(item: &Value) -> Value {
    let mut result = copy(
        item,
        &[
            "producer_task_id",
            "publication_id",
            "publication_version",
            "digest",
            "path",
        ],
    );
    result["handoff_id"] = item["id"].clone();
    result
}

fn service_version(db: &Connection, item: &Value, run: &str, generation: i64) -> Result<Value> {
    let receipt:String=db.prepare_cached(
       "SELECT h.id FROM zeek_hyper_handoff_reads h JOIN zeek_sessions s ON h.session_id=s.id
          AND s.permission_revision=h.permission_revision AND s.context_epoch=h.context_epoch
        JOIN zeek_runs r ON h.run_id=r.id AND h.generation=r.generation AND r.session_id=s.id AND r.turn_id=h.turn_id
        JOIN zeek_hyper_work_items w ON w.run_id=r.id AND w.session_id=s.id AND w.id=? AND w.management_state='managed'
        WHERE h.grant_id=? AND h.grant_digest=? AND h.run_id=? AND h.generation=? AND h.complete=1"
    )?.query_row(params![field(item,"recipient_task_id")?,field(item,"id")?,digest(item),run,generation],
       |r|r.get(0)).optional()?.ok_or_else(denied)?;
    let mut result = version(item);
    result["receipt_id"] = json!(receipt);
    let mut prior = vec![];
    for (source, hash) in item["sources"].as_object().ok_or_else(denied)? {
        let original = access::current(db, source)?;
        if digest(&original) != *hash {
            return Err(denied());
        }
        prior.push(version(&original));
    }
    if !prior.is_empty() {
        result["upstream"] = json!(prior);
    }
    crate::configuration::validate_api("HyperServiceVersion", &result)?;
    Ok(result)
}

/// The path may be renamed by the consumer, but the adopted bytes must match.
pub fn service_source(
    db: &Connection,
    lease: &Lease,
    mount: &Value,
    adopted_digest: &str,
) -> Result<Value> {
    execution::live_permission(db, lease)?;
    let grant = access::granted(db, lease, field(mount, "handoff_id")?)?;
    if grant["digest"] != adopted_digest
        || !field(&grant, "path")?.to_ascii_lowercase().ends_with(".py")
        || !safe_file(field(mount, "entry_path")?)
        || !field(mount, "entry_path")?
            .to_ascii_lowercase()
            .ends_with(".py")
    {
        return Err(denied());
    }
    service_version(db, &grant, &lease.run_id, lease.generation)
}

fn operation_bound(db: &Connection, op: &Value, attempt: &Value) -> Result<bool> {
    let result = &op["result"];
    let action = &op["normalized_action"];
    let mount = &action["arguments"]["service"];
    let joint = &result["report"]["joint"];
    let source = &attempt["source"];
    let context = &op["execution_context"];
    if action["tool"] != "run_browser"
        || action["arguments"]["entry_mode"] != "http"
        || !context["candidate_task_id"].is_null()
        || attempt["process_id"] != result["process_id"]
        || attempt["operation_id"] != op["id"]
        || attempt["run_id"] != op["run_id"]
        || attempt["generation"] != op["generation"]
        || attempt["snapshot_id"] != context["snapshot_id"]
        || attempt["snapshot_digest"] != context["manifest_digest"]
        || attempt["report_artifact_id"] != result["report_artifact_id"]
        || attempt["page_digest"] != joint["page_digest"]
        || source != &joint["source"]
        || source != &op["target"]["service_source"]
        || source["handoff_id"] != mount["handoff_id"]
        || joint["service_entry"] != mount["entry_path"]
        || joint["mount"] != mount["mount"]
        || !joint["checks"]
            .as_array()
            .is_some_and(|all| all.contains(&attempt["check"]))
    {
        return Ok(false);
    }
    let supported:bool=db.prepare_cached(
        "SELECT 1 FROM zeek_verification_evidence e JOIN zeek_processes p ON p.id=e.process_id
         AND p.operation_id=e.operation_id AND p.run_id=e.run_id AND p.status IN('exited','failed')
         JOIN zeek_browser_checkpoints b ON b.process_id=p.id AND b.state='finished'
         JOIN zeek_artifacts a ON a.id=json_extract(b.payload,'$.report_artifact_id')
         JOIN zeek_operations o ON o.id=e.operation_id AND o.generation=e.generation AND o.run_id=e.run_id
         WHERE e.operation_id=? AND e.process_id=? AND e.run_id=? AND e.generation=?
           AND a.id=? AND json_extract(a.snapshot_json,'$.origin.operation_id')=e.operation_id
           AND json_extract(a.snapshot_json,'$.origin.process_id')=e.process_id
           AND json_extract(a.snapshot_json,'$.status')='ready'
           AND json_extract(a.snapshot_json,'$.digest')=json_extract(b.payload,'$.report_digest')
           AND json_extract(b.payload,'$.report_digest')=?"
    )?.exists(params![field(op,"id")?,field(attempt,"process_id")?,field(attempt,"run_id")?,
        attempt["generation"].as_i64(),field(attempt,"report_artifact_id")?,digest(&result["report"])])?;
    Ok(supported)
}

fn checked(raw: &str, seal: &str) -> Result<Value> {
    let row: Value = serde_json::from_str(raw)?;
    if seal != digest(&row) {
        return Err(Error::unavailable());
    }
    Ok(row)
}

/// Called from the authoritative effect transaction after the normal F
/// evidence ledger accepted the exact command, scope and browser artifacts.
pub(crate) fn record(db: &Connection, req: &Call, lease: &Lease, op: &Value) -> Result<()> {
    let result = &op["result"];
    let observation = &result["report"]["joint"];
    if observation.is_null() {
        return Ok(());
    }
    let mount = &op["normalized_action"]["arguments"]["service"];
    let source = service_source(db, lease, mount, field(&observation["source"], "digest")?)?;
    let item = &lease.configuration["mandate"];
    let task = field(item, "task_id")?;
    let goal = field(item, "objective_id")?;
    let promises = item["source_passages"].as_array().ok_or_else(denied)?;
    let mut latest = BTreeMap::new();
    for check in observation["checks"].as_array().ok_or_else(denied)? {
        for promise in promises {
            if promise["text"] == check["requirement"]
                && promise["owner"] == true
                && promise["participants"]
                    .as_array()
                    .is_some_and(|v| v.len() > 1)
            {
                latest.insert(field(promise, "id")?, check);
            }
        }
    }
    for (id, check) in latest {
        if !db.prepare_cached(
            "SELECT 1 FROM zeek_hyper_requirements WHERE id=? AND objective_id=? AND owner_task_id=?
              AND source_input_id=? AND json_extract(detail_json,'$.text')=?
              AND coalesce(json_extract(detail_json,'$.separate_acceptance'),0)=0"
        )?.exists([id,goal,task,field(item,"input_id")?,field(check,"requirement")?])?{continue;}
        let entry = json!({"run_id":lease.run_id,"generation":lease.generation,"process_id":result["process_id"],
            "operation_id":op["id"],"snapshot_id":op["execution_context"]["snapshot_id"],
            "snapshot_digest":op["execution_context"]["manifest_digest"],"report_artifact_id":result["report_artifact_id"],
            "page_digest":observation["page_digest"],"source":source,"check":check});
        crate::configuration::validate_api("HyperJointAttempt", &entry)?;
        if !operation_bound(db, op, &entry)? {
            return Err(denied());
        }
        let n = db.execute(
            "INSERT INTO zeek_hyper_joint_attempts(task_id,run_id,operation_id,grant_id,receipt_id,
              requirement_id,snapshot_json,digest) VALUES(?,?,?,?,?,?,?,?)
              ON CONFLICT(operation_id,requirement_id) DO NOTHING",
            params![
                task,
                lease.run_id,
                field(op, "id")?,
                field(&source, "handoff_id")?,
                field(&source, "receipt_id")?,
                id,
                entry.to_string(),
                digest(&entry)
            ],
        )?;
        if n > 0 {
            db.execute(
                "UPDATE zeek_hyper_requirements SET detail_json=json_set(detail_json,
              '$.last_joint_attempt',json(?)) WHERE id=?",
                params![entry.to_string(), id],
            )?;
            event(
                db,
                req,
                "hyper.task.changed",
                json!({"task_id":task,"objective_id":goal}),
            )?;
        }
    }
    Ok(())
}

pub(super) fn attempts(db: &Connection, req: &Call) -> Result<Reply> {
    let task = path(req, "task_id")?;
    let owner = tasks::get(db, task)?;
    if query(req, "objective_id").is_some_and(|v| v != owner["objective_id"])
        || owner["management_state"] == "source_retired"
    {
        return Err(Error::missing());
    }
    let mut stmt=db.prepare_cached(
        "SELECT snapshot_json,digest FROM zeek_hyper_joint_attempts WHERE task_id=? ORDER BY ordinal DESC")?;
    let mut all = vec![];
    let mut rows = stmt.query([task])?;
    while let Some(row) = rows.next()? {
        all.push(checked(
            &row.get::<_, String>(0)?,
            &row.get::<_, String>(1)?,
        )?);
    }
    Ok(ok(page(db, req, all)?))
}

pub(in crate::hyper) fn covered(
    db: &Connection,
    id: &str,
    owner: &str,
    claim: &Value,
    local: &Value,
) -> Result<Option<Value>> {
    let run = field(local, "run_id")?;
    let generation = local["generation"].as_i64().ok_or_else(denied)?;
    let Some((raw,hash))=db.prepare_cached(
       "SELECT snapshot_json,digest FROM zeek_hyper_joint_attempts WHERE task_id=? AND run_id=? AND requirement_id=?
        ORDER BY ordinal DESC LIMIT 1"
    )?.query_row([owner,run,id],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?))).optional()?else{return Ok(None)};
    let row = checked(&raw, &hash)?;
    let op = crate::effects::get(db, field(&row, "operation_id")?)?;
    let check = &row["check"];
    let evidence = &row["source"];
    if op["status"] != "succeeded"
        || op["result"]["passed"] != true
        || row["generation"] != generation
        || check["requirement"] != claim["text"]
        || check["status"] != "passed"
        || check["value_confirmed"] != true
        || check["resource_confirmed"] != true
        || !local["process_ids"]
            .as_array()
            .is_some_and(|list| list.contains(&row["process_id"]))
        || !operation_bound(db, &op, &row)?
    {
        return Ok(None);
    }
    let Ok(source) = access::current(db, field(evidence, "handoff_id")?) else {
        return Ok(None);
    };
    if source["recipient_task_id"] != owner
        || service_version(db, &source, run, generation)? != *evidence
    {
        return Ok(None);
    }
    let mut used = BTreeSet::from([owner, field(evidence, "producer_task_id")?]);
    for link in evidence["upstream"].as_array().into_iter().flatten() {
        used.insert(field(link, "producer_task_id")?);
    }
    let peers = claim["participants"].as_array().ok_or_else(denied)?;
    if !peers
        .iter()
        .all(|peer| peer["task_id"].as_str().is_some_and(|id| used.contains(id)))
    {
        return Ok(None);
    }
    Ok(Some(row))
}

fn local(db: &Connection, id: &str, task: &str) -> Result<Option<Value>> {
    let row:Option<String>=db.prepare_cached(
        "SELECT c.receipt FROM zeek_hyper_local_checks c JOIN zeek_hyper_work_items t ON t.id=c.work_item_id
          JOIN zeek_runs r ON c.run_id=r.id AND c.run_id=t.run_id AND t.session_id=r.session_id
          WHERE c.requirement_id=? AND c.work_item_id=? AND t.intent='active'
            AND t.management_state='managed' AND r.status='succeeded'
            AND r.generation=json_extract(c.receipt,'$.evidence.generation')"
    )?.query_row([id,task],|r|r.get(0)).optional()?;
    let Some(raw) = row else { return Ok(None) };
    let receipt: Value = serde_json::from_str(&raw)?;
    let observation = &receipt["evidence"];
    if observation["task_id"] != task
        || verification::require_pass(
            db,
            field(observation, "run_id")?,
            field(&receipt, "source")?,
        )
        .is_err()
    {
        return Ok(None);
    }
    Ok(Some(receipt))
}

fn verify(
    db: &Connection,
    id: &str,
    owner: &str,
    claim: &mut Value,
) -> Result<Option<&'static str>> {
    let Some(mut receipt) = local(db, id, owner)? else {
        return Ok(None);
    };
    let evidence = &mut receipt["evidence"];
    if claim["separate_acceptance"] == true {
        let mut peers = vec![];
        for participant in claim["participants"].as_array().ok_or_else(denied)? {
            let peer = field(participant, "task_id")?;
            if peer == owner {
                continue;
            }
            let Some(mut local) = local(db, id, peer)? else {
                return Ok(None);
            };
            let mut row = local["evidence"].take();
            row["workspace_id"] = participant["workspace_id"].clone();
            row["workspace_name"] = participant["workspace_name"].clone();
            crate::configuration::validate_api("HyperWorkspaceEvidence", &row)?;
            peers.push(row);
        }
        if peers.is_empty() {
            return Ok(None);
        }
        claim["peer_evidence"] = json!(peers);
        return Ok(Some("local_verified"));
    }
    let Some(witness) = covered(db, id, owner, claim, evidence)? else {
        return Ok(None);
    };
    if evidence["joint"] != witness {
        evidence["joint"] = witness;
        claim["evidence"] = evidence.clone();
        db.execute("UPDATE zeek_hyper_local_checks SET receipt=? WHERE requirement_id=? AND work_item_id=?",
           params![receipt.to_string(),id,owner])?;
    }
    Ok(Some("joint_verified"))
}

pub(super) fn promote(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    let mut pending=db.prepare_cached(
        "SELECT id,owner_task_id,detail_json,state FROM zeek_hyper_requirements
          WHERE objective_id=? AND required=1 AND owner_task_id IS NOT NULL
           AND state IN('joint_evidence_required','joint_verified','local_verified','awaiting_evidence')
           AND json_array_length(detail_json,'$.participants')>1 ORDER BY ordinal")?;
    let items = pending
        .query_map([goal], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
                r.get::<_, String>(3)?,
            ))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (id, owner, raw, old) in items {
        let mut claim: Value = serde_json::from_str(&raw)?;
        let result = verify(db, &id, &owner, &mut claim)?;
        let state = if let Some(new) = result {
            new
        } else if matches!(old.as_str(), "local_verified" | "joint_verified") {
            claim
                .as_object_mut()
                .ok_or_else(denied)?
                .remove("peer_evidence");
            "evidence_stale"
        } else {
            continue;
        };
        if old != state {
            db.execute(
                "UPDATE zeek_hyper_requirements SET state=?,detail_json=? WHERE id=?",
                params![state, claim.to_string(), id],
            )?;
            event(
                db,
                req,
                "hyper.task.changed",
                json!({"objective_id":goal,"task_id":owner}),
            )?;
        }
    }
    Ok(())
}

pub(super) fn collect(db: &Connection, _req: &Call, task: &Value, proof: &Value) -> Result<()> {
    // Recheck that none of the owner's attempts were imported from an
    // unchecked process or another recipient before any publication.
    let mut stmt = db.prepare_cached(
        "SELECT a.snapshot_json,a.digest FROM zeek_hyper_joint_attempts a
        WHERE a.task_id=? AND a.run_id=?",
    )?;
    let mut rows = stmt.query([field(task, "id")?, field(proof, "run_id")?])?;
    while let Some(row) = rows.next()? {
        let result = checked(&row.get::<_, String>(0)?, &row.get::<_, String>(1)?)?;
        let op = crate::effects::get(db, field(&result, "operation_id")?)?;
        if !operation_bound(db, &op, &result)? {
            return Err(denied());
        }
    }
    Ok(())
}
