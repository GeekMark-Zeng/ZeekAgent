//! The development row retains the public pipeline representation. A seal
//! binds success to current run inputs, permissions and actual change ledgers.
use super::*;

pub(super) fn decode(raw: &str) -> Result<Pipeline> {
    let state: Pipeline = serde_json::from_str(raw).map_err(|_| conflict())?;
    state.plan.validate().map_err(translate)?;
    if state.revision == 0
        || state.owners.len() > 64
        || state.publication_receipts.len() > 1024
        || state.repair_requests.len() > 1024
        || state.repair_limit.is_some_and(|n| n > 3)
        || state.checks.keys().any(|id| state.plan.scope(id).is_err())
        || state
            .deliveries
            .keys()
            .any(|id| state.plan.module(id).is_err())
    {
        return Err(conflict());
    }
    Ok(state)
}

pub(super) fn current(db: &Connection, lease: &Lease) -> Result<Option<Pipeline>> {
    let raw:Option<String>=db.prepare_cached(
        "SELECT json_extract(d.snapshot_json,'$.module_pipeline') FROM zeek_developments d
           JOIN zeek_development_executions e ON e.development_id=d.id
           WHERE d.id=? AND d.session_id=? AND e.run_id=? AND e.epoch=?
             AND e.status='active' AND d.status='active' AND json_extract(d.snapshot_json,'$.active_run_id')=e.run_id
             AND json_extract(d.snapshot_json,'$.revision')=d.revision"
    )?.query_row(params![authority::identity(lease),lease.session_id,lease.run_id,
           lease.configuration["development_epoch"].as_i64()],|r|r.get(0)).optional()?.ok_or_else(conflict)?;
    raw.as_deref().map(decode).transpose()
}

pub(super) fn policy(db: &Connection, lease: &Lease) -> Result<String> {
    Ok(digest(&json!([
        crate::verification::live_policy(db, lease)?,
        lease.configuration["pipeline"],
        crate::settings::read(db)?["pipeline"]
    ])))
}

pub(super) fn save(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    before: Option<u64>,
    state: &Pipeline,
) -> Result<()> {
    transaction(db, req)?;
    let body = json!(state);
    configuration::validate_api("ModulePipelineState", &body)?;
    if db.execute(
        "UPDATE zeek_developments SET revision=revision+1,snapshot_json=json_set(snapshot_json,
         '$.revision',revision+1,'$.updated_at',?1,'$.module_pipeline',json(?2))
         WHERE id=?3 AND session_id=?4 AND status='active' AND json_extract(snapshot_json,'$.active_run_id')=?5
          AND json_extract(snapshot_json,'$.module_pipeline.revision') IS ?6",
        params![req.now,body.to_string(),authority::identity(lease),lease.session_id,lease.run_id,before])?!=1{
        return Err(stale());
    }
    db.execute(
        "DELETE FROM zeek_module_seals WHERE run_id=?",
        [&lease.run_id],
    )?;
    Ok(())
}

pub(super) fn revision(db: &Connection, run: &str) -> Result<u64> {
    if db
        .prepare_cached("SELECT 1 FROM zeek_run_inputs WHERE run_id=? AND status='pending'")?
        .exists([run])?
    {
        return Err(conflict());
    }
    Ok(db.query_row(
        "SELECT count(*) FROM zeek_run_inputs WHERE run_id=? AND status='applied'",
        [run],
        |r| r.get(0),
    )?)
}

pub(super) fn accepted(db: &Connection, lease: &Lease, state: &Pipeline) -> Result<bool> {
    if !state.complete().map_err(translate)? {
        return Ok(false);
    }
    for id in state.owners.values().filter(|id| id.as_str() != "main") {
        let task = get(db, id)?;
        if task["development_id"] != authority::identity(lease)
            || (task["status"] != "accepted" && task["result"]["main_takeover"] != true)
        {
            return Ok(false);
        }
    }
    Ok(true)
}

pub(super) fn seal(db: &Connection, lease: &Lease, view: &View, state: &Pipeline) -> Result<()> {
    if !accepted(db, lease, state)? {
        return Ok(());
    }
    let scope = authority::identity(lease);
    for module in &state.plan.modules {
        let item = &state.deliveries[&module.id];
        if item
            .snapshot
            .files
            .iter()
            .any(|(k, v)| view.published.get(k) != Some(v))
        {
            return Err(conflict());
        }
    }
    let policy = policy(db, lease)?;
    let input = revision(db, &lease.run_id)?;
    let permission = execution::permission_revision(db, &lease.session_id)?;
    for s in state.plan.scopes.iter().filter(|s| s.required()) {
        let receipt = &state.checks[&s.id];
        if receipt
            .snapshot
            .files
            .iter()
            .any(|(k, v)| view.published.get(k) != Some(v))
        {
            return Err(conflict());
        }
        release::verified(db, lease, receipt)?;
    }
    let changes = execution::recorded_changes(db, &lease.run_id)?;
    if changes["active_operations"] != 0 || changes["unknown_operations"] != 0 {
        return Err(Error::outstanding());
    }
    db.execute(
        "INSERT INTO zeek_module_seals(run_id,generation,development_id,working_copy_id,snapshot_id,permission_revision,
            input_revision,policy_digest,change_revision,state_digest)
         VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET generation=excluded.generation,
            working_copy_id=excluded.working_copy_id,snapshot_id=excluded.snapshot_id,
            permission_revision=excluded.permission_revision,input_revision=excluded.input_revision,
            policy_digest=excluded.policy_digest,change_revision=excluded.change_revision,state_digest=excluded.state_digest
            WHERE development_id=excluded.development_id",
         params![lease.run_id,lease.generation,scope,lease.working_copy_id,view.capture.snapshot_id,
           permission,input,policy,field(&changes,"revision")?,digest(&json!(state))])?;
    Ok(())
}

pub(in crate::delegations) fn incomplete(
    db: &Connection,
    run: &str,
    generation: i64,
) -> Result<bool> {
    type Seal = (
        String,
        String,
        Option<String>,
        Option<String>,
        Option<String>,
    );
    let stored:Option<Seal>=db.prepare_cached(
        "SELECT json_extract(d.snapshot_json,'$.module_pipeline'),c.snapshot_json,
             v.change_revision,v.state_digest,v.policy_digest
           FROM zeek_runs r JOIN zeek_development_executions x ON x.run_id=r.id
           JOIN zeek_developments d ON d.id=x.development_id AND d.session_id=r.session_id
           JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
           JOIN zeek_sessions s ON s.id=r.session_id
           LEFT JOIN zeek_module_seals v ON v.run_id=r.id AND v.generation=r.generation
             AND v.development_id=d.id AND v.working_copy_id=s.working_copy_id
             AND v.permission_revision=s.permission_revision
             AND v.input_revision=(SELECT count(*) FROM zeek_run_inputs WHERE run_id=r.id AND status='applied')
             AND NOT EXISTS(SELECT 1 FROM zeek_run_inputs WHERE run_id=r.id AND status='pending')
           WHERE r.id=? AND r.generation=? AND x.status='active' AND d.status='active'
             AND json_extract(d.snapshot_json,'$.module_pipeline') IS NOT NULL"
    )?.query_row(params![run,generation],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?))).optional()?;
    let Some((state, config, revision, seal, policy)) = stored else {
        return Ok(false);
    };
    let Some((change, stamp)) = revision.zip(seal) else {
        return Ok(true);
    };
    let cfg: Value = serde_json::from_str(&config)?;
    let current = digest(&json!([
        crate::verification::current_policy(db, run, generation, &cfg)?,
        cfg["pipeline"],
        crate::settings::read(db)?["pipeline"]
    ]));
    let state = decode(&state)?;
    for scope in state.plan.scopes.iter().filter(|s| s.required()) {
        let Some(check) = state.checks.get(&scope.id) else {
            return Ok(true);
        };
        if !crate::verification::module::retained(db, run, generation, check)? {
            return Ok(true);
        }
    }
    let ledger = execution::recorded_changes(db, run)?;
    Ok(!state.complete().map_err(translate)?
        || digest(&json!(state)) != stamp
        || policy.as_ref() != Some(&current)
        || ledger["revision"] != change
        || ledger["active_operations"] != 0
        || ledger["unknown_operations"] != 0)
}

pub(in crate::delegations) fn bind(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    id: &str,
    contract: &TaskContract,
) -> Result<()> {
    if lease.configuration["development_id"].is_null() {
        return if contract.owner_key.is_none() {
            Ok(())
        } else {
            Err(forbidden())
        };
    }
    let Some(mut state) = current(db, lease)? else {
        return if contract.owner_key.is_none() {
            Ok(())
        } else {
            Err(conflict())
        };
    };
    let prior = state.revision;
    state.bind(id, contract).map_err(translate)?;
    if state.revision != prior {
        save(db, req, lease, Some(prior), &state)?;
    }
    Ok(())
}

pub(in crate::delegations) fn reserved(db: &Connection, lease: &Lease) -> Result<Vec<String>> {
    let id = authority::identity(lease);
    let mut query=db.prepare_cached(
        "SELECT DISTINCT f.value FROM zeek_developments d,
           json_each(d.snapshot_json,'$.module_pipeline.plan.modules') m,json_each(m.value,'$.files') f
         WHERE d.id=? AND json_extract(m.value,'$.owner_key')<>'main'
           AND NOT EXISTS(SELECT 1 FROM zeek_delegations t
             WHERE t.development_id=d.id AND json_extract(t.snapshot_json,'$.contract.owner_key')=
               json_extract(m.value,'$.owner_key') AND json_extract(t.snapshot_json,'$.result.main_takeover')=1)"
    )?;
    Ok(query
        .query_map([id], |r| r.get(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?)
}

pub(in crate::delegations) fn input_versions(
    db: &Connection,
    lease: &Lease,
    contract: &TaskContract,
) -> Result<Option<Versions>> {
    let Some(owner) = contract.owner_key.as_deref() else {
        return Ok(Some(Versions::new()));
    };
    current(db, lease)?
        .ok_or_else(conflict)?
        .owner_inputs(owner)
        .map_err(translate)
}

pub(in crate::delegations) fn require_versions(
    db: &Connection,
    lease: &Lease,
    task: &Value,
    contract: &TaskContract,
) -> Result<()> {
    if contract.owner_key.is_some() {
        let actual = input_versions(db, lease, contract)?.ok_or_else(conflict)?;
        if json!(actual) != task["module_inputs"] {
            return Err(stale());
        }
    }
    Ok(())
}
