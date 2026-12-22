//! A copy worker obtains the exact scope, captures through the authorized
//! adapter and prepares verified content outside the writer. The publishing
//! transaction installs only an immutable baseline and ownership records.
use std::{
    collections::{BTreeMap, BTreeSet},
    path::PathBuf,
};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_security::PermissionLevel;
#[path = "captures.rs"]
mod captures;
#[path = "snapshot_review.rs"]
pub(crate) mod review;
pub use captures::{CaptureStage, capture_target, complete_capture, verify_current_capture};

use super::{JobLease, complete_job, conflict, field, validate_job_lease};
use crate::{
    Call, Error, Result, Store,
    artifacts::{load_blob, store_blob},
    conversations::workspaces,
    new_id, settings, utc_now,
};

fn mismatch() -> Error {
    conflict("The captured files or working copy no longer match the original scope.")
}

#[derive(Clone, PartialEq)]
pub struct CopyTarget {
    pub workspace_id: String,
    pub session_id: String,
    pub working_copy_id: String,
    pub snapshot_id: String,
    pub root_path: PathBuf,
    pub root_identity: Value,
    pub settings: Value,
    pub permission: PermissionLevel,
    pub permission_revision: u64,
    pub execution_mode: String,
    epoch: String,
    worker_token: String,
    job_id: Option<String>,
    run_id: Option<String>,
    generation: Option<i64>,
    operation_id: Option<String>,
    stage: &'static str,
    previous: Option<Value>,
    copy_version: i64,
    workspace_version: i64,
}

pub fn copy_target(db: &Connection, req: &Call, lease: &JobLease) -> Result<CopyTarget> {
    validate_job_lease(db, req, lease)?;
    if !matches!(lease.kind.as_str(), "working_copy" | "fork") {
        return Err(mismatch());
    }
    let copy_id = field(&lease.payload, "working_copy_id")?;
    let mut q=db.prepare_cached(
        "SELECT w.id,s.id,c.id,json_extract(c.snapshot_json,'$.base_snapshot_id'),
            w.canonical_root,w.root_identity,s.permission_level,s.permission_revision,c.version,w.version,s.execution_mode
         FROM zeek_working_copies c JOIN zeek_workspaces w ON w.id=c.workspace_id
         JOIN zeek_sessions s ON s.id=c.session_id AND s.workspace_id=w.id AND s.working_copy_id=c.id
         JOIN zeek_workspace_job_owners x ON x.job_id=c.job_id AND x.workspace_id=w.id
         WHERE c.id=?1 AND c.job_id=?2 AND s.id=?3 AND w.id=?4 AND c.capture_job_id=c.job_id
           AND c.status='preparing' AND w.deleted_at IS NULL AND w.archived_at IS NULL
           AND s.active_run_id IS NULL AND s.archived_at IS NULL AND s.deleted_at IS NULL
           AND w.canonical_root=json_extract(c.snapshot_json,'$.root_path')
           AND c.version=json_extract(c.snapshot_json,'$.version')
           AND c.status=json_extract(c.snapshot_json,'$.status')"
    )?;
    let mut rows = q.query(params![
        copy_id,
        lease.job_id,
        lease.session_id,
        lease.workspace_id
    ])?;
    let row = rows.next()?.ok_or_else(mismatch)?;
    let selected = capture_settings(settings::read(db)?["working_copies"].clone())?;
    Ok(CopyTarget {
        workspace_id: row.get(0)?,
        session_id: row.get(1)?,
        working_copy_id: row.get(2)?,
        snapshot_id: row.get(3)?,
        root_path: row.get::<_, String>(4)?.into(),
        root_identity: serde_json::from_str(&row.get::<_, String>(5)?)?,
        permission: serde_json::from_value(json!(row.get::<_, String>(6)?))?,
        permission_revision: row.get(7)?,
        copy_version: row.get(8)?,
        workspace_version: row.get(9)?,
        execution_mode: row.get(10)?,
        settings: selected,
        epoch: req.epoch.clone(),
        worker_token: lease.token.clone(),
        job_id: Some(lease.job_id.clone()),
        run_id: None,
        generation: None,
        operation_id: None,
        stage: "initial",
        previous: None,
    })
}

struct Expected {
    digest: String,
    size: u64,
}

pub struct CopyReceiver {
    #[cfg(windows)]
    reserved: std::sync::Arc<[PathBuf]>,
    holds: Vec<crate::artifacts::blob_guard::Hold>,
    target: CopyTarget,
    directory: PathBuf,
    pending: BTreeMap<String, Expected>,
    artifacts: BTreeMap<String, (String, u64)>,
    manifest: Vec<u8>,
    manifest_digest: String,
    file_limit: u64,
}

pub struct PreparedCopy {
    _holds: Vec<crate::artifacts::blob_guard::Hold>,
    target: CopyTarget,
    metadata: Value,
    batches: Vec<String>,
    changes: Vec<String>,
}

pub(super) fn path_key(path: &str) -> Result<String> {
    if path
        .split('/')
        .any(|part| part.eq_ignore_ascii_case(".zeek"))
    {
        return Err(mismatch());
    }
    manifest_key(path)
}

/// Legacy manifests may cover .zeek metadata. This key only indexes
/// sealed bytes. It never authorizes a capture, diff, restore or tool.
pub(super) fn manifest_key(path: &str) -> Result<String> {
    if path.is_empty()
        || path.contains(['\\', ':', '\0'])
        || path.split('/').any(|part| {
            let name = part
                .split('.')
                .next()
                .unwrap_or_default()
                .to_ascii_lowercase();
            part.is_empty()
                || part.ends_with([' ', '.'])
                || part.eq_ignore_ascii_case(".git")
                || matches!(name.as_str(), "nul" | "prn" | "aux" | "con")
                || (name.len() == 4
                    && (name.starts_with("lpt") || name.starts_with("com"))
                    && name.as_bytes()[3].is_ascii_digit())
        })
    {
        return Err(mismatch());
    }
    if cfg!(windows) {
        Ok(path.to_lowercase())
    } else {
        Ok(path.to_owned())
    }
}

fn capture_settings(mut selected: Value) -> Result<Value> {
    let exclude = selected["exclude"].as_array_mut().ok_or_else(mismatch)?;
    for pattern in [".git/", ".zeek/"] {
        if !exclude.iter().any(|value| *value == pattern) {
            exclude.push(json!(pattern));
        }
    }
    let include = selected["include"].as_array().ok_or_else(mismatch)?;
    for file in include {
        path_key(file.as_str().ok_or_else(mismatch)?)?;
    }
    Ok(selected)
}

fn verified_root(target: &CopyTarget) -> Result<()> {
    if !target.root_path.is_absolute()
        || workspaces::identity(&target.root_path).map_err(|_| mismatch())? != target.root_identity
    {
        return Err(mismatch());
    }
    Ok(())
}

fn limit(settings: &Value, key: &str) -> Result<u64> {
    settings[key]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or_else(mismatch)
}

pub fn prepare_copy(
    store: &Store,
    target: CopyTarget,
    manifest: Value,
    manifest_digest: &str,
) -> Result<CopyReceiver> {
    prepare_view(&store.view, target, manifest, manifest_digest)
}

pub(super) fn prepare_view(
    store: &crate::store::ReadView,
    target: CopyTarget,
    mut manifest: Value,
    manifest_digest: &str,
) -> Result<CopyReceiver> {
    if store.epoch() != target.epoch
        || manifest["schema_version"] != 1
        || manifest.as_object().map(|obj| obj.len()) != Some(3)
    {
        return Err(mismatch());
    }
    store.require_project_root(&target.root_path)?;
    verified_root(&target)?;
    manifest.sort_all_objects();
    let file_limit = limit(&target.settings, "max_file_bytes")?;
    let max_files = limit(&target.settings, "max_files")?;
    let total_limit = limit(&target.settings, "max_total_bytes")?;
    let files = manifest["files"].as_array().ok_or_else(mismatch)?;
    let dirs = manifest["directories"].as_array().ok_or_else(mismatch)?;
    if files.len() as u64 > max_files {
        return Err(mismatch());
    }
    let mut pending = BTreeMap::new();
    let mut file_keys = BTreeSet::new();
    let mut dirs_seen = BTreeSet::new();
    let mut total = 0u64;
    let mut previous = None;
    for f in files {
        let path = field(f, "path")?;
        let size = f["byte_length"].as_u64().ok_or_else(mismatch)?;
        let digest = field(f, "digest")?;
        total = total.checked_add(size).ok_or_else(mismatch)?;
        if f.as_object().map(|obj| obj.len()) != Some(4)
            || !f["executable"].is_boolean()
            || size > file_limit
            || total > total_limit
            || previous.is_some_and(|old| old >= path)
            || !file_keys.insert(path_key(path)?)
        {
            return Err(mismatch());
        }
        previous = Some(path);
        pending.insert(
            path.to_owned(),
            Expected {
                digest: digest.to_owned(),
                size,
            },
        );
    }
    for dir in dirs {
        let key = path_key(dir.as_str().ok_or_else(mismatch)?)?;
        if file_keys.contains(&key) || !dirs_seen.insert(key) {
            return Err(mismatch());
        }
    }
    for path in file_keys.iter().chain(&dirs_seen) {
        for (i, _) in path.match_indices('/') {
            if file_keys.contains(&path[..i]) {
                return Err(mismatch());
            }
        }
    }
    let data = serde_json::to_vec(&manifest)?;
    if crate::conversations::digest(&manifest)? != manifest_digest {
        return Err(mismatch());
    }
    Ok(CopyReceiver {
        #[cfg(windows)]
        reserved: store.reservations.clone(),
        holds: Vec::new(),
        target,
        directory: store.directory().to_owned(),
        pending,
        manifest: data,
        manifest_digest: manifest_digest.to_owned(),
        artifacts: BTreeMap::new(),
        file_limit,
    })
}

impl CopyReceiver {
    /// Called by the trusted snapshot visitor. Never open a path supplied
    /// by the model or re-read files from the mutable workspace here.
    pub fn file(&mut self, path: &str, bytes: &[u8]) -> Result<()> {
        let expected = self.pending.get(path).ok_or_else(mismatch)?;
        if expected.size != bytes.len() as u64 {
            return Err(mismatch());
        }
        if !self.artifacts.contains_key(&expected.digest) {
            self.holds.push(crate::artifacts::blob_guard::Hold::publish(
                &self.directory,
                &expected.digest,
            )?);
        }
        store_blob(&self.directory, &expected.digest, bytes, self.file_limit)?;
        self.artifacts
            .entry(expected.digest.clone())
            .or_insert((path.to_owned(), expected.size));
        self.pending.remove(path);
        Ok(())
    }

    pub fn finish(mut self) -> Result<PreparedCopy> {
        if !self.pending.is_empty() {
            return Err(mismatch());
        }
        for (digest, (_, size)) in &self.artifacts {
            load_blob(&self.directory, digest, *size, self.file_limit)?;
        }
        self.holds.push(crate::artifacts::blob_guard::Hold::publish(
            &self.directory,
            &self.manifest_digest,
        )?);
        store_blob(
            &self.directory,
            &self.manifest_digest,
            &self.manifest,
            self.manifest.len() as u64,
        )?;
        let changes = captures::differences(&self.directory, &self.target, &self.manifest)?;
        let time = utc_now();
        #[allow(unused_mut)]
        let mut metadata = json!({
            "manifest":{"digest":self.manifest_digest,"byte_length":self.manifest.len()},
            "kind":"snapshot","head":null,"diagnostic":null,"captured_at":time,
            "root_identity":self.target.root_identity,
            "capture_config_digest":zeekagent_verification::digest(&json!([
                "working-copy-capture/1",self.target.workspace_id,self.target.session_id,
                self.target.working_copy_id,self.target.root_identity,self.target.settings
            ]))
        });
        #[cfg(windows)]
        {
            let image = std::env::current_exe().map_err(|_| Error::unavailable())?;
            let denied = [
                self.directory.clone(),
                image.parent().ok_or_else(Error::unavailable)?.into(),
            ];
            let repo = zeekagent_sandbox::git::repository(
                &self.target.root_path,
                &self.target.root_identity,
                &denied,
                &self.reserved,
                self.target.stage == "initial",
            )
            .map_err(|_| mismatch())?;
            metadata["kind"] = json!(repo.kind);
            metadata["head"] = json!(repo.head);
            metadata["diagnostic"] = json!(repo.diagnostic);
        }
        self.artifacts.insert(
            self.manifest_digest.clone(),
            ("manifest.json".into(), self.manifest.len() as u64),
        );
        let mut batches = Vec::new();
        let mut rows = Vec::new();
        for (digest, (file, size)) in self.artifacts {
            let role = if digest == self.manifest_digest {
                "manifest"
            } else {
                "file"
            };
            let id = new_id("artifact");
            rows.push(json!({
                "id":id,"version":1,"created_at":time,"updated_at":time,"digest":digest,
                "media_type":"application/octet-stream","byte_length":size,"filename":file,
                "status":"ready","content_url":format!("/api/v1/artifacts/{id}/content"),
                "origin":{"kind":"snapshot","snapshot_role":role,"snapshot_id":self.target.snapshot_id,
                    "session_id":self.target.session_id,"job_id":self.target.job_id,
                    "run_id":self.target.run_id,"generation":self.target.generation,"operation_id":self.target.operation_id}
            }));
            if rows.len() == 256 {
                batches.push(serde_json::to_string(&rows)?);
                rows.clear();
            }
        }
        if !rows.is_empty() {
            batches.push(serde_json::to_string(&rows)?);
        }
        verified_root(&self.target)?;
        Ok(PreparedCopy {
            _holds: self.holds,
            target: self.target,
            metadata,
            batches,
            changes,
        })
    }
}

/// A working copy becomes ready only together with all immutable content
/// references, the parent pin and the original worker's completion receipt.
pub fn complete_copy(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    prepared: &PreparedCopy,
) -> Result<Value> {
    let target = copy_target(db, req, lease)?;
    if prepared.target != target {
        return Err(mismatch());
    }
    insert_snapshot(db, prepared)?;
    crate::conversations::forks::boundaries::confirm(
        db,
        &target.session_id,
        &target.working_copy_id,
        &target.snapshot_id,
        &req.now,
    )?;
    db.execute(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
         VALUES('snapshot',?,'working_copy',?,'Working copy baseline')",
        [&target.snapshot_id, &target.working_copy_id],
    )?;
    if lease.kind == "fork" {
        return complete_job(
            db,
            req,
            lease,
            "succeeded",
            json!({
                "kind":"fork","session_id":target.session_id,"working_copy_id":target.working_copy_id,
                "root_path":target.root_path,"projection_boundary":lease.payload["projection_boundary"]
            }),
            vec![],
        );
    }
    complete_job(
        db,
        req,
        lease,
        "succeeded",
        json!({
            "kind":"working_copy","working_copy_id":target.working_copy_id,
            "snapshot_id":target.snapshot_id,"root_path":target.root_path
        }),
        vec![],
    )
}

fn insert_snapshot(db: &Connection, prepared: &PreparedCopy) -> Result<()> {
    let target = &prepared.target;
    let meta = &prepared.metadata;
    db.execute(
        "INSERT INTO zeek_snapshots(id,workspace_id,created_at,snapshot_json) VALUES(?,?,?,?)",
        params![
            target.snapshot_id,
            target.workspace_id,
            field(meta, "captured_at")?,
            meta.to_string()
        ],
    )?;
    let mut insert=db.prepare_cached(
        "INSERT INTO zeek_artifacts(id,snapshot_json) SELECT json_extract(value,'$.id'),value FROM json_each(?)"
    )?;
    for batch in &prepared.batches {
        insert.execute([batch])?;
    }
    db.execute(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
         SELECT 'artifact',id,'snapshot',?1,'Immutable file snapshot content' FROM zeek_artifacts
         WHERE json_extract(snapshot_json,'$.origin.snapshot_id')=?1",
        [&target.snapshot_id],
    )?;
    Ok(())
}

pub(super) fn sync_job(db: &Connection, req: &Call, job: &Value, payload: &Value) -> Result<()> {
    let fork = job["kind"] == "fork" && payload["working_copy_id"].is_string();
    if (!fork && job["kind"] != "working_copy") || job["version"] == 1 {
        return Ok(());
    }
    let id = field(job, "id")?;
    let key = field(payload, "working_copy_id")?;
    let workspace = field(payload, "workspace_id")?;
    let status = field(job, "status")?;
    let copy:(String,i64)=db.query_row(
        "SELECT snapshot_json,version FROM zeek_working_copies WHERE id=? AND workspace_id=? AND job_id=?",
        [key,workspace,id],|r|Ok((r.get(0)?,r.get(1)?))
    ).optional()?.ok_or_else(mismatch)?;
    let mut body: Value = serde_json::from_str(&copy.0)?;
    let protection = matches!(
        status,
        "running" | "waiting_approval" | "cancelling" | "recovery_required"
    );
    if status == "running" {
        db.execute(
            "INSERT INTO zeek_workspace_job_owners(workspace_id,job_id) VALUES(?,?)",
            [workspace, id],
        )?;
    } else if !protection {
        db.execute(
            "DELETE FROM zeek_workspace_job_owners WHERE workspace_id=? AND job_id=?",
            [workspace, id],
        )?;
    }
    let next = match status {
        "succeeded" => {
            let result = &job["result"];
            let base = field(&body, "base_snapshot_id")?;
            if (!fork && result["snapshot_id"] != base)
                || result["working_copy_id"] != key
                || result["root_path"] != body["root_path"]
            {
                return Err(mismatch());
            }
            let captured:String=db.query_row(
                "SELECT s.snapshot_json FROM zeek_snapshots s
                 JOIN zeek_retention_pins p ON p.target_kind='snapshot' AND p.target_id=s.id
                 WHERE s.id=? AND s.workspace_id=? AND p.owner_kind='working_copy' AND p.owner_id=?",
                [base,workspace,key],|r|r.get(0)
            ).optional()?.ok_or_else(mismatch)?;
            let baseline: Value = serde_json::from_str(&captured)?;
            body["captured_at"] = json!(field(&baseline, "captured_at")?);
            body["kind"] = baseline["kind"].clone();
            body["base_head"] = baseline["head"].clone();
            "ready"
        }
        "running" | "queued" | "waiting_approval" | "cancelling" => "preparing",
        "recovery_required" => "unavailable",
        _ => "failed",
    };
    let capture = protection.then_some(id);
    body["version"] = json!(copy.1.checked_add(1).ok_or_else(mismatch)?);
    body["updated_at"] = json!(req.now);
    body["diagnostics"] = job["diagnostics"].clone();
    body["capture_job_id"] = json!(capture);
    body["status"] = json!(next);
    if db.execute(
        "UPDATE zeek_working_copies SET version=version+1,updated_at=?,status=?,capture_job_id=?,snapshot_json=?
         WHERE id=? AND version=? AND job_id=?",
        params![req.now,next,capture,body.to_string(),key,copy.1,id]
    )?!=1{return Err(mismatch());}
    Ok(())
}
