//! Retain old outcomes as historical views. A status field on its own
//! never establishes a verified original, process or local result.
use super::*;
mod distributed;
#[cfg(test)]
mod prior;
mod receipts;

#[cfg(test)]
#[test]
fn archived_joint_duty_still_demands_a_joint_receipt() -> Result<()> {
    use sha2::{Digest, Sha256};
    let db = Connection::open_in_memory()?;
    db.execute_batch(crate::hyper::SCHEMA)?;
    db.execute_batch("CREATE TABLE zeek_history_rows(ordinal INTEGER PRIMARY KEY,table_name,entity_json,digest);
        INSERT INTO zeek_hyper_conversations(id,title,created_at,updated_at) VALUES('c','Review','t','t');
        INSERT INTO zeek_hyper_objectives(id,conversation_id,version,title,created_at,updated_at,intent,closure,
            control_epoch,context_epoch,input_revision,requirements_revision,review_required)
            VALUES('g','c',1,'Review','t','t','active','open',1,1,1,1,1);
        INSERT INTO zeek_hyper_inputs(id,objective_id,input_revision,issuer_kind,text,request_json,created_at,delivery_json)
            VALUES('i','g',1,'user','Verify','{}','t','{}');")?;
    for k in 0..2 {
        db.execute(
            "INSERT INTO zeek_hyper_targets(id,objective_id,input_id,proposal_index,detail_json)
              VALUES(?,'g','i',?,?)",
            params![
                format!("target{k}"),
                k,
                json!({"work_item_id":null}).to_string()
            ],
        )?;
    }
    let span=json!({"source_input_id":"i","objective_id":"g","plan_revision":1,
        "source_revision":1,"start_offset":0,"end_offset":6,"owner_index":0,"participant_indices":[0,1],
        "joint_required":1}).to_string();
    db.execute(
        "INSERT INTO zeek_history_rows(table_name,entity_json,digest)
        VALUES('zeek_hyper_source_spans',?,?)",
        params![span, hex::encode(Sha256::digest(&span))],
    )?;
    restore(&db, &mut BTreeSet::new())?;
    let separate: bool = db.query_row(
        "SELECT json_extract(detail_json,'$.separate_acceptance')
        FROM zeek_hyper_requirements WHERE source_input_id='i'",
        [],
        |r| r.get(0),
    )?;
    assert!(!separate);
    Ok(())
}

struct Bound {
    proof: Value,
    reference: Value,
    summary: Value,
    citations: bool,
    peers: Vec<Value>,
}
fn verify(
    db: &Connection,
    goal: &str,
    proof: &Value,
    label: &distributed::Label,
) -> Result<Option<Bound>> {
    if !proof.is_object() || proof["joint"].is_object() {
        return Ok(None);
    }
    let source:Option<(String,String,String,String)>=db.prepare_cached(
       "SELECT r.snapshot_json,r.session_id,w.id,w.display_name
        FROM zeek_hyper_work_items t JOIN zeek_workspaces w ON t.workspace_id=w.id
        JOIN zeek_runs r ON t.run_id=r.id AND r.session_id=t.session_id
        JOIN zeek_sessions s ON s.id=r.session_id AND s.workspace_id=w.id
        JOIN zeek_copy_snapshot_cursors c ON c.working_copy_id=s.working_copy_id
        JOIN zeek_snapshots a ON a.id=c.snapshot_id AND a.workspace_id=w.id
        JOIN zeek_messages m ON m.turn_id=r.turn_id AND m.owner_session_id=r.session_id
        JOIN zeek_session_messages l ON l.message_id=m.id AND l.session_id=r.session_id
        WHERE t.id=? AND t.objective_id=? AND t.management_state='managed'
         AND w.deleted_at IS NULL AND s.deleted_at IS NULL AND s.archived_at IS NULL
         AND r.id=? AND r.status='succeeded' AND r.generation=?
         AND c.effect_epoch=c.snapshot_epoch AND a.id=? AND json_extract(a.snapshot_json,'$.manifest.digest')=?
         AND m.role='assistant' AND m.status='completed' AND m.id=? AND m.version=? AND m.content_digest=?
         AND (l.frozen_version IS NULL OR l.frozen_version=m.version)")?
        .query_row(params![proof["task_id"].as_str(),goal,proof["run_id"].as_str(),proof["generation"].as_i64(),
            proof["snapshot_id"].as_str(),proof["snapshot_digest"].as_str(),proof["message_id"].as_str(),
            proof["message_version"].as_i64(),proof["message_digest"].as_str()],
            |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional()?;
    let Some((raw, session, workspace, name)) = source else {
        return Ok(None);
    };
    let run: Value = serde_json::from_str(&raw)?;
    let phases = run["phases"].as_array().ok_or_else(bad)?;
    let Some(verified) = phases
        .iter()
        .rev()
        .find(|p| p["phase"] == "verify" && p["generation"] == proof["generation"])
    else {
        return Ok(None);
    };
    let delivery = &phases.last().ok_or_else(bad)?["details"]["delivery"];
    let snap = &verified["details"]["snapshot"];
    let item = &verified["details"]["reports"][field(proof, "check")?];
    let report = &item["report"];
    if delivery["final_message_id"] != proof["message_id"]
        || delivery["final_message_version"] != proof["message_version"]
        || delivery["final_message_digest"] != proof["message_digest"]
        || verified["status"] != "completed"
        || item["required"] != true
        || item["stale"] == true
        || item["snapshot"] != *snap
        || snap["snapshot_id"] != proof["snapshot_id"]
        || snap["digest"] != proof["snapshot_digest"]
        || item["configuration_digest"] != run["config_digest"]
        || report["status"] != "passed"
    {
        return Ok(None);
    }
    let claims = report["acceptance_items"].as_array().ok_or_else(bad)?;
    let mut matching = claims.iter().filter(|v| label.matches(v));
    let Some(claim) = matching.next() else {
        return Ok(None);
    };
    if claim["status"] != "passed"
        || matching.any(|v| v["status"] != "passed")
        || claim["process_ids"] != proof["process_ids"]
    {
        return Ok(None);
    }
    let pids = proof["process_ids"].as_array().ok_or_else(bad)?;
    if pids.is_empty() {
        let key = digest(&json!([claim["requirement"], claim["evidence"]]))?;
        if claim["evidence_kind"] != "inspection"
            || !item["inspections"][key].as_array().is_some_and(|paths| {
                !paths.is_empty()
                    && paths
                        .iter()
                        .all(|p| p.as_str().is_some_and(|s| !s.is_empty()))
            })
        {
            return Ok(None);
        }
    }
    for id in pids {
        let mut matched = item["receipts"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|r| r["process_id"] == *id);
        let Some(receipt) = matched.next() else {
            return Ok(None);
        };
        if matched.next().is_some() || !receipts::backed(db, &run, snap, receipt)? {
            return Ok(None);
        }
    }
    let summary = if report["summary"].is_string()
        && proof["summary_digest"] == digest(&report["summary"])?
    {
        report["summary"].clone()
    } else {
        Value::Null
    };
    let reference = json!({"id":proof["message_id"],"kind":"delivery","version":proof["message_version"],
            "digest":proof["message_digest"],"workspace_id":workspace,"workspace_name":name,
            "task_id":proof["task_id"],"session_id":session,"run_id":proof["run_id"],"generation":proof["generation"]});
    let mut data = copy(
        proof,
        &[
            "task_id",
            "run_id",
            "generation",
            "snapshot_id",
            "snapshot_digest",
            "message_id",
            "message_version",
            "message_digest",
            "check",
            "process_ids",
            "summary_digest",
        ],
    );
    data["session_id"] = json!(session);
    Ok(Some(Bound {
        proof: data,
        reference,
        summary,
        citations: item["source_citations_verified"] == true,
        peers: vec![],
    }))
}

struct Passage {
    value: Value,
    proof: Value,
    bound: Option<Bound>,
}

type Passages = BTreeMap<(String, i64, i64), Passage>;

fn passage(db: &Connection, span: &Value, all: &mut Passages) -> Result<()> {
    let goal = field(span, "objective_id")?;
    let input = field(span, "source_input_id")?;
    let start = int(span, "start_offset")?;
    let end = int(span, "end_offset")?;
    if start < 0 || end <= start {
        return Err(bad());
    }
    let original: String = db
        .prepare_cached("SELECT text FROM zeek_hyper_inputs WHERE id=? AND objective_id=?")?
        .query_row([input, goal], |r| r.get(0))?;
    if end as usize > original.chars().count() {
        return Err(bad());
    }
    let text = original
        .chars()
        .skip(start as usize)
        .take((end - start) as usize)
        .collect::<String>();
    let revision = span["plan_revision"].as_i64().filter(|&v| v > 0);
    let mut participants = vec![];
    let mut owner = None;
    let indices = decode(&span["participant_indices"])?;
    let indices = indices.as_array().ok_or_else(bad)?;
    if revision.is_none()
        && (!span["plan_revision"].is_null()
            || !indices.is_empty()
            || !span["owner_index"].is_null()
            || !decode(&span["evidence"])?.is_null()
            || flag(span, "joint_required"))
    {
        return Err(bad());
    }
    let mut receivers = BTreeMap::new();
    for pos in indices {
        let target:Option<String>=db.prepare_cached("SELECT t.detail_json FROM zeek_hyper_targets t
          JOIN zeek_hyper_inputs i ON t.input_id=i.id WHERE t.objective_id=? AND i.input_revision=? AND t.proposal_index=?")?
          .query_row(params![goal,revision,pos.as_i64()],|r|r.get(0)).optional()?;
        let Some(raw) = target else { continue };
        let item: Value = serde_json::from_str(&raw)?;
        if span["owner_index"] == *pos {
            owner = item["work_item_id"].as_str().map(String::from)
        }
        if let Some(task) = item["work_item_id"].as_str() {
            receivers.insert(pos.as_i64().ok_or_else(bad)?, task.to_owned());
        }
        participants.push(
            json!({"task_id":item["work_item_id"],"outcome":item["outcome"],
            "workspace_name":item["workspace"]["name"],"workspace_id":item["workspace"]["id"]}),
        );
    }
    let proof = decode(&span["evidence"])?;
    let separate = indices.len() > 1 && !flag(span, "joint_required");
    let bound = if proof.is_object()
        && proof["task_id"] == json!(owner)
        && owner.is_some()
        && !flag(span, "joint_required")
        && !indices.is_empty()
        && receivers.len() == indices.len()
    {
        let sources = distributed::Sources {
            goal,
            input,
            start,
            end,
            text: &text,
            original: &original,
            participants: &participants,
        };
        sources.validate(db, &receivers, &proof, int(span, "owner_index")?)?
    } else {
        None
    };
    let state = if bound.is_some() {
        "local_verified"
    } else if proof.is_object() {
        "evidence_stale"
    } else if span["owner_index"].is_null() {
        "unassigned"
    } else if owner.is_none() {
        "awaiting_workspace"
    } else if flag(span, "joint_required") {
        "joint_evidence_required"
    } else {
        "awaiting_evidence"
    };
    let mut doc = json!({"text":text,"participants":participants,"separate_acceptance":separate});
    if let Some(v) = &bound {
        doc["evidence"] = v.proof.clone();
        if !v.peers.is_empty() {
            doc["peer_evidence"] = json!(v.peers);
        }
    }
    let id = format!("passage-{input}-{start}-{end}");
    db.execute("INSERT INTO zeek_hyper_requirements(id,objective_id,input_revision,source_input_id,start,end,
        required,state,owner_task_id,detail_json) VALUES(?,?,?,?,?,?,1,?,?,?)",
        params![id,goal,int(span,"source_revision")?,input,start,end,state,owner,doc.to_string()])?;
    all.insert(
        (input.into(), start, end),
        Passage {
            value: json!({"id":id,"objective":goal,"text":text}),
            proof,
            bound,
        },
    );
    Ok(())
}

/// A newer plan can split a former span without changing its original input.
/// Only a superseded delivery may use this fallback. It restores wording, never proof.
fn prior_wording(
    db: &Connection,
    goal: &str,
    version: i64,
    claims: i64,
    key: &(String, i64, i64),
    required: bool,
) -> Result<Value> {
    let (input, start, end) = key;
    if *start < 0 || end <= start {
        return Err(bad());
    }
    let wording: String = db
        .prepare_cached(
            "SELECT substr(i.text,?3+1,?4-?3) FROM zeek_hyper_inputs i
           JOIN zeek_hyper_objectives g ON g.id=i.objective_id
         WHERE i.id=?1 AND g.id=?2 AND i.issuer_kind='user' AND length(i.text)>=?4
           AND i.input_revision<=?5 AND g.input_revision>=?5 AND g.requirements_revision>=?6
           AND (g.input_revision>?5 OR g.requirements_revision>?6)
           AND EXISTS(SELECT 1 FROM zeek_hyper_requirements r WHERE r.objective_id=g.id
                AND r.source_input_id=i.id AND r.start<?4 AND r.end>?3)",
        )?
        .query_row(params![input, goal, start, end, version, claims], |r| {
            r.get(0)
        })
        .optional()?
        .ok_or_else(bad)?;
    if wording.trim().is_empty() {
        return Err(bad());
    }
    Ok(
        json!({"id":format!("passage-{input}-{start}-{end}"),"requirement":wording,"state":"evidence_stale",
            "required":required}),
    )
}

fn outcome(
    db: &Connection,
    goal: &str,
    version: i64,
    claims: i64,
    all: &Passages,
    r: &Value,
) -> Result<Value> {
    let key = (
        field(r, "source")?.to_owned(),
        int(r, "start")?,
        int(r, "end")?,
    );
    let Some(entry) = all.get(&key) else {
        return prior_wording(db, goal, version, claims, &key, r["required"] != false);
    };
    if entry.value["objective"] != goal {
        return Err(bad());
    }
    let mut result = json!({"id":entry.value["id"],"requirement":entry.value["text"],
        "required":r["required"]!=false,"state":"evidence_stale"});
    if let Some(source) = &entry.bound
        && digest(&entry.proof)? == r["proof_digest"]
        && ["message_id", "run_id", "generation"]
            .iter()
            .all(|k| entry.proof[k] == r[k])
    {
        result["state"] = json!("local_verified");
        result["reply"] = source.reference.clone();
        if !source.peers.is_empty() {
            result["peer_evidence"] = json!(source.peers);
        }
        for k in ["check", "snapshot_digest", "process_ids"] {
            result[k] = source.proof[k].clone();
        }
        if source.summary.is_string() {
            result["verification_summary"] = source.summary.clone();
            result["source_citations_verified"] = json!(source.citations);
        }
    }
    Ok(result)
}

pub(super) fn restore(db: &Connection, blockers: &mut BTreeSet<String>) -> Result<()> {
    let mut all = Passages::new();
    crate::history::retained(db, "zeek_hyper_source_spans", |s| passage(db, &s, &mut all))?;
    crate::history::retained(db, "zeek_hyper_notifications", |r| {
        if r["purpose"] != "final" || r["status"] != "published" {
            return Ok(());
        }
        let goal = field(&r, "objective_id")?;
        let id = field(&r, "id")?;
        let doc = decode(&r["source_refs"])?;
        let version = int(&doc, "input_revision")?;
        let claims = int(&doc, "requirements_revision")?;
        let mut results = vec![];
        for row in doc["outcomes"].as_array().ok_or_else(bad)? {
            if row["kind"] == "synthesis" {
                results.push(
                    json!({"id":format!("{id}:synthesis"),"state":"review_required",
                    "requirement":row["requirement"]}),
                );
            } else {
                results.push(outcome(db, goal, version, claims, &all, row)?)
            }
        }
        distributed::synthesis(db, goal, &doc["synthesis"], &mut results)?;
        let mut notice = json!({"id":id,"input_revision":version,"requirements_revision":claims,
            "outcome_count":results.len(),"published_at":r["updated_at"]});
        if let Some(summary) = results.iter().find_map(|v| v.get("synthesis")) {
            notice["synthesis"] = summary.clone();
        }
        db.execute("INSERT INTO zeek_hyper_deliveries(id,objective_id,input_revision,requirements_revision,
            notice_json,results_json) VALUES(?,?,?,?,?,?)",
            params![id,goal,version,claims,notice.to_string(),serde_json::to_string(&results)?])?;
        db.execute(
            "UPDATE zeek_hyper_inputs SET delivery_json=json_set(delivery_json,'$.completions',
            json_insert(coalesce(json_extract(delivery_json,'$.completions'),'[]'),'$[#]',json(?)))
            WHERE objective_id=? AND input_revision=?",
            params![notice.to_string(), goal, version],
        )?;
        let current = objectives::get(db, goal)?;
        if current["closure"] == "completed"
            && current["input_revision"] == version
            && current["requirements_revision"] == claims
        {
            if results.is_empty()
                || results.iter().any(|r| {
                    r["required"] != false
                        && !matches!(
                            r["state"].as_str(),
                            Some("local_verified" | "coordinator_verified")
                        )
                })
            {
                db.execute(
                    "UPDATE zeek_hyper_objectives SET review_required=1,restore_id='restore-'||id
                    WHERE id=?",
                    [goal],
                )?;
            } else {
                db.execute(
                    "UPDATE zeek_hyper_objectives SET summary_json=? WHERE id=?",
                    [&notice.to_string(), goal],
                )?;
            }
        }
        Ok(())
    })?;
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_hyper_objectives WHERE closure='completed'
        AND summary_json IS NULL AND review_required=0",
        )?
        .exists([])?
    {
        blockers.insert("missing_delivery_snapshot".into());
    }
    Ok(())
}
