//! A changed workspace cannot grant itself a new recovery point. Read the
//! authorized tree outside the writer and compare with immutable service
//! records. Do not publish its new bytes, including when the check fails.
use std::{collections::BTreeSet, path::Path};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_models::client::Cancellation;

use super::{blocked, field};
use crate::{
    Call, Error, Result, Store, artifacts,
    execution::{
        change_record,
        changesets::{baseline, tree},
        copy_review as review,
        runs::Run,
    },
    new_id,
};

fn changed() -> Error {
    blocked(
        "continuation_files_changed",
        "Workspace files differ from the confirmed execution. Review the current files before replaying.",
    )
}

fn missing() -> Error {
    blocked(
        "file_boundary_unavailable",
        "The saved file boundary is incomplete. Review the workspace before replaying.",
    )
}

/// The copy cursor can be invalidated by any new operation, including reads.
/// Reconstruct the same net file state from the verified run baseline and
/// checkpoint-pinned effect ledger. Never adopt an unbound preview snapshot.
pub(super) fn expected(db: &Connection, run: &Run, saved: &Value) -> Result<Value> {
    let (Some(copy), Some(workspace)) = (&run.copy, &run.workspace) else {
        return Ok(Value::Null);
    };
    let cursor = db
        .prepare_cached(
            "SELECT effect_epoch FROM zeek_copy_snapshot_cursors WHERE working_copy_id=?",
        )?
        .query_row([copy], |r| r.get::<_, i64>(0))
        .optional()?;
    let busy=db.prepare_cached(
        "SELECT 1 FROM zeek_working_copies c
         JOIN zeek_operations o ON json_extract(o.snapshot_json,'$.execution_context.working_copy_id')=c.id
         WHERE c.workspace_id=?1 AND o.run_id IS NOT ?2 AND o.status<>'not_started'
            AND (o.status IN ('running','unknown') OR o.created_at>=?3)
         UNION ALL SELECT 1 FROM zeek_working_copies c JOIN zeek_processes p ON p.working_copy_id=c.id
         WHERE c.workspace_id=?1 AND p.status NOT IN ('exited','failed')
         UNION ALL SELECT 1 FROM zeek_workspace_job_owners WHERE workspace_id=?1
         UNION ALL SELECT 1 FROM zeek_sessions WHERE workspace_id=?1 AND active_run_id IS NOT NULL
         LIMIT 1"
    )?.exists(params![workspace,run.id,field(&run.snapshot,"created_at")?])?;
    if busy {
        return Err(blocked(
            "workspace_execution_changed",
            "Another execution has used this workspace. Review its effects before continuing.",
        ));
    }
    let current = change_record::record(db, run)?;
    if current["unknown_operations"] != 0 || current["active_operations"] != 0 {
        return Err(missing());
    }
    let files = if let Some(key) = saved["changes_revision"].as_str() {
        let pinned = change_record::retained(db, run, key)?;
        if current["revision"] != key || current["files"].as_array() != Some(&pinned) {
            return Err(missing());
        }
        pinned
    } else if current["total"] == 0 {
        Vec::new()
    } else {
        return Err(missing());
    };
    // A change-set refresh can move base_snapshot_id after termination.
    // Only the original capture of this physical copy can anchor the ledger.
    let initial:String=db.prepare_cached(
        "SELECT s.id FROM zeek_working_copies c JOIN zeek_snapshots s ON s.workspace_id=c.workspace_id
          AND s.id=json_extract(c.snapshot_json,'$.initial_snapshot_id')
          WHERE c.id=? AND c.workspace_id=? AND c.session_id=? AND c.status='ready'
          AND s.created_at<=? AND c.capture_job_id IS NULL"
    )?.query_row(params![copy,workspace,run.session,field(saved,"created_at")?],|row|row.get(0))
      .optional()?.ok_or_else(missing)?;
    let reference = baseline(db, &initial, workspace).map_err(|_| missing())?;
    Ok(
        json!({"initial":initial,"manifest":reference,"files":files,"effect_epoch":cursor,"copy":copy}),
    )
}

fn compare(root: &Path, expected: &Value, actual: &Value) -> Result<()> {
    let reference = &expected["manifest"];
    let size = reference["byte_length"].as_u64().ok_or_else(missing)?;
    let bytes = artifacts::load_blob(root, field(reference, "digest")?, size, size)
        .map_err(|_| missing())?;
    let mut before = tree::nodes(
        &serde_json::from_slice(&bytes)?,
        reference["frozen_profile_metadata"] == true,
    )?;
    let mut current = tree::nodes(actual, false)?;
    let mut created = BTreeSet::new();
    for record in expected["files"].as_array().ok_or_else(missing)? {
        let path = field(record, "path")?;
        if record["continuous"] != true {
            return Err(missing());
        }
        let old = before.remove(path);
        let new = current.remove(path);
        if old.is_some() != record["before_hash"].is_string()
            || new.is_some() != record["after_hash"].is_string()
            || old.as_ref().is_some_and(|entry| {
                entry["kind"] != "file" || entry["digest"] != record["before_hash"]
            })
            || new.as_ref().is_some_and(|entry| {
                entry["kind"] != "file" || entry["digest"] != record["after_hash"]
            })
        {
            return Err(changed());
        }
        if let Some(after) = new {
            let executable = old
                .as_ref()
                .and_then(|v| v["executable"].as_bool())
                .unwrap_or(false);
            if after["executable"] != executable {
                return Err(changed());
            }
            if old.is_none() {
                for (offset, _) in path.match_indices('/') {
                    let parent = &path[..offset];
                    if !before.contains_key(parent) {
                        created.insert(parent);
                    }
                }
            }
        }
    }
    for path in created {
        if current
            .remove(path)
            .is_none_or(|node| node["kind"] != "directory")
        {
            return Err(changed());
        }
    }
    if before != current {
        return Err(changed());
    }
    Ok(())
}

pub(super) async fn inspect(
    store: &Store,
    req: &Call,
    run: &Run,
    signature: &Value,
) -> Result<Option<review::Inspection>> {
    if run.copy.is_none() {
        return Ok(None);
    }
    let capture = review::Capture {
        id: new_id("snapshot"),
        epoch: req.epoch.clone(),
        source: review::Source::Replay {
            continuation: true,
            run: run.id.clone(),
            version: run.version,
            generation: run.generation,
            session_revision: signature["session_version"].as_i64().ok_or_else(missing)?,
            scope: new_id("continuation_scope"),
        },
    };
    let inspection = review::inspect(store, capture, &Cancellation::new()).await?;
    let root = store.directory().to_owned();
    let expected = signature["files"].clone();
    tokio::task::spawn_blocking(move || {
        compare(&root, &expected, &inspection.manifest)?;
        Ok(Some(inspection))
    })
    .await
    .map_err(|_| Error::unavailable())?
}
