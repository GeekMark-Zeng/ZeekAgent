//! Verified read-only views over original legacy graph records. These never
//! enter the native runtime's checkpoint walk.
use std::{
    collections::{BTreeSet, HashSet},
    path::Path,
};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::{
    change_record, conflict,
    copies::{manifest_key, path_key},
    field, history,
    runs::Run,
};
use crate::{Error, Result, conversations::digest};

mod authorities;
mod exchange;
mod recovery;
pub(super) use authorities::preview_identity;
pub(crate) use authorities::{original_harness, restrict_replay};
pub use exchange::denied_by_history;
pub(crate) use exchange::restored_calls;
pub(crate) use recovery::prepare;

const FORMAT: &str = "zeekagent.legacy.checkpoint.v1";
fn invalid() -> Error {
    conflict("The imported checkpoint cannot be verified.")
}

/// A queued adoption can predate the first checkpoint. A running
/// adoption with an explicit boundary must still own that exact record.
pub(crate) fn verify_adoption(
    db: &Connection,
    source: &str,
    grant: &Value,
    selected: Option<&Value>,
) -> Result<()> {
    if let Some(requested) = selected {
        let generation: i64 = db
            .prepare_cached(
                "SELECT generation FROM zeek_run_checkpoints WHERE run_id=? AND checkpoint_id=?",
            )?
            .query_row([source, field(requested, "checkpoint_id")?], |row| {
                row.get(0)
            })
            .map_err(|_| invalid())?;
        if generation <= grant["source_generation"].as_i64().ok_or_else(invalid)? {
            return Err(invalid());
        }
    }
    let raw = &grant["source_checkpoint"];
    let checkpoint = match raw.as_str() {
        Some(s) => zeekagent_domain::strict_json(s).map_err(|_| invalid())?,
        None => raw.clone(),
    };
    if checkpoint.is_null() {
        return Ok(());
    }
    let owner = Run::load(db, source)?;
    let saved = retained(db, &owner, field(&checkpoint, "checkpoint_id")?)?;
    if saved["reference"] != checkpoint || saved["generation"] != grant["source_generation"] {
        return Err(invalid());
    }
    Ok(())
}

fn reference(run: &Run, id: &str) -> Value {
    json!({"thread_id":run.thread,"checkpoint_ns":"","checkpoint_id":id,
        "graph_version":run.snapshot["graph_version"],"config_digest":run.snapshot["config_digest"]})
}

pub(super) fn retained(db: &Connection, run: &Run, id: &str) -> Result<Value> {
    let mut q=db.prepare_cached(
        "SELECT c.snapshot_json,c.digest,c.generation,h.source,h.digest
         FROM zeek_run_checkpoints c JOIN zeek_history_graph h
           ON h.kind='checkpoint' AND h.namespace='' AND h.owner=c.thread_id AND h.resource_id=c.checkpoint_id
         WHERE c.run_id=? AND c.checkpoint_id=? AND c.thread_id=? AND c.config_digest=?")?;
    let source_config = run
        .config
        .get("historical_boundary")
        .map_or(&run.snapshot, |h| &h["source"]);
    let mut rows = q.query(params![
        run.id,
        id,
        run.thread,
        field(source_config, "config_digest")?
    ])?;
    let row = rows.next()?.ok_or_else(invalid)?;
    let record: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
    let generation: i64 = row.get(2)?;
    let stored: Vec<u8> = row.get(3)?;
    let source = zeekagent_history::blocks::Cache::default()
        .expand(db, &stored)
        .map_err(|_| invalid())?;
    let hash: String = row.get(4)?;
    if record["format"] != FORMAT
        || record["run_id"] != run.id
        || record["session_id"] != run.session
        || record["turn_id"] != run.turn
        || record["generation"] != generation
        || generation > run.generation
        || record["reference"]
            != json!({"thread_id":run.thread,"checkpoint_ns":"","checkpoint_id":id,
            "graph_version":source_config["graph_version"],"config_digest":source_config["config_digest"]})
        || record["source_digest"] != hash
        || hash != hex::encode(Sha256::digest(source))
        || digest(&record)? != row.get::<_, String>(1)?
        || rows.next()?.is_some()
    {
        return Err(invalid());
    }
    Ok(record)
}

// Index each immutable manifest exactly once. A digest is never a capability:
// file lookup below also requires a visible same-session publication.
pub(crate) fn retain_manifests(db: &Connection, root: &Path) -> Result<()> {
    let mut q = db.prepare(
        "SELECT DISTINCT json_extract(snapshot_json,'$.manifest.digest'),
           json_extract(snapshot_json,'$.manifest.byte_length') FROM zeek_snapshots",
    )?;
    let mut rows = q.query([])?;
    let mut add=db.prepare_cached(
        "INSERT INTO zeek_history_snapshot_files(manifest_digest,path,hash,size,executable) VALUES(?,?,?,?,?)"
    )?;
    let mut belongs =
        db.prepare_cached("SELECT 1 FROM zeek_history_objects WHERE path='blobs/'||? AND size=?")?;
    while let Some(row) = rows.next()? {
        let hash: String = row.get(0)?;
        let size: u64 = row.get(1)?;
        let bytes = crate::artifacts::load_blob(root, &hash, size, 64 * 1024 * 1024)?;
        let data =
            zeekagent_domain::strict_json(std::str::from_utf8(&bytes).map_err(|_| invalid())?)
                .map_err(|_| invalid())?;
        if data["schema_version"] != 1 {
            return Err(invalid());
        }
        let mut keys = HashSet::new();
        for entry in data["files"].as_array().ok_or_else(invalid)? {
            let path = field(entry, "path")?;
            let key = manifest_key(path)?;
            let digest = field(entry, "digest")?;
            let n = entry["byte_length"].as_u64().ok_or_else(invalid)?;
            let exec = entry["executable"].as_bool().ok_or_else(invalid)?;
            if !keys.insert(key)
                || !belongs.exists(params![
                    digest.strip_prefix("sha256:").ok_or_else(invalid)?,
                    n
                ])?
            {
                return Err(invalid());
            }
            add.execute(params![hash, path, digest, n, exec])?;
        }
        let file_keys = keys;
        let mut directories = HashSet::new();
        for dir in data["directories"].as_array().ok_or_else(invalid)? {
            let path = dir.as_str().ok_or_else(invalid)?;
            let key = manifest_key(path)?;
            if file_keys.contains(&key) || !directories.insert(key) {
                return Err(invalid());
            }
            add.execute(params![hash, path, Option::<String>::None, 0, false])?;
        }
        for key in file_keys.iter().chain(directories.iter()) {
            if key
                .match_indices('/')
                .any(|(i, _)| file_keys.contains(&key[..i]))
            {
                return Err(invalid());
            }
        }
    }
    Ok(())
}

struct Manifest<'a> {
    id: &'a str,
    digest: &'a str,
}
struct Entry {
    digest: Option<String>,
    artifact: Option<String>,
}

impl<'a> Manifest<'a> {
    fn owned(db: &Connection, run: &Run, record: &'a Value) -> Result<Option<Self>> {
        let (Some(id), Some(digest)) = (record["snapshot_id"].as_str(), record["digest"].as_str())
        else {
            return Ok(None);
        };
        // Bind both sides to the same text identifier. A join against
        // s.id's TEXT affinity makes SQLite scan every artifact in the
        // session for each checkpoint instead of seeking this snapshot.
        let found=db.prepare_cached(
            "SELECT 1 FROM zeek_snapshots s JOIN zeek_artifacts a INDEXED BY ix_zeek_artifacts_snapshot_id
               ON json_extract(a.snapshot_json,'$.origin.snapshot_id')=?1
             WHERE s.id=?1 AND s.workspace_id=?2 AND json_extract(s.snapshot_json,'$.manifest.digest')=?3
               AND json_extract(a.snapshot_json,'$.digest')=?3 AND json_extract(a.snapshot_json,'$.status')='ready'
               AND json_extract(a.snapshot_json,'$.origin.session_id')=?4
               AND json_extract(a.snapshot_json,'$.origin.snapshot_role')='manifest' LIMIT 1"
        )?.exists(params![id,run.workspace,digest,run.session])?;
        Ok(found.then_some(Self { id, digest }))
    }
    fn entry(&self, db: &Connection, run: &Run, path: &str) -> Result<Option<Entry>> {
        Ok(db
            .prepare_cached(
                "SELECT f.hash,(
                SELECT id FROM zeek_artifacts a INDEXED BY ix_zeek_artifacts_snapshot_id
                 WHERE json_extract(a.snapshot_json,'$.origin.snapshot_id')=?3
                   AND json_extract(a.snapshot_json,'$.origin.session_id')=?4
                   AND json_extract(a.snapshot_json,'$.origin.snapshot_role')='file'
                   AND json_extract(a.snapshot_json,'$.digest')=f.hash
                   AND json_extract(a.snapshot_json,'$.byte_length')=f.size
                   AND json_extract(a.snapshot_json,'$.status')='ready' ORDER BY a.id LIMIT 1
             ) FROM zeek_history_snapshot_files f WHERE f.manifest_digest=?1 AND f.path=?2",
            )?
            .query_row(params![self.digest, path, self.id, run.session], |row| {
                Ok(Entry {
                    digest: row.get(0)?,
                    artifact: row.get(1)?,
                })
            })
            .optional()?)
    }
}

fn changes(db: &Connection, run: &Run, cursor: &Value) -> Result<Option<String>> {
    let Some(paths) = cursor["changed_paths"].as_array() else {
        return Ok(None);
    };
    let before = Manifest::owned(db, run, &cursor["baseline"])?;
    let after = Manifest::owned(db, run, &cursor["snapshot"])?;
    let mut files = vec![];
    let mut dedup = HashSet::new();
    for path in paths.iter().filter_map(Value::as_str) {
        if path_key(path).is_err() || !dedup.insert(path) {
            continue;
        }
        let (Some(old), Some(new)) = (&before, &after) else {
            files.push(json!({"path":path,"omitted_reason":"snapshot_unavailable"}));
            continue;
        };
        let a = old.entry(db, run, path)?;
        let b = new.entry(db, run, path)?;
        let hash_a = a.as_ref().and_then(|e| e.digest.as_ref());
        let hash_b = b.as_ref().and_then(|e| e.digest.as_ref());
        if hash_a.is_none() && hash_b.is_none() {
            let reason = if a.is_some() || b.is_some() {
                "metadata_only"
            } else {
                "snapshot_unavailable"
            };
            files.push(json!({"path":path,"omitted_reason":reason}));
            continue;
        }
        let kind = if hash_a.is_none() {
            "add"
        } else if hash_b.is_none() {
            "delete"
        } else {
            "modify"
        };
        files.push(json!({"path":path,"kind":kind,"continuous":true,"before_hash":hash_a,"after_hash":hash_b,
            "before_artifact_id":a.as_ref().and_then(|v|v.artifact.as_ref()),
            "after_artifact_id":b.as_ref().and_then(|v|v.artifact.as_ref())}));
    }
    change_record::pin_legacy(db, run, files)
}

fn stage(values: &Value, workflow: bool) -> Option<&'static str> {
    if workflow {
        return Some(if values.get("workflow_output").is_some() {
            "complete"
        } else {
            "workflow"
        });
    }
    let saved = match values["zeek_workflow_stage"].as_str() {
        Some("implementation") => Some("implementation"),
        Some("verification") => Some("verify"),
        Some("repair") => Some("repair"),
        Some("delivery") => Some("response"),
        Some("complete") => return Some("complete"),
        _ => None,
    };
    let next: BTreeSet<_> = values
        .as_object()?
        .keys()
        .filter_map(|key| match key.strip_prefix("branch:to:")? {
            "context" => Some("context"),
            "intent" => Some("intent"),
            "prepare" | "agent" => Some("implementation"),
            "requested_task"
            | "specialist_results"
            | "task_boundary"
            | "coordination_guidance"
            | "executed" => Some("coordination"),
            "verify" => Some("verify"),
            "prepare_response" => Some("prepare_response"),
            "response" => Some("response"),
            "release_reply" | "conclude" => Some("conclusion"),
            _ => None,
        })
        .collect();
    if next.len() == 1 {
        next.first().copied()
    } else {
        saved
    }
}

fn nodes(values: &Value) -> Value {
    let names: BTreeSet<_> = values["workflow_records"]
        .as_object()
        .into_iter()
        .flat_map(|v| v.values())
        .filter_map(|v| v["node_id"].as_str())
        .filter(|v| !v.is_empty())
        .collect();
    let preview: Vec<_> = names
        .iter()
        .take(4)
        .map(|name| {
            if name.chars().count() > 160 {
                format!("{}\u{2026}", name.chars().take(159).collect::<String>())
            } else {
                name.to_string()
            }
        })
        .collect();
    json!({"total":names.len(),"preview":preview})
}

fn project_one(db: &Connection, run: &Run, id: &str, source: &Value, hash: &str) -> Result<()> {
    let data = &source["payload"]["value"];
    let values = &data["channel_values"];
    let step = source["metadata"]["step"]
        .as_i64()
        .filter(|n| *n >= 0)
        .ok_or_else(invalid)?;
    let when = field(data, "ts")?;
    let generation = values["generation"]
        .as_i64()
        .filter(|n| *n > 0 && *n <= run.generation)
        .ok_or_else(invalid)?;
    let is_workflow = !run.snapshot["workflow_version_id"].is_null();
    if data["id"] != id
        || values["run_id"] != run.id
        || source["key"]["thread_id"] != run.thread
        || values["config_digest"] != run.snapshot["config_digest"]
    {
        return Err(invalid());
    }
    let mut report = Value::Null;
    let mut revision = None;
    if !is_workflow
        && let cursor = &values["verification_cursor"]
        && cursor.is_object()
    {
        report = json!({"round":cursor["recovery_round"],"reports":cursor["reports"]});
        revision = changes(db, run, cursor)?;
    }
    let predecessor = source["parent_id"].as_str();
    let parent: Option<String> = db
        .prepare_cached(
            "SELECT checkpoint_id FROM zeek_run_checkpoints WHERE run_id=? AND checkpoint_id=?",
        )?
        .query_row(params![run.id, predecessor], |r| r.get(0))
        .optional()?;
    let workflow = is_workflow.then(|| nodes(values));
    let record = json!({
        "format":FORMAT,"reference":reference(run,id),"run_id":run.id,"session_id":run.session,
        "turn_id":run.turn,"source_digest":hash,"generation":generation,"step":step,"created_at":when,
        "state":{"next":stage(values,is_workflow)},"verification":report,"changes_revision":revision,
        "nodes":workflow,"parent":parent
    });
    db.prepare_cached(
        "INSERT INTO zeek_run_checkpoints(checkpoint_id,run_id,generation,thread_id,parent_id,
             config_digest,digest,created_at,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?)",
    )?
    .execute(params![
        id,
        run.id,
        generation,
        run.thread,
        parent,
        field(&run.snapshot, "config_digest")?,
        digest(&record)?,
        when,
        record.to_string()
    ])?;
    history::publish(db, run, &record)
}

pub(crate) fn project(db: &Connection) -> Result<u64> {
    let mut checkpoints = db.prepare(
        "SELECT h.resource_id,h.source,h.digest FROM zeek_history_graph h
            WHERE h.kind='checkpoint' AND h.namespace='' ORDER BY ordinal",
    )?;
    let mut rows = checkpoints.query([])?;
    let mut visible = db.prepare_cached(
        "SELECT 1 FROM zeek_runs r JOIN zeek_sessions s ON s.id=r.session_id
         WHERE r.id=? AND s.deleted_at IS NULL",
    )?;
    let mut count = 0u64;
    let mut cached: Option<Run> = None;
    let mut chunks = zeekagent_history::blocks::Cache::default();
    while let Some(row) = rows.next()? {
        let raw = row.get_ref(1)?.as_blob().map_err(|_| invalid())?;
        let raw = chunks.expand(db, raw).map_err(|_| invalid())?;
        let source: Value = serde_json::from_slice(&raw)?;
        let Some(owner) = source["payload"]["value"]["channel_values"]["run_id"].as_str() else {
            // Input supersteps and independent framework fixtures are preserved
            // as raw records only. They do not confer visibility in a session.
            continue;
        };
        if !visible.exists([owner])? {
            continue;
        }
        if cached.as_ref().is_none_or(|r| r.id != owner) {
            cached = Some(Run::load(db, owner)?);
        }
        project_one(
            db,
            cached.as_ref().ok_or_else(invalid)?,
            &row.get::<_, String>(0)?,
            &source,
            &row.get::<_, String>(2)?,
        )?;
        count += 1;
    }
    if db.prepare_cached(
        "SELECT 1 FROM zeek_runs r JOIN zeek_sessions s ON s.id=r.session_id
         WHERE s.deleted_at IS NULL AND json_extract(r.snapshot_json,'$.checkpoint_sync')='confirmed'
           AND json_extract(r.snapshot_json,'$.checkpoint_ref.checkpoint_id') IS NOT NULL
           AND NOT EXISTS(SELECT 1 FROM zeek_run_checkpoints c WHERE c.run_id=r.id
             AND c.checkpoint_id=json_extract(r.snapshot_json,'$.checkpoint_ref.checkpoint_id')) LIMIT 1"
    )?.exists([])?{return Err(invalid());}
    Ok(count)
}

pub(crate) fn settle_answer(
    db: &Connection,
    req: &crate::Call,
    step: &zeekagent_history::AnswerStep,
) -> Result<()> {
    use super::inputs;
    use zeekagent_kernel::{EffectState, Status, Transition};
    let source = &step.source;
    let mut run = Run::load(db, &source.run_id)?;
    let facts = run.facts(db)?;
    if !run.slot
        || run.worker.is_some()
        || run.session != source.session_id
        || run.status != Status::WaitingInput
        || run.version as u64 != source.version
        || run.generation as u64 != source.generation
        || facts.active_children
        || facts.pending_approval
        || facts.effects != EffectState::Clear
        || run.snapshot["checkpoint_ref"] != reference(&run, &source.checkpoint.checkpoint_id)
        || run.snapshot["graph_version"] != source.graph_version
        || run.snapshot["config_digest"] != source.config_digest
        || run.snapshot["pending_hyper_adoption"].is_object()
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_history_runs h JOIN zeek_invocations i ON i.run_id=h.run_id
             JOIN zeek_run_continuations c ON c.run_id=h.run_id
             WHERE h.run_id=? AND h.held=1 AND h.held_reason='legacy_boundary'
              AND i.id=? AND i.generation=? AND i.status='waiting_input' AND i.parent_id IS NULL
              AND c.status='queued' AND json_extract(c.payload,'$.dispatch_id')=?",
            )?
            .exists(params![
                run.id,
                step.invocation_id,
                run.generation,
                step.dispatch_id
            ])?
    {
        return Err(invalid());
    }
    retained(db, &run, &source.checkpoint.checkpoint_id)?;
    for op in &step.completed {
        if !db.prepare_cached(
            "SELECT 1 FROM zeek_operations WHERE run_id=? AND id=? AND logical_key=? AND claim_token IS NULL
             AND json_extract(snapshot_json,'$.action_digest')=? AND status='succeeded'"
        )?.exists(params![run.id,op.operation_id,op.logical_key,op.action_digest])?{
            return Err(invalid());
        }
    }
    let [mut item]: [Value; 1] = inputs::pending(db, &run)?
        .try_into()
        .map_err(|_| invalid())?;
    if item["id"] != step.result.input_id
        || item["question_id"] != step.result.question_id
        || item["kind"] != "answer"
        || item["input"]["content_blocks"][0]["text"] != step.result.answer
        || item["expected_generation"] != run.generation
    {
        return Err(invalid());
    }
    let raw = serde_json::to_string(step)?;
    db.execute(
        "INSERT INTO zeek_history_answers(run_id,checkpoint_id,dispatch_id,input_id,result_json,created_at)
         VALUES(?,?,?,?,?,?)",
        params![run.id,source.checkpoint.checkpoint_id,step.dispatch_id,step.result.input_id,raw,req.now]
    )?;
    inputs::settle(db, req, &run, &mut item, "applied", Some(run.generation))?;
    // Only the isolated reducer can produce this receipt. Preserve the
    // matching tool result before materializing its already admitted input.
    crate::conversations::append_message(
        db,
        req,
        crate::conversations::NewMessage {
            session_id: &run.session,
            turn_id: Some(&run.turn),
            invocation_id: Some(&step.invocation_id),
            attempt_id: None,
            role: "tool",
            agent_name: None,
            status: "completed",
            source_ids: vec![step.result.input_id.clone()],
            blocks: vec![
                json!({"type":"tool_result","block_id":crate::new_id("block"),
            "tool_call_id":step.result.tool_call_id,"tool_name":"ask_user","text":"{\"answered\":true}",
            "artifact_id":null,"data":{"failed":false,"tool":"ask_user","question_id":step.result.question_id}}),
            ],
        },
    )?;
    inputs::materialize(db, req, &run, &item)?;
    if db.execute(
        "DELETE FROM zeek_run_continuations WHERE run_id=? AND status='queued'
         AND json_extract(payload,'$.dispatch_id')=?",
        params![run.id, step.dispatch_id],
    )? != 1
        || db.execute(
            "UPDATE zeek_history_runs SET held_reason='answered' WHERE run_id=? AND held=1",
            [&run.id],
        )? != 1
    {
        return Err(invalid());
    }
    run.snapshot["pending_input_ids"] = json!([]);
    let plan = run.plan(db, Transition::Interrupt)?;
    run.transition(db,req,plan,None,Some(
        "The admitted answer was applied. Verify the legacy execution binding before continuing."
    ))
}
