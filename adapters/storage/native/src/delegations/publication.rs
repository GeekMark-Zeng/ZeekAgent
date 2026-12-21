//! Publication is a compare-and-swap through the ordinary file broker.
//! A successful child may propose bytes, never the authority that applies them.
use super::*;
use crate::{
    Store,
    effects::{self, Owner},
};
use base64::{Engine as _, engine::general_purpose::STANDARD};
use std::{collections::BTreeMap, sync::Arc};
use zeekagent_model_api::ToolCall;

const PREFIX: &str = "accept-child/";

pub(super) fn authorized(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    tool: &str,
    key: &str,
) -> Result<Option<String>> {
    if !key.starts_with(PREFIX) {
        return Ok(None);
    }
    if !matches!(tool, "write_file" | "delete_file") {
        return Err(forbidden());
    }
    let (id,path,after):(String,String,Option<String>)=db.prepare_cached(
       "SELECT p.task_id,p.path,p.after_digest FROM zeek_candidate_publications p
        JOIN zeek_delegations d ON d.id=p.task_id AND d.revision=p.revision AND d.parent_id=p.parent_id
         AND d.generation=p.generation AND d.run_id=p.run_id
         AND d.status IN ('succeeded','accepted','failed','blocked','cancelled')
        JOIN zeek_sessions s ON s.id=d.session_id AND s.permission_revision=d.permission_revision
        WHERE p.run_id=? AND p.generation=? AND p.parent_id=? AND p.token=? AND p.logical_key=?
         AND p.operation_id IS NULL AND d.development_id=? AND d.working_copy_id IS s.working_copy_id"
    )?.query_row(params![lease.run_id,lease.generation,actor,lease.token,key,authority::identity(lease)],
          |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?.ok_or_else(forbidden)?;
    let task = get(db, &id)?;
    let contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
    let (mandate, _) = authority::mandate(db, lease, actor, &contract)?;
    if digest(&json!(mandate)) != task["admission_digest"]
        || !contract.writable_paths.contains(&path)
        || (tool == "delete_file") != after.is_none()
        || !authority::live_parent(db, lease, actor)?.contains(tool)
    {
        return Err(forbidden());
    }
    Ok(Some(path))
}

pub(crate) fn verify_publication(
    db: &Connection,
    lease: &Lease,
    op: &Value,
    path: &str,
    before: Option<&str>,
    after: Option<&str>,
) -> Result<()> {
    let key: String = db
        .prepare_cached("SELECT logical_key FROM zeek_operations WHERE id=?")?
        .query_row([field(op, "id")?], |row| row.get(0))?;
    if key.starts_with(PREFIX)&&!db.prepare_cached(
       "SELECT 1 FROM zeek_candidate_publications WHERE run_id=? AND generation=? AND parent_id=?
        AND token=? AND logical_key=? AND path=? AND before_digest IS ? AND after_digest IS ?
        AND operation_id IS NULL"
    )?.exists(params![lease.run_id,lease.generation,field(op,"invocation_id")?,lease.token,key,path,before,after])?{
        return Err(forbidden())
    }
    Ok(())
}

struct Write {
    path: String,
    before: Option<String>,
    after: Option<String>,
    key: String,
    tool: ToolCall,
    observed: Option<String>,
}

pub struct Publication {
    pub(super) parent: String,
    pub(super) task: String,
    pub(super) revision: u64,
    pub(super) takeover: bool,
    scope: Selector,
    lease: String,
    plan: Vec<Write>,
    pending: Vec<usize>,
}

#[derive(Clone)]
pub(super) enum Selector {
    All,
    Module(String, u64),
    Takeover,
}
impl Selector {
    fn module(&self) -> Option<(&str, u64)> {
        match self {
            Self::Module(id, n) => Some((id, *n)),
            _ => None,
        }
    }
    fn required(
        &self,
        db: &Connection,
        lease: &Lease,
        task: &Value,
    ) -> Result<Option<pipeline::Bound>> {
        if matches!(self, Self::Takeover) {
            return Ok(None);
        }
        pipeline::release(db, lease, task, self.module())
    }
}

impl Publication {
    pub fn calls(&self) -> impl Iterator<Item = (&str, &ToolCall)> {
        self.pending.iter().map(|&pos| {
            let write = &self.plan[pos];
            (write.key.as_str(), &write.tool)
        })
    }
}

fn proposal(
    db: &Connection,
    lease: &Lease,
    parent: &str,
    id: &str,
    version: u64,
    takeover: bool,
) -> Result<(Value, zeekagent_security::FileScope)> {
    let task = get(db, id)?;
    current(
        db,
        &task,
        version,
        u64::try_from(lease.generation).map_err(|_| conflict())?,
    )?;
    let status: Status = serde_json::from_value(task["status"].clone())?;
    status
        .next(if takeover {
            Transition::Takeover
        } else {
            Transition::Accept
        })
        .map_err(translate)?;
    controls::settled(db, &task)?;
    if task["run_id"]!=lease.run_id ||task["generation"]!=lease.generation
        ||task["development_id"]!=authority::identity(lease)|| !db.prepare_cached(
            "SELECT 1 FROM zeek_delegations WHERE id=? AND parent_id=? AND permission_revision=?"
        )?.exists(params![id,parent,execution::permission_revision(db,&lease.session_id)?])?{
        return Err(conflict())
    }
    let contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
    let (binding, scope) = authority::mandate(db, lease, parent, &contract)?;
    if digest(&json!(binding)) != task["admission_digest"]
        || !authority::live_parent(db, lease, parent)?.contains("reply_agent_task")
    {
        return Err(forbidden());
    }
    for predecessor in &contract.depends_on {
        let prior = get(db, predecessor)?;
        if prior["status"] != "accepted"
            || prior["development_id"] != task["development_id"]
            || prior["revision"] != task["result"]["dependencies"][predecessor]
        {
            return Err(conflict());
        }
    }
    Ok((task, scope))
}

fn observed(db: &Connection, lease: &Lease, parent: &str, write: &Write) -> Result<Option<String>> {
    let Some(op) = effects::registered(db, Owner::Run(lease), &write.key)? else {
        return Ok(None);
    };
    if op["generation"] != lease.generation
        || op["invocation_id"] != parent
        || op["target"]["path"] != write.path
        || op["normalized_action"]["tool"] != write.tool.name
        || !op["execution_context"]["candidate_task_id"].is_null()
    {
        return Err(conflict());
    }
    match op["status"].as_str() {
        Some("not_started") => return Ok(None),
        Some("succeeded") => {}
        Some("running" | "unknown") => return Err(Error::outstanding()),
        _ => return Err(conflict()),
    }
    let id = field(&op, "id")?;
    let result = effects::file_result(db, id)?;
    if result["before_digest"] != json!(write.before)
        || result["digest"] != json!(write.after)
        || op["result"]["path"] != result["path"]
        || op["result"]["digest"] != result["digest"]
    {
        return Err(conflict());
    }
    Ok(Some(id.into()))
}

fn reserve(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    publication: &mut Publication,
) -> Result<()> {
    execution::validate_lease(db, req, lease)?;
    let (task, _) = proposal(
        db,
        lease,
        &publication.parent,
        &publication.task,
        publication.revision,
        publication.takeover,
    )?;
    let reviewed = publication.scope.required(db, lease, &task)?;
    for (index, write) in publication.plan.iter().enumerate() {
        if reviewed.as_ref().is_some_and(|bound| {
            bound.declared.get(&write.path).map(|f| &f.digest) != write.after.as_ref()
        }) {
            return Err(conflict());
        }
        let applied = observed(db, lease, &publication.parent, write)?;
        if applied.is_some() {
            if write.observed != write.after {
                return Err(conflict());
            }
        } else {
            if write.observed != write.before {
                return Err(conflict());
            }
            publication.pending.push(index);
        }
        if db.execute(
          "INSERT INTO zeek_candidate_publications(task_id,revision,run_id,generation,parent_id,token,
              path,before_digest,after_digest,logical_key,operation_id)
           VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11)
           ON CONFLICT(task_id,revision,path) DO UPDATE SET token=?6,operation_id=?11
            WHERE run_id=?3 AND generation=?4 AND parent_id=?5 AND logical_key=?10 AND before_digest IS ?8
            AND after_digest IS ?9 AND (operation_id IS NULL OR operation_id=?11)",
            params![publication.task,publication.revision,lease.run_id,lease.generation,publication.parent,
                lease.token,write.path,write.before,write.after,write.key,applied]
        )?!=1{return Err(conflict())}
    }
    Ok(())
}

/// Resolve all preimages before dispatching any write. The broker repeats the
/// precondition against the live root, including absent targets, before effects.
pub async fn prepare_accept(
    store: &Store,
    lease: Arc<Lease>,
    parent: &str,
    id: &str,
    version: u64,
    current_snapshot: Option<&str>,
) -> Result<Publication> {
    prepare_delivery(store, lease, parent, id, version, current_snapshot, false).await
}

pub async fn prepare_delivery(
    store: &Store,
    lease: Arc<Lease>,
    parent: &str,
    id: &str,
    version: u64,
    current_snapshot: Option<&str>,
    takeover: bool,
) -> Result<Publication> {
    let selected = if takeover {
        Selector::Takeover
    } else {
        Selector::All
    };
    prepare_for(
        store,
        lease,
        parent,
        id,
        version,
        current_snapshot,
        selected,
    )
    .await
}

pub(super) async fn prepare_for(
    store: &Store,
    lease: Arc<Lease>,
    parent: &str,
    id: &str,
    version: u64,
    current_snapshot: Option<&str>,
    scope: Selector,
) -> Result<Publication> {
    let takeover = matches!(scope, Selector::Takeover);
    let selection = scope.clone();
    let owner = lease.clone();
    let actor = parent.to_owned();
    let task = id.to_owned();
    let current = current_snapshot.map(String::from);
    let mut req = Call::new("prepareChildAcceptance");
    req.epoch = store.epoch().into();
    let mut check = Call::new("validateChildInputs");
    check.epoch = req.epoch.clone();
    let data = store
        .read(move |db| {
            execution::validate_lease(db, &check, &owner)?;
            let (row, scope) = proposal(db, &owner, &actor, &task, version, takeover)?;
            let reviewed = selection.required(db, &owner, &row)?;
            if (takeover && row["contract"]["owner_key"].is_string())
                || row["invocation_id"].is_null()
                || row["contract"]["writable_paths"]
                    .as_array()
                    .is_some_and(Vec::is_empty)
            {
                return Ok(None);
            }
            let live = current.as_deref().ok_or_else(conflict)?;
            execution::verify_current_capture(db, &check, Owner::Run(&owner), live)?;
            let parent_files = authority::constraints(db, &owner)?
                .restrict(Default::default())
                .map_err(translate)?;
            let working = candidates::published(db, live, parent_files)?;
            let frozen = candidates::frozen(db, &owner, &row, scope)?;
            Ok(Some((working, frozen, reviewed)))
        })
        .await?;
    let dir = store.directory().to_owned();
    let id = id.to_owned();
    let mut publication = Publication {
        parent: parent.into(),
        task: id.clone(),
        revision: version,
        takeover,
        scope,
        lease: lease.token.clone(),
        plan: vec![],
        pending: vec![],
    };
    if let Some((working, frozen, reviewed)) = data {
        publication.plan = tokio::task::spawn_blocking(move || {
            let live = working.project(&dir)?;
            let candidate = frozen.project(&dir)?;
            if let Some(bound) = &reviewed {
                for (required, actual) in [
                    (&bound.declared, &candidate.files),
                    (&bound.dependencies, &live.files),
                ] {
                    if required.iter().any(|(name, file)| {
                        actual.get(name).is_none_or(|blob| {
                            blob.hash != file.digest
                                || blob.length != file.byte_length
                                || blob.executable != file.executable
                        })
                    }) {
                        return Err(conflict());
                    }
                }
            }
            let mut total = 0u64;
            let mut writes = vec![];
            for (path, (old, new)) in candidate.changes {
                if reviewed
                    .as_ref()
                    .is_some_and(|bound| !bound.declared.contains_key(&path))
                {
                    continue;
                }
                let before = old.map(|v| v.hash);
                let after = new.as_ref().map(|v| v.hash.clone());
                let key = format!("{PREFIX}{id}/{version}/{}", digest(&json!(path)));
                let mut args = json!({"path":path});
                if let Some(prior) = &before {
                    args["expected_digest"] = json!(prior);
                }
                let name = if let Some(output) = new {
                    total = total
                        .checked_add(output.length)
                        .filter(|&n| n <= 64 * 1024 * 1024)
                        .ok_or_else(conflict)?;
                    args["content"] = json!(STANDARD.encode(output.load(&dir)?));
                    args["encoding"] = json!("base64");
                    "write_file"
                } else {
                    "delete_file"
                };
                let tool = ToolCall {
                    call_id: format!("publish_{}", writes.len()),
                    name: name.into(),
                    arguments: args
                        .as_object_mut()
                        .map(std::mem::take)
                        .ok_or_else(conflict)?,
                };
                let observed = live.files.get(&path).map(|b| b.hash.clone());
                writes.push(Write {
                    path,
                    before,
                    after,
                    key,
                    tool,
                    observed,
                });
            }
            Ok::<_, Error>(writes)
        })
        .await
        .map_err(|_| Error::unavailable())??;
    }
    store
        .write(move |db| {
            reserve(db, &req, &lease, &mut publication)?;
            Ok(publication)
        })
        .await
}

/// A prepared proposal is opaque. Every effect receipt must be in the current
/// parent ledger. A failure or an unknown outcome leaves the task unaccepted.
pub fn accept(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    publication: Publication,
) -> Result<Value> {
    execution::validate_lease(db, req, lease)?;
    if publication.lease != lease.token {
        return Err(stale());
    }
    let (mut task, _) = proposal(
        db,
        lease,
        &publication.parent,
        &publication.task,
        publication.revision,
        publication.takeover,
    )?;
    let mut files = BTreeMap::new();
    let reviewed = publication.scope.required(db, lease, &task)?;
    for write in &publication.plan {
        if reviewed.as_ref().is_some_and(|bound| {
            bound.declared.get(&write.path).map(|f| &f.digest) != write.after.as_ref()
        }) {
            return Err(conflict());
        }
        let applied = observed(db, lease, &publication.parent, write)?.ok_or_else(conflict)?;
        if db.execute(
            "UPDATE zeek_candidate_publications SET operation_id=?1 WHERE task_id=?2 AND revision=?3
             AND run_id=?4 AND generation=?5 AND parent_id=?6 AND token=?7 AND path=?8 AND logical_key=?9
             AND before_digest IS ?10 AND after_digest IS ?11 AND (operation_id IS NULL OR operation_id=?1)",
             params![applied,publication.task,publication.revision,lease.run_id,lease.generation,
                publication.parent,lease.token,write.path,write.key,write.before,write.after]
        )?!=1{return Err(conflict())}
        files.insert(write.path.clone(), applied);
    }
    if publication.scope.module().is_some() {
        return Ok(task);
    }
    if let Some(actor) = task["invocation_id"].as_str() {
        let ordinal: u64 = db
            .prepare_cached("SELECT ordinal FROM zeek_invocations WHERE id=? AND run_id=?")?
            .query_row([actor, &lease.run_id], |r| r.get(0))?;
        task["result"]["published_through"] = json!(ordinal);
    }
    task["result"]["applied_operations"] = json!(files);
    if publication.takeover {
        controls::change_dependencies(db, &task)?;
        task["result"]["main_takeover"] = json!(true);
        save(db, &mut task, Transition::Takeover)?;
    } else {
        save(db, &mut task, Transition::Accept)?;
    }
    Ok(task)
}
