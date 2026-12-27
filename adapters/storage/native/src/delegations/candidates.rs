//! A disposable execution root reconstructed from the admitted snapshot and
//! committed candidate bytes. No untrusted pathname is joined before validation.
use super::*;
use crate::{Store, artifacts, conversations::workspaces, effects};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, OpenOptions},
    io::Write,
    path::{Path, PathBuf},
    sync::Arc,
};
use zeekagent_security::FileScope;

const LIMIT: u64 = 64 * 1024 * 1024;
const FILE_LIMIT: u64 = 4 * 1024 * 1024;

pub struct PrivateTree {
    pub path: PathBuf,
    pub identity: Value,
    _root: tempfile::TempDir,
}

pub fn candidate_task_id(db: &Connection, invocation: &str) -> Result<Option<String>> {
    let inv = execution::get_invocation(db, invocation)?;
    if inv["kind"] == "command_check" && inv["agent_ref"] == pipeline::REVIEWER {
        let candidate:Option<String>=db.prepare_cached(
         "SELECT candidate_id FROM zeek_module_reviews WHERE invocation_id=? AND run_id=? AND generation=?
           AND status='queued'"
        )?.query_row(params![invocation,inv["run_id"].as_str(),inv["generation"].as_i64()],|r|r.get(0))
         .optional()?.ok_or_else(forbidden)?;
        return Ok(candidate);
    }
    if inv["kind"] != "subagent" {
        return Ok(None);
    }
    let id = field(&inv, "task_id")?;
    let task = get(db, id)?;
    if task["run_id"] != inv["run_id"]
        || task["generation"] != inv["generation"]
        || task["invocation_id"] != invocation
        || task["status"] != "running"
        || inv["status"] != "running"
    {
        return Err(forbidden());
    }
    Ok(Some(id.to_owned()))
}

#[derive(Clone, Eq, PartialEq)]
pub(super) struct Blob {
    pub hash: String,
    pub length: u64,
    pub executable: bool,
}

impl Blob {
    pub(super) fn load(&self, dir: &Path) -> Result<Vec<u8>> {
        artifacts::load_blob(dir, &self.hash, self.length, FILE_LIMIT)
    }
}

#[derive(Clone)]
struct Edit {
    path: String,
    before: Option<String>,
    after: Option<Blob>,
}

pub(super) struct Frozen {
    pub root_digest: String,
    pub length: u64,
    edits: Vec<Edit>,
    scope: FileScope,
}

fn blob(metadata: &Value) -> Result<Blob> {
    Ok(Blob {
        hash: field(metadata, "digest")?.into(),
        length: metadata["byte_length"].as_u64().ok_or_else(conflict)?,
        executable: metadata["executable"].as_bool().unwrap_or(false),
    })
}

pub(super) fn frozen(
    db: &Connection,
    lease: &Lease,
    task: &Value,
    scope: FileScope,
) -> Result<Frozen> {
    let id = field(task, "id")?;
    let baseline = field(task, "baseline_snapshot_id")?;
    let contract: TaskContract = serde_json::from_value(task["contract"].clone())?;
    let raw:String=db.prepare_cached(
        "SELECT s.snapshot_json FROM zeek_snapshots s JOIN zeek_capture_links c ON c.snapshot_id=s.id
         JOIN zeek_retention_pins p ON p.target_kind='snapshot' AND p.target_id=s.id AND p.owner_kind='child'
         WHERE s.id=? AND c.stage='current' AND c.working_copy_id=? AND s.workspace_id=? AND p.owner_id=?
           AND c.run_id=? AND c.generation=?"
    )?.query_row(params![baseline,lease.working_copy_id,lease.workspace_id,id,lease.run_id,lease.generation],
       |r|r.get(0)).optional()?.ok_or_else(conflict)?;
    let meta: Value = serde_json::from_str(&raw)?;
    let reference = blob(&meta["manifest"])?;
    let mut edits = vec![];
    let mut stmt=db.prepare_cached(
        "SELECT o.id FROM zeek_operations o JOIN zeek_invocations i
             ON i.id=json_extract(o.snapshot_json,'$.invocation_id')
         WHERE o.run_id=? AND o.generation=? AND i.run_id=o.run_id AND i.generation=o.generation
           AND json_extract(i.snapshot_json,'$.task_id')=? AND json_extract(i.snapshot_json,'$.kind')='subagent'
           AND json_extract(o.snapshot_json,'$.normalized_action.tool') IN ('write_file','edit_file','delete_file')
           AND i.ordinal>?
           AND o.status IN ('running','unknown','succeeded') ORDER BY i.ordinal,o.rowid")?;
    let published = task["result"]["published_through"].as_u64().unwrap_or(0);
    for row in stmt.query_map(
        params![lease.run_id, lease.generation, id, published],
        |r| r.get::<_, String>(0),
    )? {
        let op_id = row?;
        let op = effects::get(db, &op_id)?;
        let ctx = &op["execution_context"];
        if op["status"] != "succeeded" {
            return Err(Error::outstanding());
        }
        if ctx["candidate_task_id"] != id || ctx["working_copy_id"] != json!(lease.working_copy_id)
        {
            return Err(conflict());
        }
        let result = effects::file_result(db, &op_id)?;
        let path = field(&result, "path")?;
        if !contract.writable_paths.iter().any(|p| p == path)
            || !scope.readable(path)
            || op["result"]["path"] != path
            || op["result"]["digest"] != result["digest"]
        {
            return Err(conflict());
        }
        let after = if let Some(artifact) = result["after_artifact_id"].as_str() {
            let meta = artifacts::get(db, artifact)?;
            if meta["origin"]["operation_id"] != op_id
                || meta["origin"]["path"] != path
                || meta["origin"]["file_state"] != "after"
                || meta["digest"] != result["digest"]
                || meta["status"] != "ready"
            {
                return Err(conflict());
            }
            Some(blob(&meta)?)
        } else if !result["digest"].is_null() {
            return Err(conflict());
        } else {
            None
        };
        edits.push(Edit {
            path: path.into(),
            before: result["before_digest"].as_str().map(String::from),
            after,
        });
    }
    Ok(Frozen {
        root_digest: reference.hash,
        length: reference.length,
        edits,
        scope,
    })
}

pub(super) struct Project {
    pub files: BTreeMap<String, Blob>,
    directories: BTreeSet<String>,
    pub changes: BTreeMap<String, (Option<Blob>, Option<Blob>)>,
}

pub(super) fn published(db: &Connection, id: &str, scope: FileScope) -> Result<Frozen> {
    require_published_capture(db, id)?;
    let raw: String = db
        .prepare_cached("SELECT snapshot_json FROM zeek_snapshots WHERE id=?")?
        .query_row([id], |r| r.get(0))?;
    let input = blob(&serde_json::from_str::<Value>(&raw)?["manifest"])?;
    Ok(Frozen {
        root_digest: input.hash,
        length: input.length,
        scope,
        edits: vec![],
    })
}

impl Frozen {
    pub fn project(self, dir: &Path) -> Result<Project> {
        let bytes = artifacts::load_blob(dir, &self.root_digest, self.length, LIMIT)?;
        let raw: Value = serde_json::from_slice(&bytes)?;
        if raw["schema_version"] != 1 || digest(&raw) != self.root_digest {
            return Err(conflict());
        }
        let mut files = BTreeMap::new();
        let mut directories = BTreeSet::new();
        for row in raw["files"].as_array().ok_or_else(conflict)? {
            let path = field(row, "path")?;
            if self.scope.readable(path) {
                core_task::leaf(path).map_err(translate)?;
                if files.insert(path.into(), blob(row)?).is_some() {
                    return Err(conflict());
                }
            }
        }
        for row in raw["directories"].as_array().ok_or_else(conflict)? {
            let path = row.as_str().ok_or_else(conflict)?;
            if self.scope.visible_directory(path) {
                core_task::leaf(path).map_err(translate)?;
                directories.insert(path.into());
            }
        }
        let mut changes = BTreeMap::new();
        for edit in self.edits {
            let old = files.remove(&edit.path);
            if old.as_ref().map(|b| &b.hash) != edit.before.as_ref() {
                return Err(conflict());
            }
            let change = changes.entry(edit.path.clone()).or_insert((old, None));
            change.1 = edit.after.clone();
            if let Some(next) = edit.after {
                let mut path = edit.path.as_str();
                while let Some((folder, _)) = path.rsplit_once('/') {
                    directories.insert(folder.into());
                    path = folder;
                }
                files.insert(edit.path, next);
            }
        }
        changes.retain(|_, (before, after)| before != after);
        Ok(Project {
            files,
            directories,
            changes,
        })
    }
}

impl Project {
    fn materialize(self, dir: &Path) -> Result<PrivateTree> {
        let root = tempfile::Builder::new()
            .prefix("zeek-child-")
            .rand_bytes(24)
            .tempdir()
            .map_err(|_| Error::unavailable())?;
        let path = root.path().to_owned();
        let identity = workspaces::identity(&path).map_err(|_| forbidden())?;
        for folder in self.directories {
            fs::create_dir(path.join(&folder)).map_err(|_| conflict())?;
        }
        let mut total = 0u64;
        for (key, file) in self.files {
            total = total
                .checked_add(file.length)
                .filter(|n| *n <= LIMIT)
                .ok_or_else(conflict)?;
            let bytes = file.load(dir)?;
            let mut target = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(path.join(key))
                .map_err(|_| conflict())?;
            target.write_all(&bytes).map_err(|_| conflict())?;
        }
        if workspaces::identity(&path).map_err(|_| conflict())? != identity {
            return Err(conflict());
        }
        Ok(PrivateTree {
            path,
            identity,
            _root: root,
        })
    }
}

enum Projected {
    Child(Frozen),
    Review(Project),
}

impl Projected {
    fn selected(db: &Connection, req: &Call, lease: &Lease, actor: &str) -> Result<Self> {
        execution::validate_lease(db, req, lease)?;
        if execution::get_invocation(db, actor)?["agent_ref"] == pipeline::REVIEWER {
            let binding = pipeline::access(db, lease, actor)?;
            let mut files = BTreeMap::new();
            let mut directories = BTreeSet::new();
            for (key, metadata) in binding["snapshot"]["files"]
                .as_object()
                .ok_or_else(conflict)?
            {
                core_task::leaf(key).map_err(translate)?;
                let mut part = key.as_str();
                while let Some((name, _)) = part.rsplit_once('/') {
                    directories.insert(name.to_owned());
                    part = name;
                }
                files.insert(key.clone(), blob(metadata)?);
            }
            return Ok(Self::Review(Project {
                files,
                directories,
                changes: Default::default(),
            }));
        }
        let (task, _, scope) = authority::verified_child(db, lease, actor)?;
        Ok(Self::Child(frozen(db, lease, &task, scope)?))
    }
    fn project(self, dir: &Path) -> Result<Project> {
        match self {
            Self::Review(p) => Ok(p),
            Self::Child(f) => f.project(dir),
        }
    }
}

/// The model needs selected policy documents only. Do not copy a child's
/// entire admitted tree to a temporary directory on every model request.
pub struct PrivateInstructions {
    projected: Option<Projected>,
    names: Vec<String>,
}

impl PrivateInstructions {
    pub fn select(
        db: &Connection,
        req: &Call,
        lease: &Lease,
        actor: &str,
        mut names: Vec<String>,
    ) -> Result<Self> {
        if candidate_task_id(db, actor)?.is_none() {
            return Err(conflict());
        }
        let scope = authority::guard(db, lease, actor, "read_file")?;
        names.retain(|name| name.rsplit('/').next() == Some("AGENTS.md") && scope.readable(name));
        let projected = (!names.is_empty())
            .then(|| Projected::selected(db, req, lease, actor))
            .transpose()?;
        Ok(Self { projected, names })
    }

    pub fn visit(
        self,
        dir: &Path,
        mut push: impl FnMut(&str, Option<Vec<u8>>) -> Result<()>,
    ) -> Result<()> {
        let Some(projection) = self.projected else {
            return Ok(());
        };
        let project = projection.project(dir)?;
        for name in self.names {
            let content = project
                .files
                .get(&name)
                .map(|blob| blob.load(dir))
                .transpose()?;
            push(&name, content)?;
        }
        Ok(())
    }
}

pub async fn private_tree(
    store: &Store,
    lease: Arc<Lease>,
    invocation: &str,
) -> Result<Option<PrivateTree>> {
    let actor = invocation.to_owned();
    let mut req = Call::new("openChildView");
    req.epoch = store.epoch().to_owned();
    let inputs = store
        .read(move |db| {
            if candidate_task_id(db, &actor)?.is_none() {
                return Ok(None);
            }
            Projected::selected(db, &req, &lease, &actor).map(Some)
        })
        .await?;
    let Some(frozen) = inputs else {
        return Ok(None);
    };
    let dir = store.directory().to_owned();
    tokio::task::spawn_blocking(move || frozen.project(&dir)?.materialize(&dir).map(Some))
        .await
        .map_err(|_| Error::unavailable())?
}
