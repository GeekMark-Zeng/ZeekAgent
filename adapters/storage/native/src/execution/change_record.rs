//! File history comes exclusively from execution receipts in the session's
//! active working copy. Neither an arbitrary file path nor matching bytes
//! alone confer permission to open another run's artifact.
use std::collections::{BTreeMap, HashSet};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{copies::path_key, field, runs::Run, transaction};
use crate::{Call, Error, Result, conversations::digest, effects, emit};

fn eligible(db: &Connection, op: &Value, copy: &str) -> Result<bool> {
    let action = &op["normalized_action"];
    if let Some(id) = op["invocation_id"].as_str() {
        // A delegated candidate belongs to a private tree. Its publishing
        // operation, if any, is separately recorded under the parent.
        if !db
            .prepare_cached(
                "SELECT 1 FROM zeek_invocations WHERE id=? AND run_id=?
             AND json_extract(snapshot_json,'$.kind')<>'subagent'",
            )?
            .exists([id, field(op, "run_id")?])?
        {
            return Ok(false);
        }
    }
    Ok(op["execution_context"]["working_copy_id"] == copy
        && action["kind"] != "external_file"
        && action["task_candidate"] != true)
}

fn direct(op: &Value) -> bool {
    let action = &op["normalized_action"];
    matches!(
        action["tool"].as_str(),
        Some("write_file" | "edit_file" | "delete_file" | "apply_publication_file")
    ) || action["changes"].as_array().is_some_and(|a| !a.is_empty())
}

fn captured(db: &Connection, operation: &str, settled: bool) -> Result<bool> {
    Ok(if settled {
        db.prepare_cached(
            "SELECT 1 FROM zeek_capture_links c JOIN zeek_capture_changes f ON f.snapshot_id=c.snapshot_id
             WHERE operation_id=? AND stage='after' LIMIT 1")?.exists([operation])?
    } else {
        db.prepare_cached(
            "SELECT 1 FROM zeek_capture_links WHERE operation_id=? AND stage='before'",
        )?
        .exists([operation])?
    })
}

/// A denied file proposal is retained for audit. It has no active write
/// only when this exact tool call has already published an unbound failure
/// and no part of the original effect was admitted or scheduled.
fn declined_before_dispatch(db: &Connection, run: &Run, op: &Value) -> Result<bool> {
    let action = &op["normalized_action"];
    if op["status"] != "not_started"
        || run.snapshot["graph_version"] != "zeek-native-v1"
        || !run.config["historical_boundary"].is_null()
        || action["adapter"] != action["tool"]
        || !matches!(
            action["tool"].as_str(),
            Some("write_file" | "edit_file" | "delete_file")
        )
        || !action["request_digest"].is_string()
        || !action["scope_digest"].is_string()
    {
        return Ok(false);
    }
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_operations o JOIN zeek_attempts t
             ON t.run_id=o.run_id AND t.execution_key=o.logical_key
            AND t.invocation_id=json_extract(o.snapshot_json,'$.invocation_id')
         JOIN zeek_messages m ON m.attempt_id=t.id AND m.invocation_id=t.invocation_id
         WHERE o.id=? AND o.run_id=? AND o.generation=? AND o.status='not_started'
           AND o.claim_token IS NULL AND json_type(o.snapshot_json,'$.result')='null'
           AND t.kind='tool' AND t.status='failed' AND json_extract(t.snapshot_json,'$.error.code')='tool_failed'
           AND json_type(t.snapshot_json,'$.tool_execution.operation_id')='null'
           AND m.role='tool' AND m.status='completed' AND m.owner_session_id=? AND m.turn_id=?
           AND json_array_length(m.content_json)=1 AND json_extract(m.content_json,'$[0].type')='tool_result'
           AND json_extract(m.content_json,'$[0].tool_call_id')=
               json_extract(t.snapshot_json,'$.tool_execution.tool_call_id')
           AND json_extract(m.content_json,'$[0].tool_name')=json_extract(t.snapshot_json,'$.tool_execution.tool_name')
           AND json_type(m.content_json,'$[0].data.failed')='true'
           AND json_extract(m.content_json,'$[0].data.status')='error'
           AND json_extract(m.content_json,'$[0].data.tool')=json_extract(o.snapshot_json,'$.normalized_action.tool')
           AND json_type(m.content_json,'$[0].data.operation_id')='null'
           AND NOT EXISTS(SELECT 1 FROM zeek_history_runs WHERE run_id=o.run_id)
           AND NOT EXISTS(SELECT 1 FROM zeek_effect_permits WHERE operation_id=o.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_approvals WHERE operation_id=o.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_file_intents WHERE operation_id=o.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_capture_links WHERE operation_id=o.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_processes WHERE operation_id=o.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_write_owners WHERE operation_id=o.id)
           AND NOT EXISTS(SELECT 1 FROM zeek_operation_resolutions WHERE operation_id=o.id)"
    )?.exists(params![field(op,"id")?,run.id,run.generation,run.session,run.turn])?)
}

/// Wake the change inspector only for the current session's authoritative
/// workspace. On replay, the transactional notification key suppresses duplicates.
pub fn notify_changes(db: &Connection, req: &Call, operation: &Value) -> Result<()> {
    let Some(run) = operation["run_id"].as_str() else {
        return Ok(());
    };
    let id = field(operation, "id")?;
    let status = field(operation, "status")?;
    if operation["normalized_action"]["kind"] == "container_command" && status != "unknown" {
        return Ok(());
    }
    if !matches!(status, "succeeded" | "failed" | "unknown")
        || (!direct(operation) && !captured(db, id, status != "unknown")?)
    {
        return Ok(());
    }
    transaction(db, req)?;
    let Some(copy) = operation["execution_context"]["working_copy_id"].as_str() else {
        return Ok(());
    };
    if !eligible(db, operation, copy)? {
        return Ok(());
    }
    let Some((session,turn,workspace))=db.prepare_cached(
        "SELECT s.id,r.turn_id,s.workspace_id FROM zeek_runs r JOIN zeek_sessions s ON r.session_id=s.id
         JOIN zeek_working_copies c ON c.id=s.working_copy_id AND c.session_id=s.id AND c.workspace_id=s.workspace_id
         WHERE r.id=? AND c.id=? AND s.deleted_at IS NULL"
    )?.query_row([run,copy],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?)))
        .optional()? else {return Ok(())};
    if operation["target"]
        .get("workspace_id")
        .is_some_and(|v| *v != workspace)
        || effects::get(db, id)? != *operation
    {
        return Err(Error::unavailable());
    }
    if db.prepare_cached(
        "INSERT INTO zeek_file_notifications(operation_id,status) VALUES(?,?) ON CONFLICT DO NOTHING"
    )?.execute([id,status])?==1 {
        emit(db,req,"files.changed",json!({"operation_id":id,"workspace_id":workspace,"status":status}),
            json!({"session_id":session,"turn_id":turn,"run_id":run,"generation":operation["generation"]}))?;
    }
    Ok(())
}

struct Endpoint {
    hash: String,
    artifact: Option<String>,
    executable: Option<bool>,
}

struct File {
    before: Option<Endpoint>,
    after: Option<Endpoint>,
    continuous: bool,
}

fn equal(a: &Option<Endpoint>, b: &Option<Endpoint>) -> bool {
    match (a, b) {
        (None, None) => true,
        (Some(a), Some(b)) => {
            a.hash == b.hash && a.executable.zip(b.executable).is_none_or(|(a, b)| a == b)
        }
        _ => false,
    }
}

#[derive(Default)]
struct Ledger(BTreeMap<String, File>);

impl Ledger {
    fn add(&mut self, path: &str, before: Option<Endpoint>, after: Option<Endpoint>) -> Result<()> {
        path_key(path)?;
        if let Some(previous) = self.0.get_mut(path) {
            previous.continuous &= equal(&previous.after, &before);
            previous.after = after;
        } else {
            self.0.insert(
                path.to_owned(),
                File {
                    before,
                    after,
                    continuous: true,
                },
            );
        }
        Ok(())
    }

    fn finish(self) -> Vec<Value> {
        self.0
            .into_iter()
            .filter_map(|(path, file)| {
                if (file.before.is_none() && file.after.is_none())
                    || (file.continuous && equal(&file.before, &file.after))
                {
                    return None;
                }
                let kind = if file.before.is_none() {
                    "add"
                } else if file.after.is_none() {
                    "delete"
                } else {
                    "modify"
                };
                Some(json!({
                    "path":path,"kind":kind,"continuous":file.continuous,
                    "before_hash":file.before.as_ref().map(|e|&e.hash),
                    "before_artifact_id":file.before.as_ref().and_then(|e|e.artifact.as_ref()),
                    "after_hash":file.after.as_ref().map(|e|&e.hash),
                    "after_artifact_id":file.after.as_ref().and_then(|e|e.artifact.as_ref())
                }))
            })
            .collect()
    }
}

fn hash(value: &str) -> Result<String> {
    if !value.strip_prefix("sha256:").is_some_and(|s| {
        s.len() == 64
            && s.bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
    }) {
        return Err(Error::unavailable());
    }
    Ok(value.into())
}

struct Source<'a> {
    db: &'a Connection,
    run: &'a Run,
    operation: &'a str,
}

impl Source<'_> {
    fn end(
        &self,
        raw: &Value,
        artifact: &Value,
        executable: &Value,
        snapshot: &Value,
    ) -> Result<Option<Endpoint>> {
        if raw.is_null() {
            return Ok(None);
        }
        let hash = hash(raw.as_str().ok_or_else(Error::unavailable)?)?;
        let id = if let Some(snapshot) = snapshot.as_str() {
            self.db.prepare_cached(
                "SELECT id FROM zeek_artifacts WHERE json_extract(snapshot_json,'$.origin.snapshot_id')=?1
                 AND json_extract(snapshot_json,'$.digest')=?2
                 AND json_extract(snapshot_json,'$.origin.snapshot_role')='file'
                 AND json_extract(snapshot_json,'$.origin.session_id')=?3
                 AND json_extract(snapshot_json,'$.origin.operation_id')=?4
                 AND json_extract(snapshot_json,'$.origin.run_id')=?5"
            )?.query_row(params![snapshot,hash,self.run.session,self.operation,self.run.id],|r|r.get(0)).optional()?
        } else if let Some(id) = artifact.as_str() {
            let valid=self.db.prepare_cached(
                "SELECT 1 FROM zeek_artifacts WHERE id=?1 AND json_extract(snapshot_json,'$.digest')=?2
                   AND json_extract(snapshot_json,'$.origin.session_id')=?3
                   AND (json_extract(snapshot_json,'$.origin.run_id') IS NULL
                       OR json_extract(snapshot_json,'$.origin.run_id')=?4)
                   AND (json_extract(snapshot_json,'$.origin.operation_id') IS NULL
                       OR json_extract(snapshot_json,'$.origin.operation_id')=?5)"
            )?.exists(params![id,hash,self.run.session,self.run.id,self.operation])?;
            valid.then(|| id.into())
        } else {
            None
        };
        Ok(Some(Endpoint {
            hash,
            artifact: id,
            executable: executable.as_bool(),
        }))
    }

    fn snapshots(&self, out: &mut Ledger) -> Result<bool> {
        let mut stmt=self.db.prepare_cached(
            "SELECT a.snapshot_id,b.snapshot_id,f.path,f.file_json
             FROM zeek_capture_links a JOIN zeek_capture_links b ON b.snapshot_id=a.previous_id
              AND b.operation_id=a.operation_id AND b.owner_digest=a.owner_digest AND b.stage='before'
              AND b.working_copy_id=a.working_copy_id AND b.run_id=a.run_id AND b.generation=a.generation
             JOIN zeek_capture_changes f ON f.snapshot_id=a.snapshot_id
             WHERE a.operation_id=?1 AND a.stage='after' AND a.run_id=?2 AND a.working_copy_id=?3"
        )?;
        let mut rows = stmt.query(params![self.operation, self.run.id, self.run.copy])?;
        let mut any = false;
        while let Some(row) = rows.next()? {
            let current: String = row.get(0)?;
            let prev: String = row.get(1)?;
            let path: String = row.get(2)?;
            let file: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
            if file["path"] != path
                || file["after_snapshot_id"] != current
                || file["before_snapshot_id"] != prev
            {
                return Err(Error::unavailable());
            }
            let side = |key: &str| {
                self.end(
                    &file[format!("{key}_hash")],
                    &Value::Null,
                    &file[format!("{key}_executable")],
                    &file[format!("{key}_snapshot_id")],
                )
            };
            out.add(&path, side("before")?, side("after")?)?;
            any = true;
        }
        Ok(any)
    }

    fn recorded(&self, op: &Value, out: &mut Ledger) -> Result<()> {
        let action = &op["normalized_action"];
        let receipt = &op["result"];
        if let Some(files) = action["changes"]
            .as_array()
            .filter(|values| !values.is_empty())
        {
            for change in files {
                let path = field(change, "path")?;
                let side = |key: &str| {
                    let state = &change[format!("{key}_state")];
                    if state["kind"] != "file" {
                        return Ok(None);
                    }
                    let id = if op["target"]["path"] == path {
                        &receipt[format!("{key}_file_artifact_id")]
                    } else {
                        &change[format!("{key}_artifact_id")]
                    };
                    self.end(&state["digest"], id, &state["executable"], &Value::Null)
                };
                let before = side("before")?;
                let after = side("after")?;
                if change["kind"] == "rename" {
                    out.add(field(change, "old_path")?, before, None)?;
                    out.add(path, None, after)?;
                } else {
                    out.add(path, before, after)?;
                }
            }
        } else if direct(op) {
            let path = field(&op["target"], "path")?;
            if receipt["path"] != path
                || receipt["operation_id"] != self.operation
                || action["arguments"].get("path").is_some_and(|p| *p != path)
            {
                return Err(Error::unavailable());
            }
            let end = |name: &str, key: &str| {
                self.end(&receipt[name], &receipt[key], &Value::Null, &Value::Null)
            };
            let before = end("before_digest", "before_artifact_id")?;
            let after = end("digest", "after_artifact_id")?;
            if !matches!(
                (
                    receipt["status"].as_str(),
                    before.is_some(),
                    after.is_some()
                ),
                (Some("created"), false, true)
                    | (Some("updated"), true, true)
                    | (Some("deleted"), true, false)
            ) {
                return Err(Error::unavailable());
            }
            out.add(path, before, after)?;
        }
        Ok(())
    }
}

fn revision(run: &str, files: &Value, unknown: &Value, active: &Value) -> Result<String> {
    digest(&json!({"run":run,"files":files,"unknown":unknown,"active":active}))
}

/// Return all confirmed net changes without accessing the live workspace
/// or reading any artifact bytes. Useful inside the verification transaction.
pub fn recorded_changes(db: &Connection, run_id: &str) -> Result<Value> {
    record(db, &Run::load(db, run_id)?)
}

pub(super) fn record(db: &Connection, run: &Run) -> Result<Value> {
    record_for(db, run, None)
}

pub(crate) fn invocation_changes(
    db: &Connection,
    run_id: &str,
    actors: &[String],
) -> Result<Value> {
    record_for(
        db,
        &Run::load(db, run_id)?,
        Some(&serde_json::to_string(actors)?),
    )
}

fn record_for(db: &Connection, run: &Run, actors: Option<&str>) -> Result<Value> {
    let mut ledger = Ledger::default();
    let mut unknown = 0_u64;
    let mut active = 0_u64;
    if let Some(copy) = &run.copy {
        let mut q = db.prepare_cached(
            "SELECT o.id FROM zeek_operations o
             WHERE o.run_id=?1
               AND json_extract(o.snapshot_json,'$.execution_context.working_copy_id')=?2
               AND (?3 IS NULL OR (json_extract(o.snapshot_json,'$.invocation_id')
                    IN (SELECT value FROM json_each(?3)) AND o.generation=?4))
               AND ((o.status<>'failed' AND (json_extract(o.snapshot_json,'$.normalized_action.tool')
                         IN ('write_file','edit_file','delete_file','apply_publication_file')
                   OR json_array_length(o.snapshot_json,'$.normalized_action.changes')>0))
                   OR EXISTS (SELECT 1 FROM zeek_capture_links l WHERE l.operation_id=o.id))
             ORDER BY o.created_at, o.rowid",
        )?;
        let mut effects = Vec::new();
        let mut published = HashSet::new();
        for row in q.query_map(params![run.id, copy, actors, run.generation], |r| {
            r.get::<_, String>(0)
        })? {
            let op = effects::get(db, &row?)?;
            if !eligible(db, &op, copy)?
                || declined_before_dispatch(db, run, &op)?
                || op["target"]
                    .get("workspace_id")
                    .is_some_and(|v| v.as_str() != run.workspace.as_deref())
            {
                continue;
            }
            if op["normalized_action"]["tool"] == "apply_publication_file"
                && op["status"] == "succeeded"
                && let Some(parent) = op["normalized_action"]["publication_operation_id"].as_str()
            {
                published.insert(parent.to_owned());
            }
            effects.push(op);
        }
        for op in effects {
            let id = field(&op, "id")?;
            // Isolated command snapshots record the enclosing project
            // boundary. Only the journaled publications are its edits.
            if op["normalized_action"]["kind"] == "container_command" {
                match field(&op, "status")? {
                    "unknown" => unknown += 1,
                    "not_started" | "running" => active += 1,
                    _ => (),
                }
                continue;
            }
            if published.contains(id) {
                continue;
            }
            let source = Source {
                db,
                run,
                operation: id,
            };
            match field(&op, "status")? {
                // A paired capture proves a change, never completion. In
                // particular, do not project a failed tool's proposed writes.
                "unknown" => {
                    unknown += 1;
                    source.snapshots(&mut ledger)?;
                }
                "failed" => {
                    source.snapshots(&mut ledger)?;
                }
                "not_started" | "running" => active += 1,
                "succeeded" if !source.snapshots(&mut ledger)? => {
                    source.recorded(&op, &mut ledger)?
                }
                _ => (),
            }
        }
    }
    let files = Value::Array(ledger.finish());
    let tag = revision(&run.id, &files, &json!(unknown), &json!(active))?;
    Ok(
        json!({"run_id":run.id,"session_id":run.session,"status":run.status,"revision":tag,
       "total":files.as_array().map(Vec::len).unwrap_or(0),"files":files,"next_offset":null,
       "unknown_operations":unknown,"active_operations":active}),
    )
}

/// A checkpoint stores the content key, so 100 identical tool boundaries
/// only retain one copy of a large file listing.
pub(super) fn pin(db: &Connection, run: &Run) -> Result<Option<String>> {
    let Some(copy) = run.copy.as_ref() else {
        return Ok(None);
    };
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_operations WHERE run_id=? AND json_extract(snapshot_json,'$.execution_context.working_copy_id')=?
         AND (json_extract(snapshot_json,'$.normalized_action.tool')
            IN ('write_file','edit_file','delete_file','apply_publication_file')
            OR json_array_length(snapshot_json,'$.normalized_action.changes')>0
            OR EXISTS(SELECT 1 FROM zeek_capture_links WHERE operation_id=zeek_operations.id)) LIMIT 1"
    )?.exists([&run.id,copy])?{return Ok(None);}
    persist(db, run, record(db, run)?)
}

pub(super) fn pin_legacy(db: &Connection, run: &Run, files: Vec<Value>) -> Result<Option<String>> {
    let files = Value::Array(files);
    let key = revision(&run.id, &files, &json!(0), &json!(0))?;
    let data = json!({"run_id":run.id,"session_id":run.session,"revision":key,
        "total":files.as_array().map(Vec::len).unwrap_or(0),"files":files,
        "next_offset":null,"unknown_operations":0,"active_operations":0});
    persist(db, run, data)
}

fn persist(db: &Connection, run: &Run, mut data: Value) -> Result<Option<String>> {
    if data["total"] == 0 {
        return Ok(None);
    }
    data.as_object_mut()
        .ok_or_else(Error::unavailable)?
        .remove("status");
    let revision = field(&data, "revision")?;
    db.prepare_cached(
        "INSERT INTO zeek_change_revisions(revision,run_id,record_json) VALUES(?,?,?)
         ON CONFLICT(revision) DO NOTHING",
    )?
    .execute(params![revision, run.id, data.to_string()])?;
    Ok(Some(revision.to_owned()))
}

pub(super) fn retained(db: &Connection, run: &Run, key: &str) -> Result<Vec<Value>> {
    let raw: String = db
        .prepare_cached(
            "SELECT record_json FROM zeek_change_revisions WHERE revision=? AND run_id=?",
        )?
        .query_row([key, &run.id], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    let mut frozen: Value = serde_json::from_str(&raw)?;
    if frozen["session_id"] != run.session
        || frozen["run_id"] != run.id
        || frozen["revision"] != key
        || revision(
            &run.id,
            &frozen["files"],
            &frozen["unknown_operations"],
            &frozen["active_operations"],
        )? != key
    {
        return Err(Error::unavailable());
    }
    match frozen["files"].take() {
        Value::Array(files) => Ok(files),
        _ => Err(Error::unavailable()),
    }
}

pub(super) fn delivery(db: &Connection, run: &Run, summary: &mut Value) -> Result<()> {
    if summary["phase"] != "response"
        || summary["status"] != "completed"
        || summary["details"]["delivery"].is_null()
    {
        return Ok(());
    }
    let delivery = &mut summary["details"]["delivery"];
    let id = field(delivery, "final_message_id")?;
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_messages m JOIN zeek_attempts a ON m.attempt_id=a.id AND a.run_id=?2
         JOIN zeek_invocations i ON i.id=m.invocation_id AND i.run_id=a.run_id AND i.parent_id IS NULL
         WHERE m.id=?1 AND m.owner_session_id=?3 AND m.turn_id=?4 AND i.generation=?5 AND a.invocation_id=i.id
           AND m.status='completed' AND m.role='assistant' AND a.kind='model'"
    )?.exists(params![id,run.id,run.session,run.turn,run.generation])? {
        return Err(Error::missing());
    }
    let mut data = record(db, run)?;
    delivery["files"] = data["files"].take();
    Ok(())
}
