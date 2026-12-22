//! A downstream dependency is released only by an evidence-bearing formal
//! result. An ambiguous designation never falls back to a text-only edge.
use super::*;

struct Output {
    task: String,
    run: String,
    generation: i64,
    session: String,
    workspace: String,
    proof: Value,
    message: Value,
    routes: Value,
}

fn output(db: &Connection, id: &str) -> Result<Option<Output>> {
    type Receipt = (String, i64, String, String, String, String, i64, String);
    let row:Option<Receipt>=db.prepare_cached(
        "SELECT r.id,r.generation,s.id,w.workspace_id,d.source_id,m.id,m.version,m.content_digest
         FROM zeek_hyper_work_items w JOIN zeek_runs r ON r.id=w.run_id AND r.session_id=w.session_id
          JOIN zeek_turns t ON t.id=r.turn_id AND t.effective_run_id=r.id
          JOIN zeek_sessions s ON s.id=r.session_id AND s.workspace_id=w.workspace_id
          JOIN zeek_workspaces b ON b.id=w.workspace_id AND b.location_epoch=json_extract(w.detail_json,'$.location_epoch')
          JOIN zeek_run_dispositions d ON d.run_id=r.id AND d.generation=r.generation AND d.decision='verified'
          JOIN zeek_messages m ON m.id=json_extract(d.details_json,'$.final_message_id')
              AND m.owner_session_id=s.id AND m.turn_id=t.id AND m.role='assistant' AND m.status='completed'
          JOIN zeek_hyper_instructions h ON h.work_item_id=w.id AND h.input_id=w.source_input_id AND h.run_id=r.id
         WHERE w.id=? AND w.management_state='managed' AND w.intent='active' AND r.status='succeeded'
           AND s.deleted_at IS NULL AND s.archived_at IS NULL AND b.deleted_at IS NULL AND b.archived_at IS NULL
           AND json_extract(w.detail_json,'$.closure')='completed'
           AND json_extract(w.detail_json,'$.delivery.message_id')=m.id
           AND json_extract(w.detail_json,'$.delivery.message_digest')=m.content_digest
           AND json_extract(w.detail_json,'$.delivery.message_version')=m.version
           AND EXISTS(SELECT 1 FROM zeek_hyper_local_checks c WHERE c.work_item_id=w.id AND c.run_id=r.id
               AND json_extract(c.receipt,'$.source')=d.source_id)"
    )?.query_row([id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?,r.get(6)?,r.get(7)?)))
        .optional()?;
    let Some((run, generation, session, workspace, version, message, rev, hash)) = row else {
        return Ok(None);
    };
    let proof = match verification::passed_document(db, &run, &version) {
        Ok(proof) => proof,
        Err(e) if e.status < 500 => return Ok(None),
        Err(e) => return Err(e),
    };
    let routes = match access::source_binding(db, &run) {
        Ok(source) => access::routes(&source)?,
        Err(e) if e.status < 500 => return Ok(None),
        Err(e) => return Err(e),
    };
    Ok(Some(Output {
        task: id.into(),
        run,
        generation,
        session,
        workspace,
        proof,
        routes,
        message: json!({"id":message,"version":rev,"digest":hash}),
    }))
}

fn ancestry(db: &Connection, source: &Output) -> Result<Value> {
    let mut grants = BTreeMap::new();
    let mut query=db.prepare_cached(
       "SELECT DISTINCT grant_id,grant_digest FROM zeek_hyper_handoff_reads WHERE run_id=? AND generation=?")?;
    let mut rows = query.query(params![source.run, source.generation])?;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let proof: String = row.get(1)?;
        let grant = access::current(db, &id)?;
        if digest(&grant) != proof {
            return Err(denied());
        }
        grants.insert(id, json!(proof));
        let original = grant["sources"].as_object().ok_or_else(denied)?;
        grants.extend(original.iter().map(|(k, v)| (k.clone(), v.clone())));
    }
    Ok(json!(grants))
}

fn confirmed(db: &Connection, source: &Output, path: &str) -> Result<Option<Value>> {
    let changes = execution::recorded_changes(db, &source.run)?;
    if changes["revision"] != source.proof["changes_revision"]
        || changes["unknown_operations"] != 0
        || changes["active_operations"] != 0
    {
        return Ok(None);
    }
    let Some(file) = changes["files"].as_array().into_iter().flatten().find(|v| {
        v["path"] == path
            && v["continuous"] == true
            && matches!(v["kind"].as_str(), Some("modify" | "add"))
            && v["after_artifact_id"].is_string()
            && v["after_hash"].is_string()
    }) else {
        return Ok(None);
    };
    let id = field(file, "after_artifact_id")?;
    let artifact = artifacts::get_for_session(db, id, &source.session)?;
    let origin = &artifact["origin"];
    if artifact["digest"] != file["after_hash"]
        || artifact["status"] != "ready"
        || origin["run_id"] != source.run
        || origin["session_id"] != source.session
    {
        return Ok(None);
    }
    let Some(op) = origin["operation_id"].as_str() else {
        return Ok(None);
    };
    let operation = crate::effects::get(db, op)?;
    let scope = &operation["execution_context"];
    if operation["status"]!="succeeded"||operation["run_id"]!=source.run||operation["generation"]!=source.generation
        || !scope["candidate_task_id"].is_null()||!db.prepare_cached(
        "SELECT 1 FROM zeek_sessions s JOIN zeek_effect_permits p ON p.permission_revision=s.permission_revision
             JOIN zeek_attempts a ON a.id=p.attempt_id AND a.status='succeeded' AND a.kind='tool'
            WHERE s.id=? AND s.working_copy_id=? AND p.operation_id=? AND a.run_id=?"
        )?.exists(params![source.session,scope["working_copy_id"].as_str(),op,source.run])?{
        return Ok(None);
    }
    let proved=match operation["normalized_action"]["tool"].as_str(){
        Some("write_file"|"edit_file")=>{
            let state=crate::effects::file_result(db,op)?;
            state["path"]==path&&state["after_artifact_id"]==id&&state["digest"]==artifact["digest"]
               &&origin["path"]==path && origin["file_state"]=="after"
        }
        Some("run_command") if origin["kind"]=="snapshot"&&origin["snapshot_role"]=="file"=>{
            db.prepare_cached(
                "SELECT 1 FROM zeek_capture_links c JOIN zeek_capture_changes f ON f.snapshot_id=c.snapshot_id
                  WHERE c.stage='after' AND c.operation_id=? AND c.run_id=? AND c.generation=?
                    AND c.snapshot_id=? AND f.path=? AND json_extract(f.file_json,'$.after_hash')=?"
            )?.exists(params![op,source.run,source.generation,origin["snapshot_id"].as_str(),path,
                field(&artifact,"digest")?])?
        }
        _=>false
    };
    Ok(proved.then_some(artifact))
}

struct Edge {
    id: String,
    upstream: String,
    downstream: String,
    purpose: String,
}
fn issue(
    db: &Connection,
    req: &Call,
    goal: &str,
    input: &Output,
    edge: &Edge,
) -> Result<Option<Value>> {
    let mut parts=db.prepare_cached(
       "SELECT r.id,r.version,r.path FROM zeek_hyper_file_edges e JOIN zeek_hyper_file_rules r ON r.id=e.rule_id
          JOIN zeek_workspaces p ON p.id=r.producer_workspace_id AND p.location_epoch=r.producer_epoch
          JOIN zeek_workspaces t ON t.id=r.recipient_workspace_id AND t.location_epoch=r.recipient_epoch
          JOIN zeek_hyper_work_items i ON i.id=?3 AND t.id=i.workspace_id AND i.source_input_id=r.input_id
         WHERE r.objective_id=?1 AND e.edge_id=?2 AND e.resolved=1 AND r.status='active'
            AND p.id=?4 AND r.origin_epoch=?5 AND p.archived_at IS NULL AND p.deleted_at IS NULL
            AND t.archived_at IS NULL AND t.deleted_at IS NULL"
    )?;
    let mut rows = parts.query(params![
        goal,
        edge.id,
        edge.downstream,
        input.workspace,
        req.epoch
    ])?;
    let Some(row) = rows.next()? else {
        return Ok(None);
    };
    let rule: String = row.get(0)?;
    let revision: u64 = row.get(1)?;
    let path: String = row.get(2)?;
    if rows.next()?.is_some() || !safe_file(&path) {
        return Ok(None);
    }
    let Some(meta) = confirmed(db, input, &path)? else {
        return Ok(None);
    };
    let sources = ancestry(db, input)?;
    let version: u64 = db.query_row(
        "SELECT coalesce(max(publication_version),0)+1 FROM zeek_hyper_file_grants
          WHERE rule_id=? AND edge_id=?",
        params![rule, edge.id],
        |r| r.get(0),
    )?;
    let id = new_id("handoff");
    let publication = new_id("publication");
    let hash = field(&meta, "digest")?;
    let snapshot = field(&input.proof, "snapshot_id")?;
    let artifact = field(&meta, "id")?;
    let op = field(&meta["origin"], "operation_id")?;
    let source = json!({"workspace_id":input.workspace,"session_id":input.session,"run_id":input.run,
        "generation":input.generation,"message_id":input.message["id"],"path":path,"digest":hash,"revalidated":false});
    let body = json!({"id":id,"rule_id":rule,"rule_version":revision,"publication_id":publication,
        "publication_version":version,"producer_task_id":input.task,"recipient_task_id":edge.downstream,
        "edge_id":edge.id,"objective_id":goal,"source":source,"purpose":edge.purpose,"path":path,"digest":hash,
        "byte_length":meta["byte_length"],"snapshot_id":snapshot,"snapshot_digest":input.proof["snapshot_digest"],
        "message_version":input.message["version"],"message_digest":input.message["digest"],
        "verified_by":input.proof["version"],"operation_id":op,"artifact_id":artifact,
        "routes":input.routes,"sources":sources});
    db.execute("INSERT INTO zeek_hyper_file_grants(id,rule_id,rule_version,edge_id,publication_id,publication_version,
            producer_item_id,recipient_item_id,run_id,generation,path,digest,byte_length,artifact_id,snapshot_id,
            operation_id,status,grant_json,grant_digest,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'active',?,?,?)",
        params![id,rule,revision,edge.id,publication,version,input.task,edge.downstream,input.run,input.generation,path,
            hash,unsigned(&meta,"byte_length")?,artifact,snapshot,op,body.to_string(),digest(&body),req.now])?;
    for (ancestor, proof) in sources.as_object().ok_or_else(denied)? {
        db.execute(
            "INSERT INTO zeek_hyper_file_ancestors(grant_id,source_id,digest) VALUES(?,?,?)",
            params![id, ancestor, proof.as_str()],
        )?;
    }
    for (kind, source) in [("artifact", artifact), ("snapshot", snapshot)] {
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
            VALUES(?,?,'hyper_grant',?,'User-designated handoff')",
            params![kind, source, id],
        )?;
    }
    Ok(Some(copy(
        &body,
        &["id", "path", "digest", "publication_version"],
    )))
}

fn ready(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    let mut pending=db.prepare_cached(
        "SELECT e.id,e.upstream,e.downstream,e.required_result FROM zeek_hyper_dependencies e
          JOIN zeek_hyper_work_items t ON t.id=e.downstream AND t.run_id IS NULL AND t.intent='active'
            AND t.management_state='managed' AND t.state='waiting_dependency'
          JOIN zeek_hyper_work_items p ON p.id=e.upstream AND p.management_state='managed' AND p.intent='active'
          JOIN zeek_runs x ON x.id=p.run_id AND x.status='succeeded'
          WHERE e.objective_id=? AND e.evidence_json IS NULL AND p.source_input_id=t.source_input_id
          ORDER BY t.ordinal,p.ordinal,e.id")?;
    let edges = pending
        .query_map([goal], |r| {
            Ok(Edge {
                id: r.get(0)?,
                upstream: r.get(1)?,
                downstream: r.get(2)?,
                purpose: r.get(3)?,
            })
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    let mut waiting = BTreeSet::new();
    let mut released = BTreeMap::new();
    for edge in edges {
        if !released.contains_key(&edge.upstream) {
            // A relay's local check does not attest it finished reading its
            // own inputs. Check those receipts before releasing any child.
            let source = if consumed(db, goal, Some(&edge.upstream))? {
                output(db, &edge.upstream)?
            } else {
                None
            };
            released.insert(edge.upstream.clone(), source);
        }
        let Some(from) = &released[&edge.upstream] else {
            continue;
        };
        let mut evidence = json!({"state":"available","run_id":from.run,"generation":from.generation,
            "source":from.proof["version"],"message":from.message,"snapshot_digest":from.proof["snapshot_digest"]});
        if db
            .prepare_cached("SELECT 1 FROM zeek_hyper_file_edges WHERE edge_id=?")?
            .exists([&edge.id])?
        {
            let Some(reference) = issue(db, req, goal, from, &edge)? else {
                continue;
            };
            evidence["handoff"] = reference;
        }
        db.execute("UPDATE zeek_hyper_dependencies SET evidence_json=? WHERE id=? AND evidence_json IS NULL",
            params![evidence.to_string(),edge.id])?;
        waiting.insert(edge.downstream);
    }
    for id in waiting {
        if db.execute("UPDATE zeek_hyper_work_items SET state='ready',version=version+1,ready_since=?
             WHERE id=?2 AND state='waiting_dependency' AND intent='active' AND management_state='managed'
              AND NOT EXISTS(SELECT 1 FROM zeek_hyper_dependencies WHERE downstream=?2 AND evidence_json IS NULL)",
             params![req.now,id])?==1{
            event(db,req,"hyper.dispatch.changed",json!({"objective_id":goal,"task_id":id,"state":"ready"}))?;
        }
    }
    Ok(())
}

pub(in crate::hyper) fn published(
    db: &Connection,
    req: &Call,
    task: &Value,
    proof: &Value,
    out: &Value,
) -> Result<()> {
    if task["run_id"] != proof["run_id"] || proof["version"] != out["source"] {
        return Err(denied());
    }
    joint::collect(db, req, task, proof)?;
    Ok(())
}

pub(in crate::hyper) fn reconcile(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    let parent = objectives::get(db, goal)?;
    if parent["review_required"] == true
        || parent["intent"] != "active"
        || parent["closure"] != "open"
    {
        return Ok(());
    }
    ready(db, req, goal)?;
    joint::promote(db, req, goal)
}

/// Do not trust an edge state set before a later revocation, a new attempt,
/// an incomplete page or a changed verification receipt.
pub(in crate::hyper) fn ready_to_close(db: &Connection, goal: &str) -> Result<bool> {
    consumed(db, goal, None)
}

pub(in crate::hyper) fn consumed(db: &Connection, goal: &str, task: Option<&str>) -> Result<bool> {
    let mut rows=db.prepare_cached(
       "SELECT e.upstream,e.evidence_json,t.run_id,x.generation FROM zeek_hyper_dependencies e
          JOIN zeek_hyper_work_items t ON t.id=e.downstream
          LEFT JOIN zeek_runs x ON x.id=t.run_id WHERE e.objective_id=?1 AND t.management_state='managed'
            AND (?2 IS NULL OR t.id=?2)")?;
    let mut data = rows.query(params![goal, task])?;
    while let Some(row) = data.next()? {
        let (Some(raw), Some(run)) = (
            row.get::<_, Option<String>>(1)?,
            row.get::<_, Option<String>>(2)?,
        ) else {
            return Ok(false);
        };
        let proof: Value = serde_json::from_str(&raw)?;
        let Some(producer) = output(db, &row.get::<_, String>(0)?)? else {
            return Ok(false);
        };
        if proof["source"] != producer.proof["version"]
            || proof["message"] != producer.message
            || proof["run_id"] != producer.run
            || proof["generation"] != producer.generation
        {
            return Ok(false);
        }
        if let Some(id) = proof["handoff"]["id"].as_str() {
            let Ok(grant) = access::current(db, id) else {
                return Ok(false);
            };
            if !access::complete(db, id, &digest(&grant), Some((&run, row.get(3)?)))? {
                return Ok(false);
            }
        }
    }
    Ok(true)
}
