//! Read bytes outside the writer; verify the ownership and operation fence
//! before trusting the projection. Candidate files never leak to a sibling.
use super::*;
use crate::effects::Owner;
use candidates::{Frozen, Project};
use std::path::Path;
use zeekagent_security::FileScope;

#[derive(Clone, serde::Serialize, serde::Deserialize)]
pub struct Capture {
    pub snapshot_id: String,
    pub policy_digest: String,
    pub environment_digest: String,
    pub capture_digest: String,
}

pub struct View {
    pub(super) capture: Capture,
    pub(super) files: Files,
    pub(super) published: Files,
    pub(super) sources: BTreeMap<String, String>,
    pub(super) actor: String,
    pub(super) child: Option<Value>,
    fence: String,
}

fn relevant(db: &Connection, lease: &Lease) -> Result<Vec<Value>> {
    let mut result = vec![];
    let mut query = db.prepare_cached(
        "SELECT id FROM zeek_delegations WHERE development_id=? AND run_id=? AND generation=?
         AND json_type(snapshot_json,'$.contract.owner_key')='text' ORDER BY id",
    )?;
    for row in query.query_map(
        params![authority::identity(lease), lease.run_id, lease.generation],
        |r| r.get::<_, String>(0),
    )? {
        result.push(get(db, &row?)?);
    }
    Ok(result)
}

fn fence(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    view: &Capture,
    actor: &str,
) -> Result<String> {
    execution::validate_lease(db, req, lease)?;
    execution::verify_current_capture(db, req, Owner::Run(lease), &view.snapshot_id)?;
    require_published_capture(db, &view.snapshot_id)?;
    if execution::effective_permission(db, req, lease)? < PermissionLevel::WorkspaceFull
        || view.snapshot_id.is_empty()
        || lease.working_copy_id.is_none()
        || lease.configuration["harness"]["mode"] != "standard"
        || authority::constraints(db, lease)?.pending()
        || lease.configuration["pipeline"]["enabled"] != true
        || crate::settings::read(db)?["pipeline"]["enabled"] != true
    {
        return Err(forbidden());
    }
    let latest:(i64,i64)=db.prepare_cached(
        "SELECT coalesce(max(rowid),0),coalesce(sum(status IN('running','unknown')),0)
          FROM zeek_operations WHERE run_id=? AND generation=?
           AND json_extract(snapshot_json,'$.normalized_action.tool')
             IN ('write_file','edit_file','delete_file','delete_directory','git_commit','git_pull','run_command')"
    )?.query_row(params![lease.run_id,lease.generation],|r|Ok((r.get(0)?,r.get(1)?)))?;
    if latest.1 != 0 {
        return Err(Error::outstanding());
    }
    let invocation = execution::get_invocation(db, actor)?;
    if invocation["kind"] == "subagent" {
        let (_, mandate, _) = authority::verified_child(db, lease, actor)?;
        if !mandate.tools.contains("publish_module_delivery") {
            return Err(forbidden());
        }
    } else {
        authority::live_parent(db, lease, actor)?;
    }
    let records = relevant(db, lease)?
        .into_iter()
        .map(|item| json!([item["id"], item["revision"], item["execution_epoch"]]))
        .collect::<Vec<_>>();
    Ok(digest(&json!([
        view,
        req.epoch,
        lease.token,
        lease.run_id,
        lease.generation,
        lease.working_copy_id,
        actor,
        execution::permission_revision(db, &lease.session_id)?,
        authority::constraints(db, lease)?,
        state::revision(db, &lease.run_id)?,
        state::policy(db, lease)?,
        records,
        latest.0
    ])))
}
impl View {
    pub(super) fn verify(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        actor: &str,
    ) -> Result<()> {
        if self.actor != actor || self.fence != fence(db, req, lease, &self.capture, actor)? {
            return Err(stale());
        }
        Ok(())
    }
    pub(super) fn image(&self, paths: &BTreeSet<String>) -> Result<Image> {
        let mut selected = Files::new();
        let mut candidate = None;
        for path in paths {
            let Some(value) = self.files.get(path) else {
                return Err(conflict().details(json!({"reason":"module_file_missing","path":path})));
            };
            selected.insert(path.clone(), value.clone());
            if let Some(child) = self.sources.get(path) {
                if candidate.is_some_and(|v| v != child.as_str()) {
                    return Err(conflict());
                }
                candidate = Some(child.as_str());
            }
        }
        Ok(Image::new(
            &self.capture.snapshot_id,
            &self.capture.capture_digest,
            selected,
            candidate,
        ))
    }
}

struct Overlay {
    task: String,
    paths: Vec<String>,
    data: Frozen,
}
struct Planned {
    published: Frozen,
    overlay: Vec<Overlay>,
    child: Option<Value>,
    capture: Capture,
    actor: String,
    fence: String,
}
fn plan(
    db: &Connection,
    req: &Call,
    owner: &Lease,
    capture: Capture,
    actor: String,
) -> Result<Planned> {
    let stamp = fence(db, req, owner, &capture, &actor)?;
    let parent_scope = authority::constraints(db, owner)?
        .restrict(FileScope::default())
        .map_err(translate)?;
    let mut overlay = vec![];
    let mut child = None;
    let caller = execution::get_invocation(db, &actor)?;
    let mut readable = parent_scope;
    for task in relevant(db, owner)? {
        if task["result"]["main_takeover"] == true
            || task["result"]["steering_retired"] == true
            || !matches!(
                task["status"].as_str(),
                Some("running" | "succeeded" | "blocked" | "failed")
            )
        {
            continue;
        }
        let contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
        let scope = contract.restrict(readable.clone()).map_err(translate)?;
        if caller["kind"] == "subagent" {
            if task["invocation_id"] != actor {
                continue;
            }
            readable = scope.clone();
            child = Some(task.clone());
        }
        overlay.push(Overlay {
            task: field(&task, "id")?.into(),
            paths: contract.writable_paths,
            data: candidates::frozen(db, owner, &task, scope)?,
        });
    }
    if caller["kind"] == "subagent" && child.is_none() {
        return Err(forbidden());
    }
    let published = candidates::published(db, &capture.snapshot_id, readable)?;
    Ok(Planned {
        published,
        overlay,
        child,
        capture,
        actor,
        fence: stamp,
    })
}
fn list(project: Project) -> Files {
    project
        .files
        .into_iter()
        .map(|(path, blob)| {
            (
                path,
                File {
                    digest: blob.hash,
                    byte_length: blob.length,
                    executable: blob.executable,
                },
            )
        })
        .collect()
}
impl Planned {
    fn resolve(self, dir: &Path) -> Result<View> {
        let published = list(self.published.project(dir)?);
        let mut files = published.clone();
        let mut sources = BTreeMap::new();
        for part in self.overlay {
            let mut own = list(part.data.project(dir)?);
            for key in part.paths {
                if sources.insert(key.clone(), part.task.clone()).is_some() {
                    return Err(conflict());
                }
                files.remove(&key);
                if let Some(file) = own.remove(&key) {
                    files.insert(key, file);
                }
            }
        }
        Ok(View {
            capture: self.capture,
            published,
            files,
            sources,
            child: self.child,
            actor: self.actor,
            fence: self.fence,
        })
    }
}

pub async fn inspect(
    store: &Store,
    lease: Arc<Lease>,
    actor: &str,
    capture: Capture,
) -> Result<View> {
    let mut req = Call::new("readDeliveryInputs");
    req.epoch = store.epoch().into();
    let id = actor.to_owned();
    let planned = store
        .read(move |db| plan(db, &req, &lease, capture, id))
        .await?;
    let path = store.directory().to_owned();
    tokio::task::spawn_blocking(move || planned.resolve(&path))
        .await
        .map_err(|_| Error::unavailable())?
}
