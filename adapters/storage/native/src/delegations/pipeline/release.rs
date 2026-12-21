//! The ordinary child-acceptance endpoint and the module endpoint must both
//! validate the same reviewed version. A task's success does not sign a module.
use super::*;

pub(in crate::delegations) struct Bound {
    pub declared: Files,
    pub dependencies: Files,
}

pub(super) fn verified(db: &Connection, lease: &Lease, receipt: &Check) -> Result<()> {
    let actual = digest(&json!(receipt));
    let expected:Option<(String,String)>=db.prepare_cached(
        "SELECT m.result_json,m.result_digest FROM zeek_module_reviews m
           JOIN zeek_invocations i ON i.id=m.invocation_id AND i.run_id=m.run_id AND i.generation=m.generation
         WHERE m.run_id=? AND m.generation=? AND m.development_id=? AND m.working_copy_id=?
           AND m.scope_id=? AND m.fingerprint=? AND m.invocation_id=? AND m.status='passed' AND i.status='succeeded'
           AND m.permission_revision=? AND m.input_revision=? AND m.policy_digest=?"
    )?.query_row(params![lease.run_id,lease.generation,authority::identity(lease),lease.working_copy_id,
        receipt.scope_id,receipt.fingerprint,receipt.task_id,execution::permission_revision(db,&lease.session_id)?,
        state::revision(db,&lease.run_id)?,state::policy(db,lease)?],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    let (raw, sealed) = expected.ok_or_else(conflict)?;
    if actual != sealed
        || digest(&serde_json::from_str(&raw)?) != sealed
        || !crate::verification::module::retained(db, &lease.run_id, lease.generation, receipt)?
    {
        return Err(conflict());
    }
    Ok(())
}

pub(super) fn check(
    db: &Connection,
    lease: &Lease,
    state: &Pipeline,
    id: &str,
    version: u64,
) -> Result<()> {
    state.require_local(id, version).map_err(translate)?;
    for s in state
        .plan
        .scopes
        .iter()
        .filter(|v| v.required() && v.level == "module" && v.module_ids[0] == id)
    {
        verified(db, lease, state.checks.get(&s.id).ok_or_else(conflict)?)?;
    }
    Ok(())
}

pub(in crate::delegations) fn release(
    db: &Connection,
    lease: &Lease,
    task: &Value,
    selected: Option<(&str, u64)>,
) -> Result<Option<Bound>> {
    let Some(owner) = task["contract"]["owner_key"].as_str() else {
        return if selected.is_none() {
            Ok(None)
        } else {
            Err(forbidden())
        };
    };
    let state = state::current(db, lease)?.ok_or_else(conflict)?;
    let assignment = field(task, "id")?;
    if state.owners.get(owner).map(String::as_str) != Some(assignment) {
        return Err(forbidden());
    }
    let spec: TaskContract = serde_json::from_value(task["contract"].clone())?;
    state::require_versions(db, lease, task, &spec)?;
    let mut declared = Files::new();
    let mut dependencies = Files::new();
    for m in state
        .plan
        .modules
        .iter()
        .filter(|m| m.owner_key == owner && selected.is_none_or(|s| s.0 == m.id))
    {
        let item = state.deliveries.get(&m.id).ok_or_else(conflict)?;
        if item.owner_epoch != task["execution_epoch"].as_u64()
            || item.snapshot.source_task_id.as_deref() != Some(assignment)
            || selected.is_some_and(|s| s.1 != item.version)
        {
            return Err(stale());
        }
        check(db, lease, &state, &m.id, item.version)?;
        for key in &m.files {
            let f = item.snapshot.files.get(key).ok_or_else(conflict)?;
            if declared
                .insert(key.clone(), f.clone())
                .is_some_and(|old| old != *f)
            {
                return Err(conflict());
            }
        }
        for (path, file) in &item.snapshot.files {
            if !m.files.contains(path) {
                dependencies.insert(path.clone(), file.clone());
            }
        }
        for name in item.dependency_versions.keys() {
            let other = state.deliveries.get(name).ok_or_else(conflict)?;
            dependencies.extend(other.snapshot.files.clone());
        }
        for s in state
            .plan
            .scopes
            .iter()
            .filter(|v| v.required() && v.level == "module" && v.module_ids[0] == m.id)
        {
            dependencies.extend(state.checks[&s.id].snapshot.files.clone());
        }
    }
    dependencies.retain(|path, _| !declared.contains_key(path));
    if declared.is_empty() || selected.is_none() && declared.len() != spec.writable_paths.len() {
        return Err(conflict());
    }
    Ok(Some(Bound {
        declared,
        dependencies,
    }))
}

pub(super) fn owner(
    db: &Connection,
    lease: &Lease,
    id: &str,
    version: u64,
) -> Result<Option<(String, u64, bool)>> {
    let state = state::current(db, lease)?.ok_or_else(conflict)?;
    let module = state.plan.module(id).map_err(translate)?;
    check(db, lease, &state, id, version)?;
    let child = state.owners.get(&module.owner_key).ok_or_else(conflict)?;
    if child == "main" {
        return Ok(None);
    }
    let task = get(db, child)?;
    if task["result"]["main_takeover"] == true || task["status"] == "accepted" {
        return Ok(None);
    }
    if task["status"] != "succeeded"
        || task["run_id"] != lease.run_id
        || task["generation"] != lease.generation
    {
        return Err(conflict().details(json!({"reason":"awaiting_module_owner"})));
    }
    let last = state
        .plan
        .modules
        .iter()
        .filter(|m| m.owner_key == module.owner_key && m.id != id)
        .all(|m| {
            state
                .deliveries
                .get(&m.id)
                .is_some_and(|v| v.status == core_task::deliveries::DeliveryStatus::Accepted)
        });
    Ok(Some((
        child.clone(),
        task["revision"].as_u64().ok_or_else(conflict)?,
        last,
    )))
}

pub async fn prepare_merge(
    store: &Store,
    lease: Arc<Lease>,
    parent: &str,
    id: &str,
    version: u64,
    current: &str,
) -> Result<Option<Publication>> {
    let worker = lease.clone();
    let module = id.to_owned();
    let actor = parent.to_owned();
    let mut req = Call::new("validateModuleMerge");
    req.epoch = store.epoch().into();
    let selected = store
        .read(move |db| {
            execution::validate_lease(db, &req, &worker)?;
            if !authority::live_parent(db, &worker, &actor)?.contains("accept_module_delivery") {
                return Err(forbidden());
            }
            owner(db, &worker, &module, version)
        })
        .await?;
    let Some((task, revision, last)) = selected else {
        return Ok(None);
    };
    let selector = if last {
        publication::Selector::All
    } else {
        publication::Selector::Module(id.to_owned(), version)
    };
    publication::prepare_for(
        store,
        lease,
        parent,
        &task,
        revision,
        Some(current),
        selector,
    )
    .await
    .map(Some)
}
