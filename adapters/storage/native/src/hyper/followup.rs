//! A new user instruction is durable even while the current owner is running.
//! Its target binds the next turn. It cannot mutate the mandate in flight.
use super::*;

pub(super) fn prior(db: &Connection, goal: &str, workspace: &Value) -> Result<Option<String>> {
    let mut q = db.prepare_cached(
        "SELECT id,json_extract(detail_json,'$.location_epoch'),
        json_extract(detail_json,'$.root_path') FROM zeek_hyper_work_items
        WHERE objective_id=? AND workspace_id=? AND management_state='managed' AND intent<>'stopped'
        ORDER BY ordinal DESC LIMIT 2",
    )?;
    let mut rows = q.query([goal, field(workspace, "id")?])?;
    let Some(row) = rows.next()? else {
        return Ok(None);
    };
    let id = row.get::<_, String>(0)?;
    if row.get::<_, Option<i64>>(1)? != workspace["location_epoch"].as_i64()
        || row.get::<_, Option<String>>(2)?.as_deref() != workspace["root_path"].as_str()
    {
        return Err(conflict("workspace_identity_changed"));
    }
    if rows.next()?.is_some() {
        return Err(conflict("ambiguous_task_binding"));
    }
    Ok(Some(id))
}

/// Called inside the admission transaction for a new instruction or whenever
/// an existing run reaches a terminal boundary. Unsettled effects always win.
pub(super) fn advance(db: &Connection, req: &Call, task: &str) -> Result<()> {
    let next:Option<(String,String,String,i64,i64,String,String)>=db.prepare_cached(
        "SELECT t.objective_id,t.run_id,n.input_id,i.input_revision,n.proposal_index,
          json_extract(n.detail_json,'$.outcome'),r.id
         FROM zeek_hyper_work_items t
         JOIN zeek_runs a ON a.id=t.run_id AND a.session_id=t.session_id
         JOIN zeek_hyper_targets n ON n.work_item_id=t.id AND n.objective_id=t.objective_id
         JOIN zeek_hyper_inputs i ON i.id=n.input_id AND i.objective_id=t.objective_id
         JOIN zeek_hyper_requirements r ON r.source_input_id=n.input_id AND r.owner_task_id=t.id
         JOIN zeek_hyper_objectives g ON g.id=t.objective_id
         JOIN zeek_sessions s ON s.id=t.session_id AND s.deleted_at IS NULL AND s.archived_at IS NULL
         WHERE t.id=? AND t.intent='active' AND t.state='dispatched' AND t.management_state='managed'
           AND g.intent='active' AND g.review_required=0 AND g.closure='open'
           AND a.status IN ('succeeded','failed','cancelled') AND s.active_run_id IS NULL
           AND i.input_revision>t.input_revision AND json_extract(n.detail_json,'$.workspace.id')=t.workspace_id
           AND json_extract(i.delivery_json,'$.delivery_state')='pending'
           AND json_extract(t.detail_json,'$.model_change_status') IS NULL
         ORDER BY i.input_revision,r.start LIMIT 1")?
         .query_row([task],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?,r.get(6)?))).optional()?;
    let Some((goal, old, input, revision, index, outcome, requirement)) = next else {
        return acceptance::advance(db, req, task);
    };
    if crate::effects::ensure_settled(db, Some(&old), None).is_err() {
        return Ok(());
    }
    handoffs::rebind(db, req, &goal, task, &old)?;
    db.execute("UPDATE zeek_hyper_work_items SET state='ready',ready_since=?,source_input_id=?,input_revision=?,
        proposal_index=?,version=version+1,detail_json=json_set(json_remove(detail_json,'$.reason','$.delivery',
         '$.delivery_gap','$.verification_snapshot_id','$.checks','$.dispatch_reason','$.pending_acceptance'),
         '$.closure','open','$.outcome',?,'$.requirement_id',?,'$.predecessor',?)
        WHERE id=? AND run_id=? AND state='dispatched'",
        params![req.now,input,revision,index,outcome,requirement,old,task,old])?;
    event(
        db,
        req,
        "hyper.dispatch.changed",
        json!({"objective_id":goal,"task_id":task,"state":"ready"}),
    )
}

pub(super) fn resume(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    let items = db
        .prepare_cached(
            "SELECT id FROM zeek_hyper_work_items WHERE objective_id=? AND intent='active'
        AND management_state='managed' AND state='dispatched'",
        )?
        .query_map([goal], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for task in items {
        advance(db, req, &task)?;
    }
    let held: Option<(String, i64)> = db
        .prepare_cached(
            "SELECT i.id,i.input_revision FROM zeek_hyper_inputs i
        JOIN zeek_hyper_objectives g ON g.id=i.objective_id AND g.input_revision=i.input_revision
        WHERE g.id=? AND i.issuer_kind='user' AND i.planning_json IS NULL
         AND json_extract(i.delivery_json,'$.delivery_state')='pending'",
        )?
        .query_row([goal], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?;
    if let Some((key, rev)) = held {
        jobs::queue(
            db,
            req,
            &json!({"input_id":key,"objective_id":goal,"input_revision":rev}),
        )?;
    }
    Ok(())
}

pub(super) struct Selection {
    pub session: String,
    pub development: String,
    pub model: String,
}

pub(super) fn select(db: &Connection, task: &str, run: &str) -> Result<Selection> {
    db.prepare_cached(
        "SELECT t.session_id,t.development_id,json_extract(c.snapshot_json,'$.model_ref')
        FROM zeek_hyper_work_items t JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=t.session_id
        JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
        JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=t.workspace_id
        JOIN zeek_developments d ON d.id=t.development_id AND d.session_id=s.id
        WHERE t.id=? AND t.run_id=? AND t.state='ready' AND t.management_state='managed'
         AND r.status IN ('succeeded','failed','cancelled') AND s.active_run_id IS NULL
         AND s.deleted_at IS NULL AND s.archived_at IS NULL AND d.status<>'recovery_required'
         AND NOT EXISTS(SELECT 1 FROM zeek_runs other WHERE other.session_id=r.session_id
                AND other.id<>r.id AND (other.created_at,other.rowid)>(r.created_at,r.rowid))",
    )?
    .query_row([task, run], |r| {
        Ok(Selection {
            session: r.get(0)?,
            development: r.get(1)?,
            model: r.get(2)?,
        })
    })
    .optional()?
    .ok_or_else(|| conflict("followup_binding_changed"))
}

/// Only earlier mandates for this same development and receiver contribute
/// active obligations. User messages from another turn are not implicitly
/// exported. Authenticating the stored message and the config is mandatory.
pub(crate) fn earlier(db: &Connection, run: &str, session: &str) -> Result<Vec<Value>> {
    let mut stmt=db.prepare_cached(
      "SELECT old.message_id,old.input_id,old.mandate_json
       FROM zeek_hyper_instructions selected JOIN zeek_hyper_work_items t
         ON t.id=selected.work_item_id AND t.session_id=selected.session_id
       JOIN zeek_hyper_instructions old ON old.work_item_id=t.id AND old.session_id=t.session_id
         AND old.objective_id=t.objective_id AND old.ordinal<selected.ordinal
       JOIN zeek_hyper_inputs i ON i.id=old.input_id AND i.objective_id=t.objective_id
       JOIN zeek_hyper_inputs n ON n.id=selected.input_id AND n.objective_id=t.objective_id
       JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=t.workspace_id
       JOIN zeek_messages m ON m.owner_session_id=s.id AND old.message_id=m.id AND m.version=old.message_version
         AND m.content_digest=old.message_digest AND m.role='user' AND m.status='completed'
       JOIN zeek_session_messages l ON l.session_id=s.id AND l.message_id=m.id
         AND (l.frozen_version IS NULL OR l.frozen_version=m.version) AND l.context_visible=1
       JOIN zeek_runs r ON r.id=old.run_id AND r.session_id=s.id
       JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
         AND c.digest=json_extract(r.snapshot_json,'$.config_digest')
         AND json_extract(c.snapshot_json,'$.context_epoch')=s.context_epoch
       WHERE selected.run_id=? AND selected.session_id=? AND old.input_id<>selected.input_id
         AND json_type(selected.mandate_json,'$.acceptance') IS NULL
         AND i.input_revision<n.input_revision AND json_extract(old.mandate_json,'$.workspace_id')=t.workspace_id
         AND json_extract(old.mandate_json,'$.task_id')=t.id AND json_extract(old.mandate_json,'$.input_id')=old.input_id
         AND NOT EXISTS(SELECT 1 FROM zeek_hyper_instructions h WHERE h.work_item_id=t.id
            AND h.input_id=old.input_id AND h.ordinal>old.ordinal)
         AND EXISTS(SELECT 1 FROM zeek_hyper_requirements h WHERE h.source_input_id=old.input_id
            AND h.required=1 AND h.state<>'replaced' AND (h.owner_task_id=t.id OR
               json_extract(h.detail_json,'$.separate_acceptance')=1))
       ORDER BY old.ordinal")?;
    let mut results = vec![];
    let mut rows = stmt.query([run, session])?;
    while let Some(r) = rows.next()? {
        let mandate: Value = serde_json::from_str(&r.get::<_, String>(2)?)?;
        results.push(
            json!({"message_id":r.get::<_,String>(0)?,"input_id":r.get::<_,String>(1)?,
            "mandate":mandate}),
        );
    }
    Ok(results)
}
