//! Validate each source under the latest routing and exact file grant. A
//! provider wrapper only preserves routes explicitly present on both sides.
use super::*;

type Routes = BTreeMap<String, String>;

fn route(routes: &mut Routes, model: &Binding) -> Result<()> {
    let root = model.source();
    let id = digest(&json!([
        root.id,
        root.version,
        root.workspace_id,
        model.definition().as_json()
    ]));
    if routes
        .insert(root.id.clone(), id.clone())
        .is_some_and(|old| old != id)
    {
        return Err(denied());
    }
    for child in model.dependencies().values() {
        route(routes, child)?;
    }
    Ok(())
}

pub(super) fn routes(binding: &Binding) -> Result<Value> {
    let mut selected = Routes::new();
    route(&mut selected, binding)?;
    Ok(json!(selected))
}

pub(super) fn permits(issued: &Value, current: &Value) -> bool {
    current.as_object().is_some_and(|received| {
        !received.is_empty()
            && received
                .iter()
                .all(|(k, v)| v.is_string() && issued[k] == *v)
    })
}

pub(super) fn source_binding(db: &Connection, run: &str) -> Result<Binding> {
    let raw:String=db.prepare_cached(
     "SELECT c.snapshot_json FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
        WHERE r.id=? AND json_extract(r.snapshot_json,'$.config_digest')=c.digest"
    )?.query_row([run],|r|r.get(0)).optional()?.ok_or_else(denied)?;
    let frozen: Value = serde_json::from_str(&raw)?;
    let model = providers::load_binding(
        db,
        frozen["workspace_id"].as_str(),
        field(&frozen, "model_ref")?,
    )?;
    if frozen["model_binding_digest"] != format!("sha256:{}", hex::encode(model.fingerprint()))
        || frozen["model_source_id"] != model.source().id
        || frozen["model_revision"] != model.source().version
    {
        return Err(denied());
    }
    Ok(model)
}

/// Report-derived facts may only use routes granted to both participants.
/// Provider wrappers must have every nested destination in that intersection.
pub(crate) fn permits_report_model(
    db: &Connection,
    run: &str,
    coordinator: &Binding,
    target: &Binding,
) -> Result<()> {
    let (goal, task): (String, String) = db
        .query_row(
            "SELECT objective_id,id FROM zeek_hyper_work_items WHERE run_id=? AND management_state='managed'",
            [run], |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()?
        .ok_or_else(denied)?;
    if !super::issue::consumed(db, &goal, Some(&task))? {
        return Err(denied());
    }
    let workspace = routes(&source_binding(db, run)?)?;
    let accepted = routes(coordinator)?;
    let selected = routes(target)?;
    if !permits(&workspace, &accepted)
        || !permits(&accepted, &selected)
        || !permits(&workspace, &selected)
    {
        return Err(denied());
    }
    Ok(())
}

fn direct(db: &Connection, id: &str) -> Result<Value> {
    // Pause gates dispatch and publication. It does not revoke an already
    // running reader. Stop, detachment and withdrawal still revoke access.
    let data:Option<(String,String)>=db.prepare_cached(
      "SELECT g.grant_json,g.grant_digest FROM zeek_hyper_file_grants g
         JOIN zeek_hyper_file_rules r ON g.rule_id=r.id AND r.version=g.rule_version AND r.status='active'
         JOIN zeek_hyper_file_edges f ON f.rule_id=r.id AND f.edge_id=g.edge_id AND f.resolved=1
         JOIN native_profile n ON n.id=1 AND r.origin_epoch=n.epoch
         JOIN zeek_hyper_objectives a ON a.id=r.objective_id AND a.review_required=0 AND a.intent<>'stopped'
         JOIN zeek_hyper_conversations c ON c.id=a.conversation_id AND c.deleted_at IS NULL
         JOIN zeek_hyper_work_items p ON p.id=g.producer_item_id AND p.objective_id=a.id
           AND p.run_id=g.run_id AND p.workspace_id=r.producer_workspace_id
           AND p.management_state='managed' AND p.intent<>'stopped' AND p.source_input_id=r.input_id
         JOIN zeek_hyper_work_items t ON t.id=g.recipient_item_id AND t.objective_id=a.id
           AND t.workspace_id=r.recipient_workspace_id AND t.source_input_id=r.input_id
           AND t.management_state='managed' AND t.intent<>'stopped'
         JOIN zeek_hyper_dependencies d ON d.id=f.edge_id AND d.upstream=p.id AND d.downstream=t.id
           AND json_extract(d.evidence_json,'$.handoff.id')=g.id
         JOIN zeek_workspaces w ON w.id=p.workspace_id AND w.location_epoch=r.producer_epoch
           AND w.deleted_at IS NULL AND w.archived_at IS NULL
         JOIN zeek_workspaces e ON e.id=t.workspace_id AND e.location_epoch=r.recipient_epoch
           AND e.deleted_at IS NULL AND e.archived_at IS NULL
         JOIN zeek_sessions s ON s.id=p.session_id AND s.workspace_id=w.id
           AND s.archived_at IS NULL AND s.deleted_at IS NULL
         JOIN zeek_runs x ON x.id=p.run_id AND x.generation=g.generation AND x.session_id=s.id
           AND x.status='succeeded'
         JOIN zeek_hyper_instructions h ON h.work_item_id=p.id AND h.session_id=s.id AND h.run_id=x.id
           AND h.input_id=r.input_id
         JOIN zeek_messages m ON m.id=json_extract(g.grant_json,'$.source.message_id') AND m.owner_session_id=s.id
           AND m.status='completed' AND m.role='assistant' AND m.turn_id=x.turn_id
           AND m.version=json_extract(g.grant_json,'$.message_version')
           AND m.content_digest=json_extract(g.grant_json,'$.message_digest')
         JOIN zeek_snapshots l ON l.id=g.snapshot_id AND l.workspace_id=w.id
         JOIN zeek_artifacts v ON v.id=g.artifact_id AND json_extract(v.snapshot_json,'$.status')='ready'
           AND json_extract(v.snapshot_json,'$.digest')=g.digest AND json_extract(v.snapshot_json,'$.byte_length')=g.byte_length
           AND json_extract(v.snapshot_json,'$.origin.operation_id')=g.operation_id
         JOIN zeek_operations o ON o.id=g.operation_id AND o.run_id=x.id AND o.generation=x.generation
           AND o.status='succeeded' AND json_extract(o.snapshot_json,'$.execution_context.candidate_task_id') IS NULL
         WHERE g.id=? AND g.status='active' AND r.path=g.path AND g.path=json_extract(g.grant_json,'$.path')
           AND g.id=json_extract(g.grant_json,'$.id') AND g.run_id=json_extract(g.grant_json,'$.source.run_id')
           AND g.generation=json_extract(g.grant_json,'$.source.generation')
           AND g.artifact_id=json_extract(g.grant_json,'$.artifact_id')
           AND g.digest=json_extract(g.grant_json,'$.digest') AND g.byte_length=json_extract(g.grant_json,'$.byte_length')
           AND p.id=json_extract(g.grant_json,'$.producer_task_id') AND t.id=json_extract(g.grant_json,'$.recipient_task_id')
           AND a.id=json_extract(g.grant_json,'$.objective_id')
           AND json_extract(d.evidence_json,'$.handoff.digest')=g.digest
           AND json_extract(d.evidence_json,'$.handoff.publication_version')=g.publication_version"
    )?.query_row([id],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    let (raw, stamp) = data.ok_or_else(Error::missing)?;
    let grant: Value = serde_json::from_str(&raw)?;
    if digest(&grant) != stamp || !safe_file(field(&grant, "path")?) {
        return Err(Error::missing());
    }
    let run = field(&grant["source"], "run_id")?;
    let proof = verification::passed_document(db, run, field(&grant, "verified_by")?)
        .map_err(|_| Error::missing())?;
    if proof["snapshot_id"] != grant["snapshot_id"]
        || proof["snapshot_digest"] != grant["snapshot_digest"]
        || routes(&source_binding(db, run)?)? != grant["routes"]
    {
        return Err(Error::missing());
    }
    Ok(grant)
}

/// A transitive grant depends on a complete read by every intermediate
/// recipient, tied to that recipient's current run, context and authority.
pub(super) fn complete(
    db: &Connection,
    id: &str,
    hash: &str,
    run: Option<(&str, i64)>,
) -> Result<bool> {
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_file_grants g
         JOIN zeek_hyper_work_items t ON t.id=g.recipient_item_id AND t.management_state='managed'
         JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=t.workspace_id
           AND s.archived_at IS NULL AND s.deleted_at IS NULL
         JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=s.id
         JOIN zeek_hyper_handoff_reads h ON h.grant_id=g.id AND h.run_id=t.run_id AND h.session_id=s.id
           AND h.generation=r.generation AND h.turn_id=r.turn_id AND h.complete=1
           AND h.permission_revision=s.permission_revision AND h.context_epoch=s.context_epoch
         WHERE h.grant_id=?1 AND h.grant_digest=?2 AND (?3 IS NULL OR (r.id=?3 AND r.generation=?4))"
    )?.exists(params![id,hash,run.map(|(id,_)|id),run.map(|(_,v)|v)])?)
}

pub(super) fn current(db: &Connection, id: &str) -> Result<Value> {
    let item = direct(db, id)?;
    let mut expected = item["sources"]
        .as_object()
        .ok_or_else(Error::missing)?
        .clone();
    let mut links = db.prepare_cached(
        "SELECT source_id,digest FROM zeek_hyper_file_ancestors WHERE grant_id=?",
    )?;
    let mut rows = links.query([id])?;
    while let Some(row) = rows.next()? {
        let source: String = row.get(0)?;
        let fingerprint: String = row.get(1)?;
        if expected.remove(&source) != Some(json!(fingerprint))
            || !complete(db, &source, &fingerprint, None)?
            || digest(&direct(db, &source)?) != fingerprint
        {
            return Err(Error::missing());
        }
    }
    if !expected.is_empty() {
        return Err(Error::missing());
    }
    Ok(item)
}

fn visible_grants(db: &Connection, task: &str) -> Result<Vec<String>> {
    Ok(db.prepare_cached(
      "SELECT g.id FROM zeek_hyper_file_grants g JOIN zeek_hyper_dependencies d ON d.id=g.edge_id
         WHERE g.recipient_item_id=? AND g.status='active' AND json_extract(d.evidence_json,'$.handoff.id')=g.id
         ORDER BY g.id"
    )?.query_map([task],|r|r.get(0))?.collect::<rusqlite::Result<Vec<_>>>()?)
}

pub(in crate::hyper) fn declarations(db: &Connection, task: &str, model: &str) -> Result<Value> {
    let mut outgoing = vec![];
    let mut incoming = vec![];
    let workspace: String = db.query_row(
        "SELECT workspace_id FROM zeek_hyper_work_items WHERE id=?",
        [task],
        |r| r.get(0),
    )?;
    let mut stmt = db.prepare_cached(
        "SELECT r.path,d.required_result FROM zeek_hyper_file_rules r JOIN zeek_hyper_file_edges f
           ON f.rule_id=r.id AND f.resolved=1 JOIN zeek_hyper_dependencies d ON d.id=f.edge_id
           WHERE d.upstream=? AND r.status='active' ORDER BY r.ordinal",
    )?;
    for item in stmt.query_map([task], |r| {
        Ok(json!({"path":r.get::<_,String>(0)?,"purpose":r.get::<_,String>(1)?}))
    })? {
        outgoing.push(item?);
    }
    let grants = visible_grants(db, task)?;
    if !grants.is_empty() {
        let receiver = routes(&providers::load_binding(db, Some(&workspace), model)?)?;
        for id in grants {
            let item = current(db, &id)?;
            if !permits(&item["routes"], &receiver) {
                return Err(denied());
            }
            incoming.push(copy(
                &item,
                &["id", "path", "purpose", "digest", "publication_version"],
            ));
        }
    }
    if outgoing.is_empty() && incoming.is_empty() {
        return Ok(Value::Null);
    }
    Ok(json!({"outgoing":outgoing,"incoming":incoming}))
}

/// Even after detachment or a session continuation, prior content is confined
/// to the live intersection of all granted model routes.
pub fn has_history(db: &Connection, session: &str) -> Result<bool> {
    Ok(db.prepare_cached(VISIBLE)?.exists([session])?)
}

// A fork can inherit messages while remaining outside the original task.
// Reading from such a fork cannot mint a new grant or broaden routes.
const VISIBLE:&str="
    WITH current AS (SELECT id,context_epoch,parent_session_id FROM zeek_sessions WHERE id=?1),
    inherited AS (
       SELECT DISTINCT m.turn_id FROM current s JOIN zeek_session_messages l
          ON l.session_id=s.id AND l.context_epoch=s.context_epoch JOIN zeek_messages m ON l.message_id=m.id
        WHERE s.parent_session_id IS NOT NULL AND m.owner_session_id<>s.id AND m.turn_id IS NOT NULL
          AND (EXISTS (SELECT 1 FROM zeek_hyper_handoff_reads) OR EXISTS(SELECT 1 FROM zeek_hyper_retained_reads))
    )
    SELECT h.grant_id,h.grant_digest FROM current s JOIN zeek_hyper_handoff_reads h
       ON h.session_id=s.id AND h.context_epoch=s.context_epoch
    UNION ALL SELECT NULL,NULL FROM current s JOIN zeek_hyper_retained_reads h
       ON h.session_id=s.id AND h.context_epoch=s.context_epoch
    UNION ALL SELECT a.grant_id,a.grant_digest FROM inherited m JOIN zeek_hyper_handoff_reads a ON a.turn_id=m.turn_id
    UNION ALL SELECT NULL,NULL FROM inherited m JOIN zeek_hyper_retained_reads a ON a.turn_id=m.turn_id";

pub fn check_route(db: &Connection, session: &str, model: &Binding) -> Result<()> {
    let mut stmt = db.prepare_cached(VISIBLE)?;
    let mut rows = stmt.query([session])?;
    let mut receiver = None;
    let mut seen = BTreeSet::new();
    while let Some(row) = rows.next()? {
        let id = row.get::<_, Option<String>>(0)?.ok_or_else(denied)?;
        let hash = row.get::<_, String>(1)?;
        if !seen.insert((id.clone(), hash.clone())) {
            continue;
        }
        let route = if let Some(v) = &receiver {
            v
        } else {
            receiver.insert(routes(model)?)
        };
        let item = current(db, &id).map_err(|_| denied())?;
        if hash != digest(&item) || !permits(&item["routes"], route) {
            return Err(denied());
        }
    }
    Ok(())
}

pub(super) fn granted(db: &Connection, lease: &Lease, id: &str) -> Result<Value> {
    let item = current(db, id)?;
    let mandate = &lease.configuration["mandate"];
    if mandate["task_id"] != item["recipient_task_id"]
        || mandate["objective_id"] != item["objective_id"]
        || !mandate["files"]["incoming"].as_array().is_some_and(|rows| {
            rows.iter().any(|v| {
                v == &copy(
                    &item,
                    &["id", "path", "purpose", "digest", "publication_version"],
                )
            })
        })
        || !permits(
            &item["routes"],
            &routes(&source_binding(db, &lease.run_id)?)?,
        )
    {
        return Err(Error::missing());
    }
    Ok(item)
}

pub(in crate::hyper) fn validate_mandate(
    db: &Connection,
    run: &Value,
    config: &Value,
) -> Result<()> {
    let mandate = &config["mandate"];
    let Some(incoming) = mandate["files"]["incoming"]
        .as_array()
        .filter(|v| !v.is_empty())
    else {
        return Ok(());
    };
    let id = field(mandate, "task_id")?;
    let task:bool=db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_work_items WHERE id=? AND run_id=? AND session_id=? AND management_state='managed'"
    )?.exists(params![id,field(run,"id")?,field(run,"session_id")?])?;
    if !task {
        return Err(denied());
    }
    let live = declarations(db, id, field(config, "model_ref")?)?;
    if live["incoming"] != json!(incoming) {
        return Err(denied());
    }
    Ok(())
}
