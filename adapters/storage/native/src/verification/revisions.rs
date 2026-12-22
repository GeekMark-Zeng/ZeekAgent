//! A reviewer can compare original and current test sources without being
//! granted a general-purpose handle to another invocation's artifacts.
use super::{
    FrozenReview, Materialized, conflict, field,
    provenance::{OriginRequest, linked_write},
};
use crate::{
    Call, Error, Result, Store, artifacts, configuration, delegations, effects, execution::Lease,
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use similar::TextDiff;
use std::{
    collections::BTreeMap,
    path::Path,
    sync::Arc,
    time::{Duration, Instant},
};
use zeekagent_security::PathTarget;
use zeekagent_verification::{FileVersion, Role};

const SOURCE_LIMIT: u64 = 1024 * 1024;
const PATCH_LIMIT: usize = 128_000;

#[derive(Clone, PartialEq)]
struct Change {
    id: String,
    path: String,
    before: String,
    after: Option<FileVersion>,
}

fn before_size(db: &Connection, active: &FrozenReview, file: &Value) -> Result<Option<u64>> {
    let Some(id) = file["before_artifact_id"].as_str() else {
        return Ok(None);
    };
    let meta = artifacts::get(db, id)?;
    let origin = &meta["origin"];
    let scope = &active.scope;
    if meta["id"] != id
        || meta["status"] != "ready"
        || meta["digest"] != file["before_hash"]
        || origin["session_id"] != scope.session_id
        || origin["run_id"] != scope.run_id
        || origin["generation"] != scope.generation
        || !origin["job_id"].is_null()
    {
        return Ok(None);
    }
    let Some(operation) = origin["operation_id"].as_str() else {
        return Ok(None);
    };
    let op = effects::get(db, operation)?;
    if op["id"] != operation
        || op["status"] != "succeeded"
        || op["run_id"] != scope.run_id
        || op["generation"] != scope.generation
        || op["invocation_id"] != active.developer.invocation_id
        || op["permission_epoch"] != scope.permission_revision
        || op["execution_context"]["working_copy_id"] != scope.working_copy_id
        || op["target"]["workspace_id"] != scope.workspace_id
        || op["normalized_action"]["task_candidate"] == true
    {
        return Ok(None);
    }
    let valid = match origin["kind"].as_str() {
        Some("tool")
            if origin["file_state"] == "before"
                && origin["path"] == file["path"]
                && matches!(
                    op["normalized_action"]["tool"].as_str(),
                    Some("edit_file" | "write_file" | "delete_file")
                ) =>
        {
            let result = &op["result"];
            result["before_artifact_id"] == id
                && result["path"] == file["path"]
                && result["before_digest"] == meta["digest"]
                && op["normalized_action"]["arguments"]["expected_digest"] == meta["digest"]
                && *result == effects::file_result(db, operation)?
                && linked_write(db, scope, result)?
        }
        Some("snapshot") if origin["snapshot_role"] == "file" => db
            .prepare_cached(
                "SELECT 1 FROM zeek_capture_links b JOIN zeek_capture_links a
               ON a.operation_id=b.operation_id AND a.owner_digest=b.owner_digest
               AND a.previous_id=b.snapshot_id AND a.stage='after'
             JOIN zeek_capture_changes f ON f.snapshot_id=a.snapshot_id AND f.path=?1
             JOIN zeek_retention_pins p ON p.owner_kind='snapshot' AND p.owner_id=b.snapshot_id
                 AND p.target_kind='artifact' AND p.target_id=?2
             WHERE b.stage='before' AND b.snapshot_id=?3 AND b.operation_id=?4
               AND b.working_copy_id=?5 AND b.run_id=?6 AND b.generation=?7
               AND json_extract(f.file_json,'$.before_hash')=?8",
            )?
            .exists(params![
                file["path"].as_str(),
                id,
                origin["snapshot_id"].as_str(),
                operation,
                scope.working_copy_id,
                scope.run_id,
                scope.generation,
                meta["digest"].as_str()
            ])?,
        _ => false,
    };
    Ok(meta["byte_length"].as_u64().filter(|_| valid))
}

/// Net deletions have no current file that a reviewer could reopen. Resolve
/// the original operation and its artifact while ownership is still frozen.
pub(super) fn removal_sources(
    db: &Connection,
    active: &FrozenReview,
) -> Result<BTreeMap<String, u64>> {
    let mut sizes = BTreeMap::new();
    for file in active.changes["files"].as_array().ok_or_else(conflict)? {
        if file["kind"] != "delete" {
            continue;
        }
        if file["continuous"] != true
            || !file["after_hash"].is_null()
            || !file["after_artifact_id"].is_null()
        {
            return Err(conflict());
        }
        let size = before_size(db, active, file)?.ok_or_else(conflict)?;
        let hash = field(file, "before_hash")?;
        if sizes
            .insert(hash.to_owned(), size)
            .is_some_and(|old| old != size)
        {
            return Err(conflict());
        }
    }
    Ok(sizes)
}

impl OriginRequest {
    fn sources(&self, db: &Connection, candidates: &[Change]) -> Result<BTreeMap<String, u64>> {
        let active = self.authorize(db)?;
        let mut sizes = BTreeMap::new();
        if !active.observer.independent_of(&active.developer)
            || !configuration::allowed_tools(db, &self.lease.configuration)?.contains("read_file")
            || !self.lease.configuration["historical_boundary"].is_null()
            || !self.lease.configuration["replay_preview_id"].is_null()
        {
            return Ok(sizes);
        }
        let grants =
            delegations::guard(db, &self.lease, &active.observer.invocation_id, "read_file")?;
        let files = active.changes["files"]
            .as_array()
            .ok_or_else(conflict)?
            .iter()
            .map(|v| Ok((field(v, "path")?, v)))
            .collect::<Result<BTreeMap<_, _>>>()?;
        for test in candidates {
            let leaf = PathTarget::file(&test.path).map_err(|_| conflict())?;
            if !grants.allows_input(&leaf)
                || test.after.is_some() && !active.request.readable.contains(&test.path)
            {
                continue;
            }
            let file = files.get(test.path.as_str()).ok_or_else(conflict)?;
            if file["before_hash"] != test.before
                || file["after_hash"] != json!(test.after.as_ref().map(|v| &v.digest))
                || file["continuous"] != true
            {
                return Err(conflict());
            }
            if let Some(size) = before_size(db, &active, file)? {
                sizes.insert(test.path.clone(), size);
            }
        }
        Ok(sizes)
    }
}

fn compare(dir: &Path, files: &[Change], sizes: &BTreeMap<String, u64>) -> Result<Value> {
    let mut left = PATCH_LIMIT;
    let mut entries = Vec::new();
    let deadline = Instant::now() + Duration::from_secs(2);
    for test in files {
        let Some(&size) = sizes.get(&test.path) else {
            continue;
        };
        let mut entry = json!({"id":test.id,"path":test.path,"before":test.before,"after":test.after.as_ref().map(|f|&f.digest)});
        let after_size = test.after.as_ref().map_or(0, |f| f.byte_length);
        let reason = if size.max(after_size) > SOURCE_LIMIT {
            "file_byte_limit"
        } else if left == 0 || Instant::now() >= deadline {
            "patch_limit"
        } else {
            let old = artifacts::load_blob(dir, &test.before, size, SOURCE_LIMIT)?;
            let new = match &test.after {
                Some(v) => artifacts::load_blob(dir, &v.digest, after_size, SOURCE_LIMIT)?,
                None => vec![],
            };
            if let (Ok(a), Ok(b)) = (std::str::from_utf8(&old), std::str::from_utf8(&new))
                && !a.contains('\0')
                && !b.contains('\0')
            {
                let patch = TextDiff::configure()
                    .deadline(deadline)
                    .diff_lines(a, b)
                    .unified_diff()
                    .context_radius(4)
                    .header(
                        &format!("before/{}", test.path),
                        &format!("after/{}", test.path),
                    )
                    .to_string();
                let chars = patch.chars().count();
                if chars <= left && Instant::now() < deadline {
                    entry["patch"] = Value::String(patch);
                    entry["trailing_newline"] = json!([a.ends_with('\n'), b.ends_with('\n')]);
                    entry["line_counts"] = json!([a.lines().count(), b.lines().count()]);
                    left -= chars;
                    entries.push(entry);
                    continue;
                }
                "patch_limit"
            } else {
                "binary_or_non_utf8"
            }
        };
        entry["omitted_reason"] = json!(reason);
        entries.push(entry);
    }
    Ok(Value::Array(entries))
}

impl Materialized {
    pub async fn test_changes(
        &self,
        store: &Store,
        call: Call,
        lease: Arc<Lease>,
    ) -> Result<Option<Value>> {
        let plan = self.plan();
        if plan.observer.role == Role::Developer {
            return Ok(None);
        }
        let changes = plan
            .regression_obligations()
            .into_iter()
            .map(|v| Change {
                id: v.id,
                path: v.path.into(),
                before: v.before.into(),
                after: plan.snapshot.manifest.files.get(v.path).cloned(),
            })
            .collect::<Vec<_>>();
        if changes.is_empty() {
            return Ok(None);
        }
        let origin = self.origin(call, lease);
        let (origin, changes, sizes) = store
            .read(move |db| {
                let sizes = origin.sources(db, &changes)?;
                Ok((origin, changes, sizes))
            })
            .await?;
        if sizes.is_empty() {
            return Ok(None);
        }
        let dir = store.directory().to_owned();
        let (changes, sizes, delta) = tokio::task::spawn_blocking(move || {
            let delta = compare(&dir, &changes, &sizes)?;
            Ok::<_, Error>((changes, sizes, delta))
        })
        .await
        .map_err(|_| Error::unavailable())??;
        store
            .read(move |db| {
                if origin.sources(db, &changes)? != sizes {
                    return Err(conflict());
                }
                Ok(Some(delta))
            })
            .await
    }
}
