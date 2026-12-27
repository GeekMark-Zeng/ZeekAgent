//! Descriptive provenance for an authorized review. These facts never
//! become witnesses, model-authored operation counts or new permissions.
use super::{Materialized, conflict, field, resolve};
use crate::{Call, Error, Result, Store, delegations, effects, execution::Lease};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};
use zeekagent_security::{FileScope, PathTarget};
use zeekagent_verification::{Manifest, RunScope};

fn top(path: &str) -> &str {
    path.split('/').next().unwrap_or_default()
}

pub(super) struct OriginRequest {
    call: Call,
    pub(super) lease: Arc<Lease>,
    request: super::ReviewRequest,
    key: String,
    strategy: zeekagent_verification::Strategy,
}

impl OriginRequest {
    pub(super) fn authorize(&self, db: &Connection) -> Result<super::FrozenReview> {
        crate::hyper::validate_mandate(db, &self.lease.run, &self.lease.configuration)?;
        let active = super::prepare(db, &self.call, &self.lease, &self.request)?;
        if active.key != self.key || active.strategy != self.strategy {
            return Err(conflict());
        }
        Ok(active)
    }
}

struct Start {
    id: String,
    snapshot: Value,
    roots: BTreeSet<String>,
    journal: Option<Journal>,
}

#[derive(Default)]
struct Journal {
    edits: usize,
    files: BTreeMap<String, String>,
    validations: usize,
    isolated: usize,
    readings: Option<[usize; 3]>,
    missed_artifacts: usize,
    incomplete_chain: bool,
}

struct Validation {
    process_id: String,
    roots: BTreeSet<String>,
}

impl Start {
    fn select(
        db: &Connection,
        origin: &OriginRequest,
        scope: &RunScope,
        candidates: BTreeSet<String>,
        valid: &BTreeMap<String, Validation>,
    ) -> Result<Option<Self>> {
        let lease = &origin.lease;
        let current = &origin.request.snapshot_id;
        if candidates.is_empty() {
            return Ok(None);
        }
        let policy = delegations::constraints(db, lease)?
            .restrict(FileScope::default())
            .map_err(|_| conflict())?;
        let roots = candidates
            .into_iter()
            .filter(|p| PathTarget::subtree(p).is_ok_and(|t| policy.allows_input(&t)))
            .collect::<BTreeSet<_>>();
        if roots.is_empty() {
            return Ok(None);
        }
        // A session's first copy cannot describe a later turn. A fork,
        // relocation or a differently filtered capture is not equivalent.
        let row=db.prepare_cached(
            "SELECT a.id,a.snapshot_json FROM zeek_working_copies c
             JOIN zeek_turns t ON t.session_id=c.session_id AND t.ordinal=1 AND t.id=?1 AND t.effective_run_id=?2
             JOIN zeek_sessions s ON s.id=c.session_id AND s.working_copy_id=c.id AND s.parent_session_id IS NULL
             JOIN zeek_snapshots a ON a.workspace_id=c.workspace_id AND a.id=json_extract(c.snapshot_json,'$.initial_snapshot_id')
             JOIN zeek_snapshots b ON b.workspace_id=a.workspace_id AND b.id=?3
             JOIN zeek_retention_pins p ON p.target_kind='snapshot' AND p.owner_kind='working_copy'
                  AND p.owner_id=c.id AND p.target_id=a.id
             WHERE c.id=?4 AND c.workspace_id=?5 AND c.session_id=?6 AND c.status='ready'
               AND a.id<>b.id AND a.id=json_extract(c.snapshot_json,'$.base_snapshot_id')
               AND (SELECT count(*)=1 AND sum(
                    json_extract(f.snapshot_json,'$.id')=f.id
                    AND json_extract(f.snapshot_json,'$.origin.kind')='snapshot'
                    AND json_extract(f.snapshot_json,'$.origin.session_id')=c.session_id
                    AND json_extract(f.snapshot_json,'$.origin.job_id')=c.job_id
                    AND json_extract(f.snapshot_json,'$.origin.run_id') IS NULL
                    AND json_extract(f.snapshot_json,'$.status')='ready'
                    AND json_extract(f.snapshot_json,'$.digest')=json_extract(a.snapshot_json,'$.manifest.digest')
                    AND json_extract(f.snapshot_json,'$.byte_length')=json_extract(a.snapshot_json,'$.manifest.byte_length')
                    AND EXISTS(SELECT 1 FROM zeek_retention_pins fp WHERE fp.target_kind='artifact'
                        AND fp.target_id=f.id AND fp.owner_kind='snapshot' AND fp.owner_id=a.id))=1
                    FROM zeek_artifacts f WHERE json_extract(f.snapshot_json,'$.origin.snapshot_id')=a.id
                        AND json_extract(f.snapshot_json,'$.origin.snapshot_role')='manifest')
               AND json_extract(a.snapshot_json,'$.root_identity')=json_extract(b.snapshot_json,'$.root_identity')
               AND json_extract(a.snapshot_json,'$.capture_config_digest')=json_extract(b.snapshot_json,'$.capture_config_digest')")?
            .query_row(params![lease.turn_id,scope.run_id,current,scope.working_copy_id,
                scope.workspace_id,scope.session_id],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?))).optional()?;
        let Some((id, raw)) = row else {
            return Ok(None);
        };
        let snapshot: Value = serde_json::from_str(&raw)?;
        let journal = Journal::collect(db, scope, &roots, valid, None)?;
        Ok(Some(Self {
            id,
            snapshot,
            roots,
            journal,
        }))
    }

    fn describe(self, initial: Manifest, current: &Manifest) -> Option<Value> {
        let occupied = initial
            .files
            .keys()
            .chain(initial.directories.iter().filter(|s| s.contains('/')))
            .map(|p| top(p).to_lowercase())
            .collect::<BTreeSet<_>>();
        let recorded = initial
            .directories
            .iter()
            .map(|p| p.to_lowercase())
            .collect::<BTreeSet<_>>();
        let mut empty = BTreeSet::new();
        let mut absent = BTreeSet::new();
        for root in &self.roots {
            let key = root.to_lowercase();
            if !occupied.contains(&key) {
                if initial.directories.contains(root) {
                    empty.insert(root);
                } else if !recorded.contains(&key) {
                    absent.insert(root);
                }
            }
        }
        if empty.is_empty() && absent.is_empty() {
            return None;
        }
        let mut result = json!({"snapshot":{"snapshot_id":self.id,"digest":self.snapshot["manifest"]["digest"],
                "capture_config_digest":self.snapshot["capture_config_digest"]},
            "scope":concat!("Captured entries in authorized subtrees only. An absent entry does not prove an empty ",
                "directory or physical absence. Counts do not establish authorship or verification.")});
        if !empty.is_empty() {
            result["empty_captured_subtrees"] = json!(empty);
        }
        if !absent.is_empty() {
            result["absent_from_capture"] = json!(absent);
        }
        if empty.len() + absent.len() == self.roots.len()
            && let Some(journal) = self.journal
        {
            result["recorded_operations"] =
                journal.describe(current, &self.roots, absent.is_empty());
        }
        Some(result)
    }
}

// Non-file tools do not all have an effect permit. A failed artifact
// lookup is counted only with its own matching, completed proposal pair.
// Unknown extra attempts invalidate read counts without inventing a write.
fn auxiliary_reads(db: &Connection, scope: &RunScope) -> Result<Option<usize>> {
    let mut stmt=db.prepare_cached(
        "SELECT t.id,t.status,i.generation,m.content_json,
             CASE WHEN json_extract(m.content_json,'$[0].data.tool')='read_artifact'
                  AND t.status='failed' THEN (
                SELECT a.content_json FROM zeek_attempts prev
                JOIN zeek_messages a ON a.attempt_id=prev.id AND a.role='assistant' AND a.status='completed'
                  AND a.invocation_id=prev.invocation_id AND a.owner_session_id=?2 AND a.turn_id=m.turn_id
                WHERE prev.run_id=t.run_id AND prev.invocation_id=i.id AND prev.kind='model'
                  AND prev.status='succeeded' AND prev.ordinal<t.ordinal
                ORDER BY prev.ordinal DESC LIMIT 1) END
         FROM zeek_attempts t
         JOIN zeek_invocations i ON t.invocation_id=i.id AND i.run_id=t.run_id AND i.parent_id IS NULL
         LEFT JOIN zeek_messages m ON m.attempt_id=t.id AND m.role='tool' AND m.status='completed'
             AND m.invocation_id=i.id AND m.owner_session_id=?2
         WHERE t.kind='tool' AND t.run_id=?1
           AND NOT EXISTS(SELECT 1 FROM zeek_effect_permits p WHERE p.attempt_id=t.id)
         LIMIT 4097")?;
    let mut rows = stmt.query(params![scope.run_id, scope.session_id])?;
    let mut seen = BTreeSet::new();
    let mut failed = 0;
    while let Some(row) = rows.next()? {
        let Some(raw) = row.get::<_, Option<String>>(3)? else {
            return Ok(None);
        };
        if !seen.insert(row.get::<_, String>(0)?)
            || seen.len() > 4096
            || row.get::<_, u64>(2)? != scope.generation
        {
            return Ok(None);
        }
        let content = serde_json::from_str::<Value>(&raw)?;
        let result = &content[0];
        let tool = result["data"]["tool"].as_str();
        match (tool, row.get::<_, String>(1)?.as_str()) {
            (
                Some(
                    "search_tools"
                    | "read_artifact"
                    | "report_to_coordinator"
                    | "manage_context"
                    | "submit_verification",
                ),
                "succeeded",
            ) if result["data"]["failed"] == false => continue,
            (Some("read_artifact"), "failed") if result["data"]["failed"] == true => {
                let Some(before) = row.get::<_, Option<String>>(4)? else {
                    return Ok(None);
                };
                let blocks = serde_json::from_str::<Value>(&before)?;
                let calls =
                    crate::inference::context::calls(blocks.as_array().ok_or_else(conflict)?)?;
                let paired = calls
                    .iter()
                    .filter(|c| {
                        result["tool_call_id"] == c.call_id
                            && result["tool_name"] == c.name
                            && matches!(c.name.as_str(), "read" | "read_artifact")
                            && c.arguments.get("artifact_id").is_some_and(Value::is_string)
                    })
                    .count();
                if paired != 1 {
                    return Ok(None);
                }
                failed += 1;
            }
            _ => return Ok(None),
        }
    }
    Ok(Some(failed))
}

pub(super) fn linked_write(db: &Connection, scope: &RunScope, result: &Value) -> Result<bool> {
    for (side, proof, digest) in [
        ("before", "before_artifact_id", "before_digest"),
        ("after", "after_artifact_id", "digest"),
    ] {
        let Some(id) = result[proof].as_str() else {
            if !result[digest].is_null() {
                return Ok(false);
            }
            continue;
        };
        if !db
            .prepare_cached(
                "SELECT 1 FROM zeek_artifacts WHERE id=?1 AND json_extract(snapshot_json,'$.id')=id
              AND json_extract(snapshot_json,'$.status')='ready'
              AND json_extract(snapshot_json,'$.origin.kind')='tool'
              AND json_extract(snapshot_json,'$.origin.session_id')=?2
              AND json_extract(snapshot_json,'$.origin.run_id')=?3
              AND json_extract(snapshot_json,'$.origin.generation')=?4
              AND json_extract(snapshot_json,'$.origin.operation_id')=?5
              AND json_extract(snapshot_json,'$.origin.path')=?6
              AND json_extract(snapshot_json,'$.origin.file_state')=?7
              AND json_extract(snapshot_json,'$.digest')=?8",
            )?
            .exists(params![
                id,
                scope.session_id,
                scope.run_id,
                scope.generation,
                result["operation_id"].as_str(),
                result["path"].as_str(),
                side,
                result[digest].as_str()
            ])?
        {
            return Ok(false);
        }
    }
    Ok(true)
}

impl Journal {
    fn collect(
        db: &Connection,
        scope: &RunScope,
        roots: &BTreeSet<String>,
        valid: &BTreeMap<String, Validation>,
        developer: Option<&str>,
    ) -> Result<Option<Self>> {
        let mut stmt=db.prepare_cached(
            "SELECT o.id,o.generation,o.status,o.snapshot_json,p.native_digest,p.permission_revision,
                t.status,i.generation,i.parent_id,m.id,m.content_json
             FROM zeek_operations o
             LEFT JOIN zeek_effect_permits p ON p.operation_id=o.id AND p.invocation_id=json_extract(o.snapshot_json,'$.invocation_id')
             LEFT JOIN zeek_attempts t ON t.id=p.attempt_id AND t.run_id=o.run_id AND t.invocation_id=p.invocation_id AND t.kind='tool'
             LEFT JOIN zeek_invocations i ON i.id=t.invocation_id AND i.run_id=o.run_id
             LEFT JOIN zeek_messages m ON m.attempt_id=t.id AND m.role='tool' AND m.invocation_id=i.id
               AND m.owner_session_id=?2 AND m.status='completed'
             WHERE o.run_id=?1 AND json_extract(o.snapshot_json,'$.normalized_action.tool') IS NOT 'model_request'
               AND (?3 IS NULL OR json_extract(o.snapshot_json,'$.invocation_id')=?3)
             ORDER BY o.created_at,o.rowid LIMIT 4097")?;
        let mut rows = stmt.query(params![scope.run_id, scope.session_id, developer])?;
        let mut seen = BTreeSet::new();
        let mut counts = Self {
            readings: Some([0; 3]),
            ..Default::default()
        };
        while let Some(row) = rows.next()? {
            let id: String = row.get(0)?;
            let op: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
            let action = &op["normalized_action"];
            let ctx = &op["execution_context"];
            let args = &action["arguments"];
            let target = &op["target"];
            let result = &op["result"];
            if !seen.insert(id.clone())
                || seen.len() > 4096
                || op["id"] != id
                || op["run_id"] != scope.run_id
                || op["generation"] != scope.generation
                || row.get::<_, u64>(1)? != scope.generation
                || row.get::<_, String>(2)? != "succeeded"
                || op["status"] != "succeeded"
                || ctx["mode"] != "trusted_local"
                || ctx["working_copy_id"] != scope.working_copy_id
                || target["workspace_id"] != scope.workspace_id
                || op["permission_epoch"] != scope.permission_revision
                || row.get::<_, Option<u64>>(5)? != Some(scope.permission_revision)
                || row.get::<_, Option<String>>(4)?.as_deref() != action["request_digest"].as_str()
                || row.get::<_, Option<String>>(6)?.as_deref() != Some("succeeded")
                || row.get::<_, Option<u64>>(7)? != Some(scope.generation)
                || row.get::<_, Option<String>>(8)?.is_some()
                || op["action_digest"]
                    != effects::digest(
                        &json!({"action":action,"target":target,"execution_context":ctx}),
                    )?
            {
                return Ok(None);
            }
            let path = target["path"]
                .as_str()
                .filter(|path| roots.contains(top(path)) && args["path"] == *path);
            match field(action, "tool")? {
                "write_file" | "edit_file" => {
                    let Some(path) = path else { return Ok(None) };
                    if result != &effects::file_result(db, &id)?
                        || result["path"] != path
                        || result["operation_id"] != id
                        || args["expected_digest"] != result["before_digest"]
                        || (result["status"] == "created")
                            != (action["tool"] == "write_file" && result["before_digest"].is_null())
                        || counts.files.get(path).map(String::as_str)
                            != result["before_digest"].as_str()
                    {
                        return Ok(None);
                    }
                    counts.edits += 1;
                    counts.incomplete_chain |= !linked_write(db, scope, result)?;
                    counts
                        .files
                        .insert(path.into(), field(result, "digest")?.into());
                }
                "run_command" if action["adapter"] == "run_validation" => {
                    if !valid
                        .get(&id)
                        .is_some_and(|record| record.roots.is_subset(roots))
                    {
                        return Ok(None);
                    }
                    let cwd = args.get("cwd").unwrap_or(&Value::Null);
                    if cwd.is_null() || cwd == "." {
                        counts.isolated += 1;
                    } else if !cwd.as_str().is_some_and(|p| roots.contains(top(p))) {
                        return Ok(None);
                    }
                    counts.validations += 1;
                }
                "read_file" | "list_directory" | "search_content" => {
                    let message: Option<String> = row.get(10)?;
                    let content =
                        message.and_then(|text| serde_json::from_str::<Value>(&text).ok());
                    if path.is_none()
                        || result["path"] != target["path"]
                        || !content.is_some_and(|m| {
                            m[0]["data"]["operation_id"] == id
                                && m[0]["data"]["tool"] == action["tool"]
                                && m[0]["data"]["failed"] == false
                        })
                    {
                        counts.readings = None;
                    }
                    if let Some(values) = &mut counts.readings {
                        let key = match action["tool"].as_str() {
                            Some("read_file") => 0,
                            Some("list_directory") => 1,
                            _ => 2,
                        };
                        values[key] += 1;
                    }
                }
                _ => return Ok(None),
            }
        }
        if counts
            .readings
            .is_some_and(|values| values.iter().any(|v| *v > 0))
        {
            if let Some(n) = auxiliary_reads(db, scope)? {
                counts.missed_artifacts = n;
            } else {
                counts.readings = None;
            }
        }
        Ok((counts.edits > 0).then_some(counts))
    }

    fn describe(self, current: &Manifest, roots: &BTreeSet<String>, empty: bool) -> Value {
        let mut result = json!({"file_edits":self.edits,"snapshot_validations":self.validations,
            "scope":"Counts directly recorded workspace operations only, not all reads made inside processes."});
        if self.isolated > 0 {
            result["isolated_root_validations"] = json!(self.isolated);
        }
        if let Some([reads, lists, searches]) = self.readings
            && reads + lists + searches > 0
        {
            result["file_reads"] = json!(reads);
            result["directory_listings"] = json!(lists);
            result["content_searches"] = json!(searches);
            if self.missed_artifacts > 0 {
                result["failed_artifact_reads"] = json!(self.missed_artifacts);
            }
        }
        let mut files = current
            .files
            .iter()
            .filter(|(path, _)| roots.contains(top(path)));
        if empty
            && !self.incomplete_chain
            && !self.files.is_empty()
            && files.clone().count() == self.files.len()
            && files.all(|(path, file)| self.files.get(path) == Some(&file.digest))
        {
            result["created_and_traced_files"] = json!(self.files.len());
        }
        result
    }
}

impl Materialized {
    pub(super) fn origin(&self, call: Call, lease: Arc<Lease>) -> OriginRequest {
        OriginRequest {
            call,
            lease,
            request: self.request.clone(),
            key: self.key.clone(),
            strategy: self.plan().strategy,
        }
    }

    /// Reconstruct from committed receipts. Read the initial manifest on a
    /// blocking worker, never inside the queue that commits review decisions.
    pub async fn task_start(
        &self,
        store: &Store,
        req: Call,
        lease: Arc<Lease>,
    ) -> Result<Option<Value>> {
        let plan = self.plan();
        if !lease.configuration["historical_boundary"].is_null()
            || !lease.configuration["replay_preview_id"].is_null()
        {
            return Ok(None);
        }
        let managed = lease.configuration["mandate"].is_object();
        let mut roots = plan
            .changed_paths
            .iter()
            .filter(|path| managed || path.contains('/'))
            .map(|path| top(path).to_owned())
            .collect::<BTreeSet<_>>();
        for path in plan
            .changed_paths
            .iter()
            .chain(plan.snapshot.manifest.files.keys())
        {
            if !plan.readable.contains(path) {
                roots.remove(top(path));
            }
        }
        if roots.is_empty() && !managed {
            return Ok(None);
        }
        let directories = plan
            .changed_paths
            .iter()
            .filter_map(|path| path.split_once('/').map(|v| v.0))
            .filter(|dir| roots.contains(*dir))
            .map(str::to_owned)
            .collect();
        let developer = plan.developer.invocation_id.clone();
        let scope = plan.scope.clone();
        let origin = self.origin(req, lease);
        let valid = self
            .facts
            .processes
            .iter()
            .filter(|record| {
                let id = &record.operation_id;
                record.scope == scope
                    && record.actor == plan.developer
                    && !record.reconciled
                    && record.successful()
                    && self.facts.authorized.contains(id)
                    && record.environment_digest == plan.snapshot.environment_digest
                    && record.policy_digest == plan.snapshot.policy_digest
                    && record.before_snapshot_id == record.after_snapshot_id
                    && self.facts.current_views.get(id) == Some(&record.capture_digest)
                    && self.facts.action_digests.get(id) == Some(&record.action_digest())
                    && !record.input_paths.is_empty()
                    && record.input_paths.iter().all(|p| roots.contains(top(p)))
                    && plan
                        .snapshot
                        .manifest
                        .project(&record.input_paths)
                        .is_some_and(|inputs| {
                            inputs
                                .files
                                .keys()
                                .all(|p| plan.readable.contains(p) && roots.contains(top(p)))
                                && inputs.digest() == record.input_digest
                        })
            })
            .map(|r| {
                (
                    r.operation_id.clone(),
                    Validation {
                        process_id: r.process_id.clone(),
                        roots: r.input_paths.iter().map(|p| top(p).to_owned()).collect(),
                    },
                )
            })
            .collect::<BTreeMap<_, _>>();
        let (origin, start, link, journal, valid) = store
            .read(move |db| {
                let scope = origin.authorize(db)?.scope;
                let start = Start::select(db, &origin, &scope, directories, &valid)?;
                let link = if managed {
                    crate::hyper::dispatch_receipt(db, &origin.lease, &developer)?
                } else {
                    None
                };
                let journal = if link.is_some() && !roots.is_empty() {
                    Journal::collect(db, &scope, &roots, &valid, Some(&developer))?
                } else {
                    None
                };
                Ok((origin, start, link, journal, valid))
            })
            .await?;
        let mut result = if let Some(start) = start {
            let dir = store.directory().to_owned();
            let meta = start.snapshot["manifest"].clone();
            let initial = tokio::task::spawn_blocking(move || resolve::manifest(&dir, &meta))
                .await
                .map_err(|_| Error::unavailable())??;
            let observed = start.describe(initial, &plan.snapshot.manifest);
            if observed.is_some() || link.is_some() {
                // Loading a manifest can outlive the invocation or its permission.
                store
                    .read(move |db| origin.authorize(db).map(|_| ()))
                    .await?;
            }
            observed
        } else {
            None
        };
        if let Some(mut link) = link {
            // The active work order is independent of any initial subdirectory.
            // A changed top-level file does not imply the workspace was empty.
            if let Some(journal) = journal
                && !journal.incomplete_chain
                && journal.files.iter().all(|(p, hash)| {
                    plan.readable.contains(p)
                        && plan
                            .snapshot
                            .manifest
                            .files
                            .get(p)
                            .is_some_and(|f| &f.digest == hash)
                })
                && journal.validations == valid.len()
            {
                let mut operations = json!({
                    "file_edits":journal.edits,
                    "snapshot_validations":journal.validations,
                    "scope":concat!(
                        "All recorded developer file edits and validations were bound to this registered workspace ",
                        "and its working copy. This excludes other runs and unobserved activity."
                    )
                });
                // Link only already shareable receipts. Independent authorship
                // is checked on the actual assertion, never inferred from a link.
                if valid.len() <= 32
                    && valid
                        .values()
                        .all(|v| self.facts.reusable.contains(&v.process_id))
                {
                    operations["validation_process_ids"] =
                        json!(valid.values().map(|r| &r.process_id).collect::<Vec<_>>());
                }
                link["developer_operations"] = operations;
            }
            result.get_or_insert_with(|| json!({}))["registered_workspace"] = link;
        }
        Ok(result)
    }
}
