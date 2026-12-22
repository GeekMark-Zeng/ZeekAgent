//! Portable workspaces. Input files are read exactly once before enqueue.
//! Workers read a digest-bound, immutable ZIP even after a restart. The
//! original source, credentials, runtime leases and checkpoints are not reused.
mod capture;
mod graph;
mod install;
mod manifest;

use super::{current, digest, exports, parameter, require_workspace, workspaces};
use crate::{
    Call, Error, Reply, RequestKey, Result, Store, artifacts, configuration, emit,
    execution::{self, JobLease},
    new_id, workflows,
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};
use zeekagent_models::client::Cancellation;

type Files = BTreeMap<String, Vec<u8>>;
type Modes = BTreeSet<String>;
const LOCAL: &[&str] = &["configuration", "agents", "skills", "memories"];

fn invalid() -> Error {
    Error::new(
        422,
        "invalid_request",
        "The workspace package or its internal references are invalid.",
    )
}
fn changed() -> Error {
    Error::new(
        412,
        "version_conflict",
        "The destination, authority or selected data changed during transfer.",
    )
}
fn large() -> Error {
    Error::new(
        413,
        "payload_too_large",
        "The workspace package exceeds the export limit.",
    )
}
fn field<'a>(item: &'a Value, key: &str) -> Result<&'a str> {
    item[key]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .ok_or_else(invalid)
}
fn list<'a>(item: &'a Value, key: &str) -> Result<&'a [Value]> {
    item[key].as_array().map(Vec::as_slice).ok_or_else(invalid)
}
fn selected(value: &Value, name: &str) -> bool {
    value["selection"]
        .as_array()
        .is_some_and(|v| v.iter().any(|k| k == name))
}
fn sha(data: &[u8]) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(data)))
}
fn max_size(db: &Connection) -> Result<u64> {
    crate::settings::read(db)?["exports"]["max_bytes"]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or_else(Error::unavailable)
}

pub(super) fn binding(db: &Connection, workspace: &str) -> Result<Value> {
    require_workspace(db, workspace, true)?;
    let (root, raw, epoch): (String, String, i64) = db
        .prepare_cached(
            "SELECT canonical_root,root_identity,location_epoch FROM zeek_workspaces WHERE id=?",
        )?
        .query_row([workspace], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?;
    let id: Value = serde_json::from_str(&raw)?;
    let path = Path::new(&root);
    crate::history::cutover::check_registered_root(db, path)?;
    if !path.is_absolute()
        || !crate::profile::plain(path, true)?
        || workspaces::identity(path).map_err(|_| changed())? != id
    {
        return Err(changed());
    }
    Ok(json!({"workspace_id":workspace,"root":root,"root_identity":id,"location_epoch":epoch}))
}

fn bound(db: &Connection, data: &Value) -> Result<()> {
    let view = binding(db, field(data, "workspace_id")?)?;
    if view
        .as_object()
        .ok_or_else(invalid)?
        .iter()
        .any(|(k, v)| &data[k] != v)
    {
        return Err(changed());
    }
    Ok(())
}

struct Plan {
    payload: Value,
    versions: Vec<(String, i64)>,
    max: u64,
    files: Files,
    executable: Modes,
}

struct Prepared {
    payload: Value,
    versions: Vec<(String, i64)>,
    max: u64,
    _hold: artifacts::blob_guard::Hold,
}

impl Plan {
    fn freeze(self, root: &Path) -> Result<Prepared> {
        let Self {
            mut payload,
            versions,
            max,
            files,
            executable,
        } = self;
        let content = exports::render::package(files, &executable, max)?;
        let hash = sha(&content);
        let hold = artifacts::blob_guard::Hold::publish(root, &hash)?;
        artifacts::store_blob(root, &hash, &content, max)?;
        payload["archive_id"] = json!(new_id("artifact"));
        payload["archive_digest"] = json!(hash);
        payload["archive_bytes"] = json!(content.len());
        Ok(Prepared {
            payload,
            versions,
            max,
            _hold: hold,
        })
    }
}

fn accept(db: &Connection, req: &Call, prepared: &Prepared) -> Result<Reply> {
    let data = &prepared.payload;
    let ws = parameter(req, "workspace_id")?;
    bound(db, data)?;
    if data["workspace_id"] != ws
        || max_size(db)? != prepared.max
        || current(db, "workspace", ws)?["configuration_version"] != data["configuration_version"]
    {
        return Err(changed());
    }
    if selected(data, "sessions")
        && req.operation == "exportWorkspace"
        && capture::sessions(db, ws)? != prepared.versions
    {
        return Err(changed());
    }
    let kind = if req.operation == "exportWorkspace" {
        "workspace_export"
    } else {
        "workspace_import"
    };
    let ack = execution::enqueue_job(db, req, kind, data.clone(), "restart", None)?;
    let owner = field(&ack, "job_id")?;
    let id = field(data, "archive_id")?;
    let artifact = json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,"digest":data["archive_digest"],
        "media_type":"application/zip","byte_length":data["archive_bytes"],"filename":"workspace.zip","status":"ready",
        "content_url":format!("/api/v1/artifacts/{id}/content"),
        "origin":{"kind":if kind=="workspace_import"{"workspace_import_input"}else{"workspace_export_input"},
            "workspace_id":ws,"job_id":owner}});
    db.execute(
        "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?)",
        params![id, artifact.to_string()],
    )?;
    pin(db, id, owner)?;
    let path = field(&ack["links"], "job")?.to_owned();
    Ok(Reply::json(202, ack).location(path))
}

fn pin(db: &Connection, id: &str, owner: &str) -> Result<()> {
    db.execute(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
       VALUES('artifact',?,'job',?,'Frozen workspace package')",
        [id, owner],
    )?;
    Ok(())
}

pub async fn transfer(store: &Store, mut req: Call, key: RequestKey) -> Result<Reply> {
    if req.epoch.is_empty() {
        req.epoch = store.epoch().to_owned()
    }
    if req.epoch != store.epoch() {
        return Err(changed());
    }
    let checked = store
        .read(move |db| {
            if let Some(saved) = key.saved(db)? {
                return Ok(Err(saved));
            }
            let workspace = parameter(&req, "workspace_id")?;
            let mut base = binding(db, workspace)?;
            base["configuration_version"] =
                current(db, "workspace", workspace)?["configuration_version"].clone();
            Ok(Ok((req, key, base)))
        })
        .await?;
    let (req, key, mut base) = match checked {
        Ok(value) => value,
        Err(response) => return Ok(response),
    };
    #[cfg(windows)]
    if req.operation == "createGitOperation" {
        return super::git_jobs::accept(store, req, key, base).await;
    }
    if ["configuration", "agents", "skills"]
        .iter()
        .any(|name| selected(&req.body, name))
    {
        let ws = parameter(&req, "workspace_id")?.to_owned();
        configuration::refresh_resources(store, Some(&ws), None).await?;
        base = store
            .read(move |db| {
                bound(db, &base)?;
                base["configuration_version"] =
                    current(db, "workspace", &ws)?["configuration_version"].clone();
                Ok(base)
            })
            .await?;
    }
    let origin = store.directory().to_owned();
    let (work, req) = match req.operation.as_str() {
        "exportWorkspace" => {
            configuration::validate_api("WorkspaceExport", &req.body)?;
            store
                .read(move |db| Ok((capture::export(db, &origin, &req, base)?, req)))
                .await?
        }
        "importWorkspace" => {
            configuration::validate_api("WorkspaceImport", &req.body)?;
            let (files, executable, _) =
                configuration::capture_package(store, &req.body["source_ref"]).await?;
            store
                .read(move |db| Ok((capture::import(db, &req, base, files, executable)?, req)))
                .await?
        }
        _ => return Err(invalid()),
    };
    let directory = store.directory().to_owned();
    let prepared = tokio::task::spawn_blocking(move || work.freeze(&directory))
        .await
        .map_err(|_| Error::unavailable())??;
    store
        .write(move |db| {
            if let Some(saved) = key.saved(db)? {
                return Ok(saved);
            }
            let ack = accept(db, &req, &prepared)?;
            key.save(db, &ack)?;
            Ok(ack)
        })
        .await
}

pub(crate) fn verify(db: &Connection, req: &Call, lease: &JobLease) -> Result<()> {
    execution::validate_job_lease(db, req, lease)?;
    bound(db, &lease.payload)?;
    if lease.kind == "workspace_import"
        && !db
            .prepare_cached(
                "SELECT 1 FROM zeek_workspace_job_owners WHERE workspace_id=? AND job_id=?",
            )?
            .exists(params![lease.workspace_id, lease.job_id])?
    {
        return Err(changed());
    }
    let data = &lease.payload;
    let archive = artifacts::get(db, field(data, "archive_id")?)?;
    let max = max_size(db)?;
    if archive["origin"]["job_id"] != lease.job_id
        || archive["origin"]["workspace_id"] != data["workspace_id"]
        || archive["digest"] != data["archive_digest"]
        || archive["byte_length"] != data["archive_bytes"]
        || archive["origin"]["kind"] != format!("{}_input", lease.kind)
        || archive["byte_length"]
            .as_u64()
            .is_none_or(|n| n == 0 || n > max)
    {
        return Err(changed());
    }
    Ok(())
}

fn publish(db: &Connection, req: &Call, lease: &JobLease) -> Result<Value> {
    let id = field(&lease.payload, "archive_id")?;
    let mut output = artifacts::get(db, id)?;
    output["origin"]["kind"] = json!("workspace_export");
    db.execute(
        "UPDATE zeek_artifacts SET snapshot_json=? WHERE id=?",
        params![output.to_string(), id],
    )?;
    emit(
        db,
        req,
        "artifact.created",
        json!({"artifact_id":id,"digest":output["digest"],"media_type":"application/zip",
        "byte_length":output["byte_length"]}),
        json!({"job_id":lease.job_id}),
    )?;
    Ok(json!({"kind":"workspace_export","artifact_id":id}))
}

fn receipt(lease: &JobLease) -> Call {
    let mut worker = Call::new("workspaceTransfer");
    worker.epoch = lease.epoch.clone();
    worker
}

pub(super) async fn execute(store: &Store, lease: &JobLease, stop: &Cancellation) -> Result<()> {
    if stop.cancelled() {
        return Err(changed());
    }
    let work = lease.clone();
    let root = store.directory().to_owned();
    let prepared = store
        .read(move |db| {
            verify(db, &receipt(&work), &work)?;
            let data = &work.payload;
            let archive = artifacts::load_blob(
                &root,
                field(data, "archive_digest")?,
                data["archive_bytes"].as_u64().ok_or_else(invalid)?,
                max_size(db)?,
            )?;
            let (files, modes) = configuration::decode_package(db, &archive)?;
            let bundle = manifest::decode(&files, &modes)?;
            if work.kind == "workspace_export" {
                return Ok(None);
            }
            capture::check_selection(data, &bundle)?;
            Ok(Some((bundle, files)))
        })
        .await?;
    if stop.cancelled() {
        return Err(changed());
    }
    let actions = if let Some((bundle, files)) = prepared {
        Some(install::prepare(store, lease, bundle, files, stop).await?)
    } else {
        None
    };
    if stop.cancelled() {
        return Err(changed());
    }
    let worker = lease.clone();
    store.write(move|db|{
        let req=receipt(&worker);
        verify(db,&req,&worker)?;
        let result=match actions{
            None=>publish(db,&req,&worker)?,
            Some(plan)=>plan.publish(db,&req,&worker)?,
        };
        db.execute("INSERT INTO zeek_transfer_receipts(job_id,workspace_id,digest,receipt_json) VALUES(?,?,?,?)",
            params![worker.job_id,worker.workspace_id,worker.payload["archive_digest"].as_str(),result.to_string()])?;
        execution::complete_job(db,&req,&worker,"succeeded",result,vec![])?;
        Ok(())
    }).await
}
