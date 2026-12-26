//! An assigned check never edits an issued mandate. Keep a reference to the
//! receiving run and deliver only the assigned passages in a read-only turn.
use super::*;
use std::collections::BTreeSet;

fn changed() -> Error {
    conflict("assignment_scope_changed")
}

/// Include controls that can withdraw or redirect an assignment. A normal
/// transition from running to succeeded does not change the approved scope.
pub(super) fn binding(db: &Connection, task: &str) -> Result<Option<Value>> {
    let row: Option<String> = db.prepare_cached(
        "SELECT json_object('task',t.id,'objective',g.id,'source',i.id,'revision',i.input_revision,
            'session',s.id,'development',t.development_id,'run',r.id,'generation',r.generation,
            'context',s.context_epoch,'permission',s.permission_revision,'location',w.location_epoch,
            'model',json_extract(cfg.snapshot_json,'$.model_ref'),
            'binding',json_extract(cfg.snapshot_json,'$.model_binding_digest'),
            'configuration',cfg.digest,'epoch',n.epoch,'settings',h.version,'goal_context',g.context_epoch,
            'goal_control',g.control_epoch,'task_control',json_extract(t.detail_json,'$.control_epoch'),
            'task_settings',json_extract(t.detail_json,'$.settings_revision'))
         FROM zeek_hyper_work_items t
         JOIN zeek_hyper_objectives g ON g.id=t.objective_id AND g.input_revision=t.input_revision
           AND g.intent='active' AND g.review_required=0 AND g.closure='open'
         JOIN zeek_hyper_conversations chat ON chat.id=g.conversation_id AND chat.deleted_at IS NULL
         JOIN zeek_hyper_config h ON h.id=1 AND h.enabled=1 AND h.dispatch_enabled=1
         JOIN native_profile n ON n.id=1
         JOIN zeek_hyper_inputs i ON i.id=t.source_input_id AND i.objective_id=t.objective_id
           AND i.input_revision=t.input_revision AND i.issuer_kind='user'
         JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.deleted_at IS NULL AND w.archived_at IS NULL
           AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
         JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=w.id
           AND s.archived_at IS NULL AND s.deleted_at IS NULL
         JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=s.id
           AND json_extract(r.snapshot_json,'$.execution_limit.work_item_id')=t.id
           AND json_extract(r.snapshot_json,'$.execution_limit.permission_epoch')=s.permission_revision
           AND json_extract(r.snapshot_json,'$.development_id')=t.development_id
         JOIN zeek_turns b ON b.id=r.turn_id AND b.session_id=s.id AND b.effective_run_id=r.id
         JOIN zeek_config_snapshots cfg ON cfg.id=r.config_snapshot_id
           AND cfg.digest=json_extract(r.snapshot_json,'$.config_digest')
           AND json_extract(cfg.snapshot_json,'$.context_epoch')=s.context_epoch
         JOIN zeek_hyper_instructions a ON a.run_id=r.id AND a.work_item_id=t.id AND a.session_id=s.id
           AND a.input_id=i.id AND json_extract(cfg.snapshot_json,'$.mandate')=json(a.mandate_json)
         WHERE t.id=? AND t.management_state='managed' AND t.intent='active'
           AND (t.state='dispatched' OR (t.state='ready' AND json_extract(t.detail_json,'$.predecessor')=r.id))
           AND json_type(a.mandate_json,'$.acceptance') IS NULL
           AND json_type(t.detail_json,'$.model_change_status') IS NULL
           AND r.status IN ('queued','running','waiting_input','waiting_approval','paused','succeeded')
           AND NOT EXISTS(SELECT 1 FROM zeek_turns late WHERE late.session_id=s.id AND late.ordinal>b.ordinal)
           AND NOT EXISTS(SELECT 1 FROM zeek_run_inputs extra WHERE extra.run_id=r.id
              AND json_extract(extra.snapshot_json,'$.kind')='steer')
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_dependencies d WHERE d.upstream=t.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_file_grants f WHERE f.producer_item_id=t.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake z WHERE z.workspace_id=w.id AND z.intake='paused')"
    )?.query_row([task],|row|row.get(0)).optional()?;
    row.map(|raw| Ok(serde_json::from_str(&raw)?)).transpose()
}

/// Keep the latest review for each duty. A task can have outstanding user
/// questions or approvals. Neither is answered or resumed by this operation.
pub(super) fn queue(db: &Connection, pin: &Value, review: &str, requirement: &str) -> Result<()> {
    let task = field(pin, "task")?;
    // A return to an active original owner needs no second user passage.
    if db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_instructions i
         JOIN zeek_runs r ON r.id=i.run_id AND r.status IN ('queued','running','waiting_input','waiting_approval','paused')
         JOIN json_each(i.mandate_json,'$.source_passages') c
         WHERE i.work_item_id=? AND i.run_id=? AND i.input_id=?
           AND json_extract(c.value,'$.id')=? AND json_extract(c.value,'$.owner')=1"
    )?.exists([task,field(pin,"run")?,field(pin,"source")?,requirement])? {
        return Ok(())
    }
    let previous: Option<String> = db.query_row(
        "SELECT json_extract(detail_json,'$.pending_acceptance') FROM zeek_hyper_work_items WHERE id=?",
        [task],|row|row.get(0))?;
    let mut next = if let Some(raw) = previous {
        let item: Value = serde_json::from_str(&raw)?;
        if item["binding"] != *pin {
            return Err(changed());
        }
        item
    } else {
        json!({"binding":pin,"duties":{}})
    };
    next["duties"][requirement] = json!(review);
    if db.execute("UPDATE zeek_hyper_work_items SET detail_json=json_set(detail_json,'$.pending_acceptance',json(?))
        WHERE id=? AND run_id=? AND state='dispatched'",params![next.to_string(),task,field(pin,"run")?])? != 1 {
        return Err(changed());
    }
    Ok(())
}

pub(super) fn relinquish(db: &Connection, task: &str, key: &str) -> Result<()> {
    let raw: Option<String> = db.query_row(
        "SELECT json_extract(detail_json,'$.pending_acceptance') FROM zeek_hyper_work_items WHERE id=?",
        [task], |r|r.get(0))?;
    let Some(raw) = raw else { return Ok(()) };
    let mut waiting: Value = serde_json::from_str(&raw)?;
    let map = waiting["duties"].as_object_mut().ok_or_else(changed)?;
    if map.remove(key).is_none() {
        return Ok(());
    }
    if map.is_empty() {
        db.execute(
            "UPDATE zeek_hyper_work_items SET detail_json=json_remove(detail_json,'$.pending_acceptance')
             WHERE id=?", [task])?;
    } else {
        db.execute(
            "UPDATE zeek_hyper_work_items SET detail_json=json_set(detail_json,'$.pending_acceptance',json(?))
             WHERE id=?", params![waiting.to_string(),task])?;
    }
    Ok(())
}

/// Called in the normal completion transaction and on a review received
/// after completion. A failed, stopped or uncertain run cannot start work.
pub(super) fn advance(db: &Connection, req: &Call, task: &str) -> Result<()> {
    let pending: Option<String> = db.prepare_cached(
        "SELECT json_extract(t.detail_json,'$.pending_acceptance') FROM zeek_hyper_work_items t
         JOIN zeek_runs r ON r.id=t.run_id AND r.status='succeeded'
         JOIN zeek_sessions s ON s.id=r.session_id AND s.active_run_id IS NULL
         WHERE t.id=? AND t.state='dispatched' AND json_type(t.detail_json,'$.pending_acceptance')='object'"
    )?.query_row([task],|row|row.get(0)).optional()?;
    let Some(pending) = pending else {
        return Ok(());
    };
    let waiting: Value = serde_json::from_str(&pending)?;
    let Some(pin) = binding(db, task)? else {
        return Ok(());
    };
    let run = field(&pin, "run")?;
    if waiting["binding"] != pin || crate::effects::ensure_settled(db, Some(run), None).is_err() {
        return Ok(());
    }
    let goal = field(&pin, "objective")?;
    db.execute(
        "UPDATE zeek_hyper_work_items SET state='ready',ready_since=?,version=version+1,
        detail_json=json_set(detail_json,'$.predecessor',?) WHERE id=? AND run_id=?",
        params![req.now, run, task, run],
    )?;
    event(
        db,
        req,
        "hyper.dispatch.changed",
        json!({"objective_id":goal,"task_id":task,"state":"ready"}),
    )
}

/// Resolve the actual, committed review after any wait for local capacity.
/// Rechecking this at admission also fences a stale preparation transaction.
pub(super) fn validate(db: &Connection, task: &str, turn: &Value) -> Result<BTreeSet<String>> {
    let pin = &turn["binding"];
    let previous = field(pin, "run")?;
    if binding(db, task)?.as_ref() != Some(pin)
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_runs r JOIN zeek_sessions s ON s.id=r.session_id
             WHERE r.id=? AND r.status='succeeded' AND s.active_run_id IS NULL",
            )?
            .exists([previous])?
    {
        return Err(changed());
    }
    crate::effects::ensure_settled(db, Some(previous), None)?;
    duties(db, task, turn)
}

fn duties(db: &Connection, task: &str, turn: &Value) -> Result<BTreeSet<String>> {
    let pin = &turn["binding"];
    let goal = field(pin, "objective")?;
    let mut keys = BTreeSet::new();
    for (key, source) in turn["duties"].as_object().ok_or_else(changed)? {
        let id = source.as_str().ok_or_else(changed)?;
        let row = handoffs::inquiry::receipt(db, goal, id)?;
        if row["status"] != "answered"
            || !row["assignments"].as_array().is_some_and(|entries| {
                entries
                    .iter()
                    .any(|item| item["requirement_id"] == *key && item["owner_task_id"] == task)
            })
        {
            return Err(changed());
        }
        if !db.prepare_cached(
            "SELECT 1 FROM zeek_hyper_requirements a JOIN zeek_hyper_inputs i ON i.id=a.source_input_id
             WHERE a.id=? AND a.objective_id=? AND i.id=? AND a.owner_task_id=?
               AND a.required=1 AND a.state='joint_evidence_required'
               AND json_extract(a.detail_json,'$.evidence') IS NULL
               AND json_extract(a.detail_json,'$.text')=substr(i.text,a.start+1,a.end-a.start)"
        )?.exists([key,goal,field(pin,"source")?,task])? {return Err(changed())}
        keys.insert(key.to_owned());
    }
    if keys.is_empty() {
        return Err(changed());
    }
    Ok(keys)
}

/// An issued check is still bound to the original role, controls, selected
/// endpoint, source generation and review. A session turn outside the grant
/// must not be folded into that check, even when it arrives during review.
pub(super) fn live(db: &Connection, run: &Value, config: &Value) -> Result<()> {
    let grant = &config["mandate"];
    let Some(assignment) = grant.get("acceptance") else {
        return Ok(());
    };
    let pin = &assignment["binding"];
    let task = field(grant, "task_id")?;
    if pin["task"] != task || pin["objective"] != grant["objective_id"]
        || pin["source"] != grant["input_id"] || run["session_id"] != pin["session"]
        || config["model_ref"] != pin["model"] || config["model_binding_digest"] != pin["binding"]
        || config["development_id"] != pin["development"]
        || config["permission_level"] != "workspace_readonly"
        || config["execution_limit"]["authorized_permission"] != "workspace_readonly"
        || !db.prepare_cached(
            "SELECT 1 FROM zeek_hyper_work_items t
             JOIN zeek_hyper_objectives g ON g.id=t.objective_id AND g.review_required=0 AND g.intent='active'
             JOIN zeek_hyper_config f ON f.id=1 AND f.enabled=1 AND f.dispatch_enabled=1
             JOIN native_profile n ON n.id=1
             JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=t.workspace_id
             JOIN zeek_runs prior ON prior.id=json_extract(?1,'$.run') AND prior.status='succeeded'
               AND prior.session_id=s.id AND prior.generation=json_extract(?1,'$.generation')
               AND json_extract(prior.snapshot_json,'$.config_digest')=json_extract(?1,'$.configuration')
             JOIN zeek_turns original ON original.id=prior.turn_id AND original.effective_run_id=prior.id
             WHERE t.id=?2 AND t.run_id=?3 AND t.intent='active' AND t.management_state='managed'
               AND t.input_revision=g.input_revision AND t.input_revision=json_extract(?1,'$.revision')
               AND t.source_input_id=json_extract(?1,'$.source') AND s.context_epoch=json_extract(?1,'$.context')
               AND s.permission_revision=json_extract(?1,'$.permission') AND n.epoch=json_extract(?1,'$.epoch')
               AND f.version=json_extract(?1,'$.settings') AND g.context_epoch=json_extract(?1,'$.goal_context')
               AND g.control_epoch=json_extract(?1,'$.goal_control')
               AND json_extract(t.detail_json,'$.control_epoch')=json_extract(?1,'$.task_control')
               AND json_extract(t.detail_json,'$.settings_revision')=json_extract(?1,'$.task_settings')
               AND NOT EXISTS(SELECT 1 FROM zeek_run_inputs u WHERE u.run_id=?3
                   AND json_extract(u.snapshot_json,'$.kind')='steer')"
        )?.exists(params![pin.to_string(),task,field(run,"id")?])?
    {return Err(changed())}
    let approved = duties(db, task, assignment)?;
    let claims = grant["source_passages"].as_array().ok_or_else(changed)?;
    if claims.len() != approved.len()
        || !claims
            .iter()
            .all(|c| c["owner"] == true && c["id"].as_str().is_some_and(|id| approved.contains(id)))
    {
        return Err(changed());
    }
    Ok(())
}

/// A predecessor keeps only its own independently verified local evidence.
/// The follow-up has an immutable read-only mandate and the working copy must
/// still have precisely the old manifest and root. A retry or any candidate
/// snapshot is outside this exception.
pub(super) fn preserved(
    db: &Connection,
    task: &str,
    requirement: &str,
    original: &str,
    proof: &Value,
) -> Result<bool> {
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_work_items t
         JOIN zeek_hyper_requirements h ON h.owner_task_id=t.id AND h.source_input_id=t.source_input_id
           AND h.objective_id=t.objective_id AND h.state='local_verified'
           AND json_array_length(h.detail_json,'$.participants')=1
         JOIN zeek_runs old ON old.session_id=t.session_id AND old.status='succeeded'
         JOIN zeek_hyper_instructions a ON a.run_id=old.id AND a.work_item_id=t.id AND a.input_id=t.source_input_id
         JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=t.session_id AND r.id<>old.id AND r.status='succeeded'
           AND json_extract(r.snapshot_json,'$.execution_limit.permission_level')='workspace_readonly'
           AND json_extract(r.snapshot_json,'$.execution_limit.authorized_permission')='workspace_readonly'
           AND json_extract(r.snapshot_json,'$.execution_limit.work_item_id')=t.id
           AND json_extract(r.snapshot_json,'$.development_id')=t.development_id
           AND json_extract(r.snapshot_json,'$.retry_of_run_id') IS NULL
         JOIN zeek_turns b ON b.id=r.turn_id AND b.effective_run_id=r.id AND b.session_id=t.session_id
         JOIN zeek_config_snapshots cfg ON cfg.id=r.config_snapshot_id AND cfg.digest=json_extract(r.snapshot_json,'$.config_digest')
         JOIN zeek_hyper_instructions n ON n.run_id=r.id AND n.work_item_id=t.id AND n.input_id=t.source_input_id
           AND json_extract(cfg.snapshot_json,'$.mandate')=json(n.mandate_json)
           AND json_extract(n.mandate_json,'$.acceptance.binding.run')=old.id
           AND json_extract(n.mandate_json,'$.acceptance.binding.generation')=old.generation
           AND json_extract(n.mandate_json,'$.acceptance.binding.configuration')=json_extract(old.snapshot_json,'$.config_digest')
         JOIN zeek_sessions s ON s.id=t.session_id AND s.context_epoch=json_extract(cfg.snapshot_json,'$.context_epoch')
           AND s.permission_revision=json_extract(r.snapshot_json,'$.execution_limit.permission_epoch')
         JOIN zeek_copy_snapshot_cursors c ON c.working_copy_id=s.working_copy_id AND c.effect_epoch=c.snapshot_epoch
         JOIN zeek_snapshots prior ON prior.workspace_id=t.workspace_id
         JOIN zeek_snapshots live ON live.id=c.snapshot_id AND live.workspace_id=t.workspace_id
           AND json_extract(prior.snapshot_json,'$.manifest')=json_extract(live.snapshot_json,'$.manifest')
           AND json_extract(prior.snapshot_json,'$.root_identity')=json_extract(live.snapshot_json,'$.root_identity')
         JOIN zeek_capture_links l ON l.snapshot_id=live.id AND l.working_copy_id=s.working_copy_id
           AND l.stage='current' AND l.run_id=r.id AND l.generation=r.generation
         WHERE t.id=? AND h.id=? AND old.id=? AND prior.id=?
           AND NOT EXISTS(SELECT 1 FROM zeek_candidate_inputs x WHERE x.snapshot_id IN (prior.id,live.id))"
    )?.exists([task,requirement,original,field(proof,"snapshot_id")?])?)
}

/// An already running former owner receives an advisory message in its next
/// exchange. This cannot add a user input, restart a turn or unblock a run.
pub fn released_duties(db: &Connection, lease: &execution::Lease) -> Result<Vec<String>> {
    let grant = &lease.configuration["mandate"];
    let Some(id) = grant["task_id"].as_str() else {
        return Ok(vec![]);
    };
    let task =
        json!({"id":id,"source_input_id":grant["input_id"],"objective_id":grant["objective_id"]});
    let mut labels = vec![];
    for claim in grant["source_passages"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|c| {
            c["owner"] == true
                && c["participants"]
                    .as_array()
                    .is_some_and(|team| team.len() > 1)
        })
    {
        let key = field(claim, "id")?;
        let other = db
            .prepare_cached(
                "SELECT owner_task_id FROM zeek_hyper_requirements
            WHERE id=? AND owner_task_id<>? AND source_input_id=?",
            )?
            .query_row([key, id, field(grant, "input_id")?], |r| {
                r.get::<_, String>(0)
            })
            .optional()?;
        if let Some(other) = other
            && handoffs::inquiry::released(db, &task, key, &other)?
        {
            labels.push(field(claim, "text")?.to_owned());
        }
    }
    Ok(labels)
}
