//! Bind exact before/after file manifests to the operation and exclusive
//! owner that produced them. A matching byte digest alone is insufficient.
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{
    CopyTarget, PreparedCopy, capture_settings, complete_copy, copy_target, field, insert_snapshot,
    load_blob, mismatch, path_key,
};
use crate::{
    Call, Result,
    conversations::digest,
    effects::{self, Owner},
    execution::effective_permission,
    new_id, settings,
};

#[derive(Clone, Copy)]
pub enum CaptureStage<'a> {
    Before(&'a str),
    After(&'a str),
    Current,
}

fn key(target: &CopyTarget) -> Result<String> {
    digest(&json!([
        target.epoch,
        target.worker_token,
        target.run_id,
        target.generation,
        target.job_id,
        target.session_id,
        target.workspace_id,
        target.working_copy_id,
        target.root_identity,
        target.permission_revision,
        target.permission,
        target.settings
    ]))
}

fn bind_stage(
    db: &Connection,
    owner: Owner<'_>,
    target: &mut CopyTarget,
    stage: CaptureStage<'_>,
) -> Result<()> {
    let (operation, after) = match stage {
        CaptureStage::Current => return Ok(()),
        CaptureStage::Before(id) => (id, false),
        CaptureStage::After(id) => (id, true),
    };
    let op = effects::get(db, operation)?;
    if op["run_id"] != json!(owner.run())
        || op["job_id"] != json!(owner.job())
        || op["generation"] != json!(owner.generation())
        || op["execution_context"]["working_copy_id"] != target.working_copy_id
        || op["target"]
            .get("workspace_id")
            .is_some_and(|v| *v != target.workspace_id)
        || (op["status"] == "running"
            && !db
                .prepare_cached("SELECT 1 FROM zeek_operations WHERE id=? AND claim_token=?")?
                .exists([operation, owner.token()])?)
    {
        return Err(mismatch());
    }
    target.operation_id = Some(operation.to_owned());
    if after {
        if !matches!(op["status"].as_str(),Some("running"|"succeeded"|"failed")) ||
           db.prepare_cached("SELECT 1 FROM zeek_processes WHERE operation_id=? AND status NOT IN ('exited','failed')")?
             .exists([operation])? {
            return Err(mismatch());
        }
        let prior:Option<(String,String)>=db.query_row(
            "SELECT n.id,n.snapshot_json FROM zeek_capture_links c JOIN zeek_snapshots n ON n.id=c.snapshot_id
             WHERE c.operation_id=? AND c.stage='before' AND c.owner_digest=? AND n.workspace_id=?",
            params![operation,key(target)?,target.workspace_id],|r|Ok((r.get(0)?,r.get(1)?))
        ).optional()?;
        let (id, raw) = prior.ok_or_else(mismatch)?;
        let previous: Value = serde_json::from_str(&raw)?;
        target.previous = Some(json!({"id":id,"manifest":previous["manifest"]}));
        target.stage = "after";
    } else {
        if !matches!(op["status"].as_str(), Some("not_started" | "running"))
            || db
                .prepare_cached("SELECT 1 FROM zeek_processes WHERE operation_id=?")?
                .exists([operation])?
        {
            return Err(mismatch());
        }
        target.stage = "before";
    }
    Ok(())
}

pub(super) fn constrained_settings(db: &Connection, issued: Option<&Value>) -> Result<Value> {
    let mut selected = settings::read(db)?["working_copies"].clone();
    if let Some(issued) = issued {
        for name in [
            "max_file_bytes",
            "max_files",
            "max_total_bytes",
            "prepare_timeout_seconds",
            "capture_attempts",
        ] {
            selected[name] = json!(super::limit(&selected, name)?.min(super::limit(issued, name)?));
        }
        let exclude = selected["exclude"].as_array_mut().ok_or_else(mismatch)?;
        for pattern in issued["exclude"].as_array().ok_or_else(mismatch)? {
            if !exclude.contains(pattern) {
                exclude.push(pattern.clone());
            }
        }
        let include = issued["include"].as_array().ok_or_else(mismatch)?;
        selected["include"]
            .as_array_mut()
            .ok_or_else(mismatch)?
            .retain(|entry| include.contains(entry));
    }
    Ok(selected)
}

pub fn capture_target(
    db: &Connection,
    req: &Call,
    owner: Owner<'_>,
    stage: CaptureStage<'_>,
) -> Result<CopyTarget> {
    let closing = matches!((owner, stage), (Owner::Run(_), CaptureStage::After(_)));
    owner.validate(db, req, closing)?;
    let permission = match owner {
        Owner::Run(lease) if closing => {
            let run = crate::execution::runs::Run::leased(db, req, lease)?;
            run.validate_binding(db)?;
            if run.status == crate::execution::Status::Cancelling {
                let CaptureStage::After(operation) = stage else {
                    return Err(mismatch());
                };
                // Only finish the exact command whose owned process tree
                // has already returned a receipt. No new action is authorized.
                if !db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_processes p
                     JOIN zeek_launches l ON l.process_id=p.id AND l.receipt_json IS NOT NULL
                     JOIN zeek_operations o ON o.id=p.operation_id AND o.run_id=p.run_id
                     WHERE p.run_id=?1 AND o.id=?2 AND o.generation=?3 AND o.claim_token=?4
                       AND o.status='running' AND p.status='exited'
                       AND json_extract(o.snapshot_json,'$.normalized_action.adapter')='run_shell'",
                    )?
                    .exists(params![
                        lease.run_id,
                        operation,
                        lease.generation,
                        lease.token
                    ])?
                {
                    return Err(mismatch());
                }
            }
            Some(run.permission)
        }
        Owner::Run(lease) => Some(effective_permission(db, req, lease)?),
        Owner::Job(job)
            if matches!(job.kind.as_str(), "working_copy" | "fork")
                && matches!(stage, CaptureStage::Current) =>
        {
            return copy_target(db, req, job);
        }
        Owner::Job(job) if matches!(job.kind.as_str(), "changeset" | "git") => None,
        Owner::Job(_) => return Err(mismatch()),
    };
    let mut q=db.prepare_cached(
        "SELECT w.id,s.id,c.id,w.canonical_root,w.root_identity,s.permission_level,s.permission_revision,c.version,w.version,
             s.execution_mode
         FROM zeek_working_copies c JOIN zeek_workspaces w ON w.id=c.workspace_id
         JOIN zeek_sessions s ON s.id=c.session_id AND s.workspace_id=w.id AND s.working_copy_id=c.id
         WHERE s.id=?1 AND w.id=?2 AND c.status='ready' AND w.deleted_at IS NULL AND w.archived_at IS NULL
           AND s.archived_at IS NULL AND s.deleted_at IS NULL
           AND ((?3 IS NOT NULL AND s.active_run_id=?3 AND c.capture_job_id IS NULL)
             OR (?4 IS NOT NULL AND s.active_run_id IS NULL AND c.capture_job_id=?4 AND EXISTS(
                 SELECT 1 FROM zeek_workspace_job_owners x WHERE x.workspace_id=w.id AND x.job_id=?4)))
           AND w.canonical_root=json_extract(c.snapshot_json,'$.root_path')
           AND c.version=json_extract(c.snapshot_json,'$.version')
           AND c.status=json_extract(c.snapshot_json,'$.status')"
    )?;
    let mut rows = q.query(params![
        owner.session(),
        owner.workspace(),
        owner.run(),
        owner.job()
    ])?;
    let row = rows.next()?.ok_or_else(mismatch)?;
    let selected = constrained_settings(
        db,
        match owner {
            Owner::Run(lease) => Some(&lease.configuration["working_copies"]),
            _ => None,
        },
    )?;
    let mut target = CopyTarget {
        workspace_id: row.get(0)?,
        session_id: row.get(1)?,
        working_copy_id: row.get(2)?,
        snapshot_id: new_id("snapshot"),
        root_path: row.get::<_, String>(3)?.into(),
        root_identity: serde_json::from_str(&row.get::<_, String>(4)?)?,
        permission: permission.unwrap_or(serde_json::from_value(json!(row.get::<_, String>(5)?))?),
        permission_revision: row.get(6)?,
        copy_version: row.get(7)?,
        workspace_version: row.get(8)?,
        execution_mode: row.get(9)?,
        settings: capture_settings(selected)?,
        epoch: req.epoch.clone(),
        worker_token: owner.token().to_owned(),
        job_id: owner.job().map(str::to_owned),
        run_id: owner.run().map(str::to_owned),
        generation: owner.generation(),
        operation_id: None,
        stage: "current",
        previous: None,
    };
    bind_stage(db, owner, &mut target, stage)?;
    Ok(target)
}

fn indexed(manifest: &Value) -> Result<BTreeMap<&str, &Value>> {
    let mut entries = BTreeMap::new();
    for file in manifest["files"].as_array().ok_or_else(mismatch)? {
        let path = field(file, "path")?;
        path_key(path)?;
        if entries.insert(path, file).is_some() {
            return Err(mismatch());
        }
    }
    Ok(entries)
}

pub(super) fn differences(
    directory: &Path,
    target: &CopyTarget,
    after: &[u8],
) -> Result<Vec<String>> {
    let Some(prior) = &target.previous else {
        return Ok(Vec::new());
    };
    let expected = &prior["manifest"];
    let n = expected["byte_length"].as_u64().ok_or_else(mismatch)?;
    let data = load_blob(directory, field(expected, "digest")?, n, n)?;
    let before: Value = serde_json::from_slice(&data)?;
    let after: Value = serde_json::from_slice(after)?;
    let left = indexed(&before)?;
    let right = indexed(&after)?;
    let mut changes = Vec::new();
    let mut batches = Vec::new();
    for path in left.keys().chain(right.keys()).collect::<BTreeSet<_>>() {
        let old = left.get(path).copied().unwrap_or(&Value::Null);
        let new = right.get(path).copied().unwrap_or(&Value::Null);
        if old == new {
            continue;
        }
        let kind = if old.is_null() {
            "add"
        } else if new.is_null() {
            "delete"
        } else {
            "modify"
        };
        changes.push(json!({
            "path":path,"kind":kind,"before_hash":old["digest"],"after_hash":new["digest"],
            "before_snapshot_id":prior["id"],"after_snapshot_id":target.snapshot_id,
            "before_executable":old["executable"],"after_executable":new["executable"]
        }));
        if changes.len() == 256 {
            batches.push(serde_json::to_string(&changes)?);
            changes.clear();
        }
    }
    if !changes.is_empty() {
        batches.push(serde_json::to_string(&changes)?);
    }
    Ok(batches)
}

pub fn complete_capture(
    db: &Connection,
    req: &Call,
    owner: Owner<'_>,
    prepared: &PreparedCopy,
) -> Result<Value> {
    let target = &prepared.target;
    let stage = match (target.stage, target.operation_id.as_deref()) {
        ("initial", None) => {
            return match owner {
                Owner::Job(lease) => complete_copy(db, req, lease, prepared),
                _ => Err(mismatch()),
            };
        }
        ("current", None) => CaptureStage::Current,
        ("before", Some(id)) => CaptureStage::Before(id),
        ("after", Some(id)) => CaptureStage::After(id),
        _ => return Err(mismatch()),
    };
    let mut live = capture_target(db, req, owner, stage)?;
    live.snapshot_id.clone_from(&target.snapshot_id);
    if live != *target {
        return Err(mismatch());
    }
    let anchor = key(target)?;
    let meta = &prepared.metadata;
    let id = &target.snapshot_id;
    if let Some(op) = &target.operation_id {
        let prior: Option<String> = db
            .query_row(
                "SELECT snapshot_id FROM zeek_capture_links WHERE operation_id=? AND stage=?",
                [op, target.stage],
                |r| r.get(0),
            )
            .optional()?;
        if prior.is_some() && prior.as_ref() != Some(id) {
            return Err(mismatch());
        }
    }
    let prior:Option<(String,String)>=db.query_row(
        "SELECT c.owner_digest,s.snapshot_json FROM zeek_capture_links c JOIN zeek_snapshots s ON s.id=c.snapshot_id
         WHERE c.snapshot_id=?",[id],|r|Ok((r.get(0)?,r.get(1)?))
    ).optional()?;
    if let Some((old, document)) = prior {
        if old != anchor || serde_json::from_str::<Value>(&document)? != *meta {
            return Err(mismatch());
        }
    } else {
        insert_snapshot(db, prepared)?;
        if target.stage != "before" {
            crate::conversations::forks::boundaries::confirm(
                db,
                &target.session_id,
                &target.working_copy_id,
                &target.snapshot_id,
                &req.now,
            )?;
        }
        db.execute(
            "INSERT INTO zeek_capture_links(snapshot_id,working_copy_id,run_id,job_id,generation,operation_id,
                stage,previous_id,owner_digest,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            params![id,target.working_copy_id,target.run_id,target.job_id,target.generation,target.operation_id,
                target.stage,target.previous.as_ref().and_then(|p|p["id"].as_str()),anchor,field(meta,"captured_at")?]
        )?;
        let (kind, record) = if let Some(op) = target.operation_id.as_deref() {
            ("operation", op)
        } else if let Some(run) = target.run_id.as_deref() {
            ("run", run)
        } else {
            ("job", target.job_id.as_deref().ok_or_else(mismatch)?)
        };
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
             VALUES('snapshot',?,?,?,'Captured execution inputs')",
            [id, kind, record],
        )?;
        let mut insert = db.prepare_cached(
            "INSERT INTO zeek_capture_changes(snapshot_id,path,file_json)
             SELECT ?1,json_extract(value,'$.path'),value FROM json_each(?2)",
        )?;
        for batch in &prepared.changes {
            insert.execute([id, batch])?;
        }
    }
    let changed: i64 = db.query_row(
        "SELECT count(*) FROM zeek_capture_changes WHERE snapshot_id=?",
        [id],
        |r| r.get(0),
    )?;
    if changed > 0
        && let Some(id) = target.operation_id.as_deref()
    {
        super::super::notify_changes(db, req, &effects::get(db, id)?)?;
    }
    Ok(
        json!({"snapshot_id":id,"manifest":meta["manifest"],"changed_count":changed,"stage":target.stage}),
    )
}

/// Bind a current-state verification to an immutable capture of the
/// active lease. Verification separately authenticates the manifest bytes.
pub fn verify_current_capture(
    db: &Connection,
    req: &Call,
    owner: Owner<'_>,
    snapshot_id: &str,
) -> Result<()> {
    let Owner::Run(lease) = owner else {
        return Err(mismatch());
    };
    let target = capture_target(db, req, owner, CaptureStage::Current)?;
    let raw:Option<String>=db.prepare_cached(
        "SELECT s.snapshot_json FROM zeek_capture_links c JOIN zeek_snapshots s ON s.id=c.snapshot_id
          JOIN zeek_retention_pins p ON p.target_id=c.snapshot_id AND p.target_kind='snapshot'
            AND p.owner_kind='run' AND p.owner_id=c.run_id
         WHERE c.snapshot_id=?1 AND c.run_id=?2 AND c.generation=?3 AND c.working_copy_id=?4
           AND c.stage='current' AND c.job_id IS NULL AND c.operation_id IS NULL
           AND c.owner_digest=?5 AND s.workspace_id=?6"
    )?.query_row(params![snapshot_id,lease.run_id,lease.generation,target.working_copy_id,
        key(&target)?,target.workspace_id],|r|r.get(0)).optional()?;
    let meta: Value = serde_json::from_str(&raw.ok_or_else(mismatch)?)?;
    if meta["root_identity"] != target.root_identity || !meta["manifest"]["digest"].is_string() {
        return Err(mismatch());
    }
    Ok(())
}
