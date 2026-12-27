//! Project authenticated historical rows without importing an execution grant.
use super::*;
use crate::history::retained;
use std::collections::{BTreeMap, BTreeSet};
#[cfg(test)]
mod tests;

fn payload(row: &Value, key: &str) -> Result<Value> {
    zeekagent_domain::strict_json(field(row, key)?).map_err(|_| conflict())
}
fn sequence(row: &Value, key: &str) -> Result<u64> {
    row[key]
        .as_u64()
        .filter(|&n| n > 0 && n <= i64::MAX as u64)
        .ok_or_else(conflict)
}

fn scope_owner(db: &Connection, scope: &str, session: &str) -> Result<bool> {
    if let Some(turn) = scope.strip_prefix("turn:") {
        Ok(db
            .prepare_cached("SELECT 1 FROM zeek_turns WHERE id=? AND session_id=?")?
            .exists([turn, session])?)
    } else {
        Ok(db
            .prepare_cached("SELECT 1 FROM zeek_developments WHERE id=? AND session_id=?")?
            .exists([scope, session])?)
    }
}

/// Some old verifiers listed the project's private metadata among frozen
/// inputs. Keep the original record for display only, and only for a
/// settled verification. No caller receives a usable read scope here.
fn archival_verifier(db: &Connection, item: &Value, contract: &TaskContract) -> Result<bool> {
    if contract.purpose != core_task::Purpose::Verification
        || !contract.writable_paths.is_empty()
        || !matches!(
            item["status"].as_str(),
            Some("succeeded" | "failed" | "blocked" | "cancelled" | "accepted")
        )
    {
        return Ok(false);
    }
    let mut shape = contract.clone();
    let Some(paths) = shape.read_paths.as_mut() else {
        return Ok(false);
    };
    let count = paths.len();
    if count > 256 || paths.iter().collect::<BTreeSet<_>>().len() != count {
        return Ok(false);
    }
    paths.retain(|p| {
        !(p.kind == core_task::TargetKind::File
            && p.path
                .strip_prefix(".zeek/")
                .is_some_and(|name| !name.contains('/') && core_task::leaf(name).is_ok()))
    });
    if paths.len() == count || shape.validate().is_err() {
        return Ok(false);
    }
    let run = field(item, "run_id")?;
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_runs r JOIN zeek_developments d ON d.session_id=r.session_id
          AND d.id=json_extract(r.snapshot_json,'$.development_id') AND d.status IN ('completed','cancelled')
         JOIN zeek_invocations i ON i.run_id=r.id AND i.parent_id IS NOT NULL
          AND i.generation<=r.generation AND json_extract(i.snapshot_json,'$.kind')='subagent'
          AND json_extract(i.snapshot_json,'$.task_id')=?1 AND json_extract(i.snapshot_json,'$.id')=i.id
          AND json_extract(i.snapshot_json,'$.run_id')=r.id AND json_extract(i.snapshot_json,'$.status')=i.status
          AND (i.status=?2 OR (?2='blocked' AND i.status='waiting_input') OR (?2='accepted' AND i.status='succeeded'))
         WHERE d.id=?3 AND r.id=?4 AND i.id=?5 AND i.generation=?6 AND r.worker_owner IS NULL
          AND r.status IN ('succeeded','failed','cancelled')
          AND NOT EXISTS(SELECT 1 FROM zeek_approvals a WHERE a.run_id=r.id AND a.status='pending')
          AND NOT EXISTS(SELECT 1 FROM zeek_run_questions q WHERE q.run_id=r.id AND q.status='pending')"
    )?.exists(params![field(item,"id")?,field(item,"status")?,field(item,"development_id")?,run,
        item["invocation_id"].as_str(),item["generation"].as_i64()])?{return Ok(false)}
    match crate::effects::ensure_settled(db, Some(run), None) {
        Ok(()) => Ok(true),
        Err(e) if e.status == 409 => Ok(false),
        Err(e) => Err(e),
    }
}

pub(super) fn historical_view(
    db: &Connection,
    item: &Value,
    contract: &TaskContract,
) -> Result<bool> {
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_delegations WHERE id=? AND admitted_digest=? AND mandate_json IS NULL
         AND parent_id IS NULL AND lease_token IS NULL AND context_json IS NULL"
    )?.exists(params![field(item,"id")?,digest(item)])?{return Ok(false)}
    archival_verifier(db, item, contract)
}

pub(crate) fn import_history(db: &Connection) -> Result<Vec<String>> {
    if db.is_autocommit() {
        return Err(conflict());
    }
    let mut blockers = BTreeSet::new();
    retained(db, "zeek_task_constraints", |row| {
        let session = field(&row, "session_id")?;
        let key = field(&row, "scope_id")?;
        let payload = payload(&row, "snapshot_json")?;
        let state: core_task::Constraints =
            serde_json::from_value(payload.clone()).map_err(|_| conflict())?;
        if state.scope_id != key
            || state.sequence != state.inputs.len() as u64
            || !scope_owner(db, key, session)?
        {
            return Err(conflict());
        }
        // Archived allowlists contain concrete paths only. A previously
        // invalid path must not acquire meaning as a new task directive.
        if state.validate().is_err()
            || state.restrictions.iter().any(|item| {
                item.write_scope
                    .restrict(zeekagent_security::FileScope::default())
                    .is_err()
            })
        {
            blockers.insert("task_scope_requires_review".to_owned());
        }
        for source in &state.inputs {
            if !db
                .prepare_cached("SELECT 1 FROM zeek_runs WHERE id=? AND session_id=?")?
                .exists([&source.run_id, session])?
            {
                return Err(conflict());
            }
        }
        db.execute(
            "INSERT INTO zeek_task_constraints(scope_id,session_id,snapshot_json) VALUES(?,?,?)",
            params![key, session, payload.to_string()],
        )?;
        Ok(())
    })?;
    retained(db, "zeek_agent_tasks", |row| {
        let item = payload(&row, "snapshot_json")?;
        let id = field(&row, "id")?;
        let original = field(&row, "run_id")?;
        let run = field(&item, "run_id")?;
        let dev = field(&row, "development_id")?;
        let key = field(&row, "logical_key")?;
        let revision = sequence(&row, "revision")?;
        let generation = sequence(&item, "generation")?;
        if item["id"] != id
            || item["logical_key"] != key
            || item["revision"] != revision
            || item["development_id"] != dev
        {
            return Err(conflict());
        }
        let status: Status =
            serde_json::from_value(item["status"].clone()).map_err(|_| conflict())?;
        let contract: TaskContract =
            serde_json::from_value(item["contract"].clone()).map_err(|_| conflict())?;
        if status.active()
            || status == Status::Queued
            || (contract.validate().is_err() && !archival_verifier(db, &item, &contract)?)
        {
            blockers.insert("delegated_task_requires_review".to_owned());
        }
        if let Some(actor) = item["invocation_id"].as_str()
            && !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_invocations WHERE id=? AND run_id=? AND generation<=?",
                )?
                .exists(params![actor, run, generation])?
        {
            return Err(conflict());
        }
        // The old admission digest stays visible but is not a new native permit.
        // No token, live owner, replayable model state or template is restored.
        if db.execute(
            "INSERT INTO zeek_delegations(id,development_id,original_run_id,logical_key,run_id,generation,
             session_id,workspace_id,working_copy_id,revision,status,permission_revision,admitted_digest,
             invocation_id,lease_epoch,snapshot_json)
             SELECT ?1,d.id,o.id,?2,r.id,?3,s.id,s.workspace_id,s.working_copy_id,?4,?5,
               s.permission_revision,?6,?7,?8,?9 FROM zeek_runs r
             JOIN zeek_runs o ON o.session_id=r.session_id JOIN zeek_sessions s ON s.id=r.session_id
             JOIN zeek_developments d ON d.session_id=s.id
             WHERE d.id=?10 AND o.id=?11 AND r.id=?12 AND r.generation>=?3",
            params![id,key,generation,revision,field(&item,"status")?,digest(&item),
                item["invocation_id"].as_str(),item["execution_epoch"].as_u64().unwrap_or(0),item.to_string(),
                dev,original,run]
        )?!=1{return Err(conflict())}
        Ok(())
    })?;
    retained(db, "zeek_agent_task_events", |row| {
        let data = payload(&row, "payload_json")?;
        let task = field(&row, "task_id")?;
        let dev = field(&row, "development_id")?;
        if data["task_id"] != task
            || !db
                .prepare_cached("SELECT 1 FROM zeek_delegations WHERE id=? AND development_id=?")?
                .exists([task, dev])?
        {
            return Err(conflict());
        }
        db.execute(
            "INSERT INTO zeek_delegation_events(sequence,task_id,development_id,payload_json) VALUES(?,?,?,?)",
            params![sequence(&row,"sequence")?,task,dev,data.to_string()])?;
        Ok(())
    })?;
    retained(db, "zeek_agent_task_messages", |row| {
        let data = payload(&row, "payload_json")?;
        let task = field(&row, "task_id")?;
        if data["task_id"] != task
            || data["id"] != row["id"]
            || !matches!(field(&data, "sender")?, "user" | "coordinator")
        {
            return Err(conflict());
        }
        db.execute(
            "INSERT INTO zeek_delegation_messages(sequence,id,task_id,logical_key,payload_json) VALUES(?,?,?,?,?)",
            params![sequence(&row,"sequence")?,field(&row,"id")?,task,field(&row,"logical_key")?,data.to_string()])?;
        Ok(())
    })?;
    retained(db, "zeek_agent_task_message_receipts", |row| {
        let task = field(&row, "task_id")?;
        let cursor = row["cursor"].as_u64().ok_or_else(conflict)?;
        if cursor != 0
            && !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_delegation_messages WHERE task_id=? AND sequence=?",
                )?
                .exists(params![task, cursor])?
        {
            return Err(conflict());
        }
        db.execute(
            "INSERT INTO zeek_delegation_receipts(task_id,cursor)VALUES(?,?)",
            params![task, cursor],
        )?;
        Ok(())
    })?;
    retained(db, "zeek_agent_task_leases", |row| {
        if !row["owner"].is_null() {
            blockers.insert("active_task_lease_requires_review".into());
        }
        Ok(())
    })?;
    retained(db, "zeek_development_file_ownership", |row| {
        let task = field(&row, "task_id")?;
        let path = field(&row, "path")?;
        if row["active"]==1||row["active"]==true||!db.prepare_cached(
            "SELECT 1 FROM zeek_delegations d,json_each(d.snapshot_json,'$.contract.writable_paths') j
             WHERE d.id=? AND d.development_id=? AND j.value=?"
        )?.exists([task,field(&row,"development_id")?,path])?{
            blockers.insert("task_file_owner_requires_review".into());
        }
        Ok(())
    })?;
    if !restore_reservations(db, None)? {
        blockers.insert("pending_write_reservation_requires_review".into());
    }
    Ok(blockers.into_iter().collect())
}

struct PreparedWrites<'a> {
    run: &'a str,
    completed: &'a BTreeSet<String>,
}

/// The original development remains active while its main agent waits.
/// Only a verified, dormant handoff can account for that agent's receipts.
pub(crate) fn restore_prepared_reservations(
    db: &Connection,
    run: &str,
    completed: &BTreeSet<String>,
) -> Result<bool> {
    if db.is_autocommit() {
        return Err(conflict());
    }
    restore_reservations(db, Some(&PreparedWrites { run, completed }))
}

fn restore_reservations(db: &Connection, prepared: Option<&PreparedWrites<'_>>) -> Result<bool> {
    let mut complete = true;
    let mut writes = BTreeMap::new();
    retained(db, "zeek_development_file_reservations", |row| {
        let dev = field(&row, "development_id")?;
        if !writes.contains_key(dev) {
            writes.insert(
                dev.to_owned(),
                Reservations::from_development(db, dev, prepared)?,
            );
        }
        complete &= match &writes[dev] {
            Some(files) => files.restore(db, &row, prepared.is_some())?,
            None => false,
        };
        Ok(())
    })?;
    Ok(complete)
}

/// A reservation blocks other developments; it does not grant write access.
/// A case-folded key is only an index. The actual spelling, owner, immutable
/// bytes and execution identity must all agree on one recorded file.
struct Reservations {
    workspace: String,
    root_key: String,
    paths: BTreeMap<String, Reservation>,
}
struct Reservation {
    original: String,
    operation: Option<String>,
    prepared_main: bool,
    ambiguous: bool,
}

fn path_key(value: &str) -> String {
    if cfg!(windows) {
        value.to_lowercase()
    } else {
        value.into()
    }
}

impl Reservations {
    fn from_development(
        db: &Connection,
        dev: &str,
        prepared: Option<&PreparedWrites<'_>>,
    ) -> Result<Option<Self>> {
        let binding: Option<(String, String, String, String)> = db
            .prepare_cached(
                "SELECT w.id,w.canonical_root,h.legacy_identity,c.id FROM zeek_workspaces w
             JOIN zeek_history_identities h ON h.workspace_id=w.id AND h.status='available'
                AND h.native_identity=w.root_identity
             JOIN zeek_sessions s ON s.workspace_id=w.id
             JOIN zeek_working_copies c ON c.id=s.working_copy_id AND c.session_id=s.id
               AND c.workspace_id=w.id AND c.status='ready'
             JOIN zeek_developments d ON d.session_id=s.id
             WHERE d.id=? AND d.status NOT IN ('completed','cancelled')
               AND w.deleted_at IS NULL AND s.deleted_at IS NULL",
            )?
            .query_row([dev], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))
            .optional()?;
        let Some((workspace, root, meta, copy)) = binding else {
            return Ok(None);
        };
        let identity: Value = serde_json::from_str(&meta)?;
        let canonical = if cfg!(windows) {
            root.replace('/', "\\").to_lowercase()
        } else {
            root.clone()
        };
        let root_key = format!("{canonical}:{}:{}", identity["device"], identity["inode"]);
        let mut pending = Self {
            workspace,
            root_key,
            paths: BTreeMap::new(),
        };
        let mut select = db.prepare_cached(
            "SELECT o.id,json_extract(o.snapshot_json,'$.target.path'),o.run_id,
             json_extract(o.snapshot_json,'$.target.root_path')=?2
               AND json_extract(o.snapshot_json,'$.execution_context.working_copy_id')=?3
               AND json_extract(o.snapshot_json,'$.id')=o.id
               AND json_extract(o.snapshot_json,'$.run_id')=r.id
               AND json_extract(o.snapshot_json,'$.generation')=o.generation
               AND json_extract(o.snapshot_json,'$.status')=o.status
               AND json_extract(o.snapshot_json,'$.result.operation_id')=o.id
               AND o.status='succeeded' AND o.generation<=r.generation
               AND r.session_id=d.session_id
               AND json_extract(r.snapshot_json,'$.development_id')=x.development_id
               AND (x.status='settled' OR (
                 x.status='active' AND r.id=?5 AND o.generation=r.generation AND r.worker_owner IS NULL
                 AND r.status IN ('paused','waiting_input','waiting_approval') AND d.status='active'
                 AND json_extract(d.snapshot_json,'$.active_run_id')=r.id
                 AND json_extract(d.snapshot_json,'$.execution_epoch')=x.epoch
                 AND json_extract(o.snapshot_json,'$.result.status')='succeeded'
                 AND EXISTS(SELECT 1 FROM zeek_history_handoffs h
                   JOIN zeek_history_runs a ON a.run_id=h.run_id AND a.held=0 AND a.held_reason='transferred'
                   JOIN zeek_invocations i ON i.id=h.invocation_id AND i.run_id=h.run_id
                   WHERE h.run_id=r.id AND a.session_id=r.session_id AND i.parent_id IS NULL
                     AND i.generation=r.generation AND json_extract(i.snapshot_json,'$.kind')='main_agent'
                     AND json_extract(o.snapshot_json,'$.invocation_id')=i.id)
               )), x.status='active'
             FROM zeek_development_executions x
               JOIN zeek_developments d ON x.development_id=d.id
               JOIN zeek_runs r ON r.id=x.run_id
               JOIN zeek_operations o ON o.run_id=x.run_id
             WHERE x.development_id=?1 AND json_extract(o.snapshot_json,'$.target.workspace_id')=?4
               AND json_extract(o.snapshot_json,'$.normalized_action.tool') IN
                 ('write_file','edit_file','delete_file','delete_directory','run_shell')
             ORDER BY x.epoch,o.created_at,o.rowid",
        )?;
        let mut rows = select.query(params![
            dev,
            root,
            copy,
            pending.workspace,
            prepared.map(|v| v.run)
        ])?;
        let mut settled = BTreeSet::new();
        while let Some(row) = rows.next()? {
            let Some(path) = row.get::<_, Option<String>>(1)? else {
                continue;
            };
            let candidate = pending
                .paths
                .entry(path_key(&path))
                .or_insert_with(|| Reservation {
                    original: path.clone(),
                    operation: None,
                    prepared_main: false,
                    ambiguous: false,
                });
            if candidate.original != path {
                candidate.ambiguous = true;
                continue;
            }
            if candidate.operation.is_some() || !row.get::<_, Option<bool>>(3)?.unwrap_or(false) {
                continue;
            }
            let id: String = row.get(0)?;
            let active: bool = row.get(4)?;
            if active && (path == "." || !prepared.is_some_and(|p| p.completed.contains(&id))) {
                continue;
            }
            let run: String = row.get(2)?;
            if settled.insert(run.clone()) {
                match crate::effects::ensure_settled(db, Some(&run), None) {
                    Ok(()) => {}
                    Err(e) if e.status == 409 => return Ok(None),
                    Err(e) => return Err(e),
                }
            }
            if Self::witness(db, &pending.workspace, &id, &path)? {
                candidate.operation = Some(id);
                candidate.prepared_main = active;
            }
        }
        Ok(Some(pending))
    }

    fn witness(db: &Connection, workspace: &str, op: &str, path: &str) -> Result<bool> {
        // Only the exact path from the old operation can select a manifest
        // entry. The authenticated index rejects duplicate Windows aliases.
        if path == "." {
            return Ok(db
                .prepare_cached(
                    "SELECT 1 FROM zeek_operations WHERE id=?
                AND json_extract(snapshot_json,'$.normalized_action.tool')='run_shell'",
                )?
                .exists([op])?);
        }
        if core_task::leaf(path).is_err() {
            return Ok(false);
        }
        Ok(db.prepare_cached(
            "WITH source AS (SELECT json_extract(snapshot_json,'$.normalized_action') AS action,
              json_extract(snapshot_json,'$.result') AS result FROM zeek_operations WHERE id=?1)
             SELECT 1 FROM source a JOIN json_each(a.action,'$.changes') delta
               JOIN zeek_snapshots snap ON snap.id=CASE
                   WHEN json_extract(delta.value,'$.after_hash') IS NULL
                   THEN json_extract(a.action,'$.before_snapshot_id')
                   ELSE json_extract(a.action,'$.after_snapshot_id') END
               JOIN zeek_history_snapshot_files f ON f.manifest_digest=json_extract(snap.snapshot_json,'$.manifest.digest')
                  AND f.path=?2 AND f.hash=coalesce(json_extract(delta.value,'$.after_hash'),
                      json_extract(delta.value,'$.before_hash'))
             WHERE snap.workspace_id=?3 AND json_extract(a.action,'$.arguments.path')=?2
               AND json_extract(a.result,'$.path')=?2 AND json_extract(delta.value,'$.path')=?2
               AND json_extract(a.action,'$.after_snapshot_id')=json_extract(a.result,'$.after_snapshot_id')
               AND ((json_extract(a.action,'$.tool') IN ('write_file','edit_file')
                    AND json_extract(a.result,'$.digest')=json_extract(delta.value,'$.after_hash'))
                 OR (json_extract(a.action,'$.tool')='delete_file'
                    AND json_extract(a.action,'$.before_snapshot_id')=json_extract(a.result,'$.before_snapshot_id')
                    AND json_extract(delta.value,'$.after_hash') IS NULL))"
        )?.exists(params![op,path,workspace])?)
    }

    fn restore(&self, db: &Connection, row: &Value, reviewing: bool) -> Result<bool> {
        let dev = field(row, "development_id")?;
        let path = field(row, "path_key")?;
        if field(row, "root_key")? != self.root_key {
            return Ok(false);
        }
        let Some(file) = self.paths.get(path).filter(|f| !f.ambiguous) else {
            return Ok(false);
        };
        let key = if path == "." { "*" } else { path };
        // The preceding sealed review may already protect this path for a
        // different prepared run. Never replace its original reservation.
        if reviewing && db.prepare_cached(
            "SELECT 1 FROM zeek_write_owners WHERE workspace_id=? AND path_key=? AND development_id=?"
        )?.exists(params![self.workspace, key, dev])? {
            return Ok(true);
        }
        if file.prepared_main && row["executor"] != "main" {
            return Ok(false);
        }
        let Some(op) = file.operation.as_deref() else {
            return Ok(false);
        };
        db.execute(
            "INSERT INTO zeek_write_owners(workspace_id,path_key,development_id,operation_id)
                   VALUES(?,?,?,?)",
            params![self.workspace, key, dev, op],
        )?;
        Ok(true)
    }
}
