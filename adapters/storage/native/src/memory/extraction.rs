//! Incremental automatic extraction. Pin source identities, not conversation
//! copies. Re-read and intersect every source with live authority at delivery.
use super::*;
use crate::{configuration, execution, inference, providers};
use zeekagent_kernel::JobLease;
use zeekagent_models::{Binding, client::Cancellation};

mod proposals;
mod segments;
pub(crate) use proposals::prepare;

pub(crate) fn target(
    db: &Connection,
    workspace: Option<&str>,
    memory: &Value,
    selected: &Binding,
) -> Result<Value> {
    if memory["automatic_extraction"] != true {
        return Ok(Value::Null);
    }
    let binding = if let Some(name) = memory["extraction_model_ref"].as_str() {
        providers::load_binding(db, workspace, name)?
    } else {
        selected.clone()
    };
    Ok(json!({"model_ref":binding.model_ref(),"fingerprint":semantic::signature(&binding)}))
}

// An extraction model is optional. A revoked optional route must not turn a
// successfully delivered run back into an error.
fn authority(db: &Connection, session: &str, cfg: &Value) -> Result<(Binding, Value)> {
    let target = &cfg["extraction_target"];
    let workspace = cfg["workspace_id"].as_str();
    if cfg["format"] != "zeek.native-run/1"
        || cfg["memory"]["automatic_extraction"] != true
        || cfg["permission_level"] == "workspace_readonly"
        || !cfg["execution_limit"].is_null()
        || !cfg["workflow"].is_null()
        || !target.is_object()
    {
        return Err(denied());
    }
    let identity:String=db.query_row(
        "SELECT json_array(s.permission_revision,w.location_epoch) FROM zeek_sessions s
          LEFT JOIN zeek_workspaces w ON w.id=s.workspace_id
          WHERE s.id=?1 AND s.context_epoch=?2 AND s.workspace_id IS ?3 AND s.deleted_at IS NULL
            AND s.archived_at IS NULL AND s.permission_level<>'workspace_readonly'
            AND (s.workspace_id IS NULL OR (w.id IS NOT NULL AND w.deleted_at IS NULL AND w.archived_at IS NULL))",
        params![session,cfg["context_epoch"].as_i64(),workspace],|r|r.get(0)).optional()?.ok_or_else(denied)?;
    let mut memory = settings::read(db)?["memory"].clone();
    if let Some(raw) = db
        .query_row(
            "SELECT body FROM zeek_workspace_settings WHERE workspace_id=?",
            [workspace],
            |r| r.get::<_, String>(0),
        )
        .optional()?
    {
        let ws: Value = serde_json::from_str(&raw)?;
        if let Some(overrides) = ws.get("memory") {
            settings::merge(&mut memory, overrides);
        }
    }
    if memory["automatic_extraction"] != true
        || memory["extraction_model_ref"] != cfg["memory"]["extraction_model_ref"]
    {
        return Err(denied());
    }
    let binding = providers::load_binding(db, workspace, field(target, "model_ref")?)?;
    if target["fingerprint"] != semantic::signature(&binding) {
        return Err(conflict());
    }
    configuration::verify_selection(db, cfg)?;
    Ok((binding, serde_json::from_str(&identity)?))
}

fn records(db: &Connection, session: &str, epoch: i64, job: Option<&str>) -> Result<Vec<Value>> {
    // Never promote a delegated task, its attachments or any derived reply
    // into memory. Only user-authored text survives file-bearing sessions.
    let mut stmt=db.prepare_cached("WITH eligible AS (
          SELECT m.id,m.version,m.role,m.content_json,m.content_digest,m.created_at,m.source_ids,l.ordinal,
             json_extract(r.snapshot_json,'$.execution_limit') IS NOT NULL AS restricted
          FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id AND m.owner_session_id=l.session_id
          JOIN zeek_turns t ON t.id=m.turn_id AND t.session_id=l.session_id
          JOIN zeek_runs r ON r.id=t.effective_run_id AND r.turn_id=t.id AND r.session_id=t.session_id
          JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
          WHERE l.session_id=?1 AND l.inherited_from IS NULL AND l.context_visible=1 AND l.context_epoch=?2
            AND l.frozen_version IS NULL AND m.role IN('user','assistant','tool')
            AND m.status='completed' AND t.status='completed' AND r.status='succeeded'
            AND json_extract(c.snapshot_json,'$.format')='zeek.native-run/1'
            AND json_extract(c.snapshot_json,'$.memory.automatic_extraction')=1
            AND json_extract(c.snapshot_json,'$.permission_level')<>'workspace_readonly'
            AND json_extract(c.snapshot_json,'$.workflow') IS NULL
            AND (m.invocation_id IS NULL OR EXISTS(SELECT 1 FROM zeek_invocations i
                WHERE i.id=m.invocation_id AND i.run_id=r.id AND i.parent_id IS NULL))
        ), files AS (
          SELECT 1 FROM eligible e,json_each(e.content_json) b
          WHERE restricted OR json_extract(b.value,'$.type') IN ('image','artifact') LIMIT 1
        )
        SELECT id,version,role,content_json,content_digest,created_at,source_ids FROM eligible m
        WHERE NOT restricted AND (role='user' OR NOT EXISTS(SELECT 1 FROM files))
          AND NOT EXISTS(SELECT 1 FROM zeek_jobs j,json_each(j.payload_json,'$.sources') s
                WHERE j.kind='memory_extraction' AND j.status NOT IN ('failed','cancelled') AND j.id IS NOT ?3
                AND json_extract(j.payload_json,'$.session_id')=?1 AND json_extract(s.value,'$.id')=m.id
                AND json_extract(s.value,'$.version')=m.version AND json_extract(s.value,'$.digest')=m.content_digest)
          AND (?3 IS NULL OR EXISTS(SELECT 1 FROM zeek_retention_pins p
               WHERE p.target_kind='message' AND p.target_id=m.id AND p.owner_kind='job' AND p.owner_id=?3))
        ORDER BY ordinal")?;
    let mut rows = stmt.query(params![session, epoch, job])?;
    let mut out = vec![];
    while let Some(r) = rows.next()? {
        let blocks: Value = serde_json::from_str(&r.get::<_, String>(3)?)?;
        let checksum = r.get::<_, String>(4)?;
        if digest(&blocks)? != checksum {
            return Err(conflict());
        }
        let text = blocks
            .as_array()
            .ok_or_else(conflict)?
            .iter()
            .filter(|b| matches!(b["type"].as_str(), Some("text" | "tool_result")))
            .filter_map(|b| b["text"].as_str())
            .collect::<Vec<_>>()
            .join("\n");
        if text.trim().is_empty() {
            continue;
        }
        let links: Value = serde_json::from_str(&r.get::<_, String>(6)?)?;
        out.push(json!({"id":r.get::<_,String>(0)?,"version":r.get::<_,i64>(1)?,
            "role":r.get::<_,String>(2)?,"content":text,"digest":checksum,"created_at":r.get::<_,String>(5)?,
            "source_ids":links}));
    }
    Ok(out)
}

fn sources(values: &[Value]) -> Vec<Value> {
    values
        .iter()
        .map(|item| json!({"id":item["id"],"version":item["version"],"digest":item["digest"]}))
        .collect()
}

pub(crate) fn extract_completed(db: &Connection, req: &Call, run: &str) -> Result<()> {
    let Some((session,raw,config_hash))=db.query_row(
        "SELECT r.session_id,c.snapshot_json,c.digest FROM zeek_runs r
          JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
          WHERE r.id=?1 AND r.status='succeeded' AND json_type(c.snapshot_json,'$.extraction_target')='object'
            AND json_extract(r.snapshot_json,'$.execution_limit') IS NULL
            AND NOT EXISTS(SELECT 1 FROM zeek_runs q WHERE q.session_id=r.session_id AND q.status='queued')
            AND NOT EXISTS(SELECT 1 FROM zeek_jobs j WHERE j.run_id=r.id AND j.kind='memory_extraction')",
        [run],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?))).optional()? else{
        return Ok(())
    };
    checked(db, req)?;
    let cfg: Value = serde_json::from_str(&raw)?;
    if digest(&cfg)? != config_hash {
        return Err(conflict());
    }
    let (binding, identity) = match authority(db, &session, &cfg) {
        Ok(ok) => ok,
        Err(e) if e.status < 500 => return Ok(()),
        Err(e) => return Err(e),
    };
    let records = records(
        db,
        &session,
        cfg["context_epoch"].as_i64().ok_or_else(conflict)?,
        None,
    )?;
    if records.is_empty() {
        return Ok(());
    }
    let sources = sources(&records);
    let messages = records.iter().map(|v| v["id"].clone()).collect::<Vec<_>>();
    let segments = segments::plan(db, &cfg, &binding, &records)?;
    let payload = json!({"session_id":session,"workspace_id":cfg["workspace_id"],"run_id":run,
        "model_ref":binding.model_ref(),"messages":messages,"sources":sources,"source_digest":digest(&json!(sources))?,
        "records_digest":digest(&json!(records))?,"configuration":cfg,"authority":identity,"segments":segments,
        "timeout_seconds":cfg["limits"]["tool_timeout_seconds"]});
    let accepted =
        execution::enqueue_job(db, req, "memory_extraction", payload, "restart", Some(run))?;
    let mut pin = db.prepare_cached(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
        VALUES('message',?1,'job',?2,'Frozen automatic extraction source')",
    )?;
    for id in &messages {
        pin.execute(params![id.as_str(), field(&accepted, "job_id")?])?;
    }
    Ok(())
}

fn load(db: &Connection, job: &JobLease) -> Result<(Binding, Vec<Value>)> {
    let p = &job.payload;
    let cfg = &p["configuration"];
    let session = field(p, "session_id")?;
    if job.kind!="memory_extraction"||cfg["workspace_id"]!=p["workspace_id"]
        ||p["workspace_id"].as_str()!=job.workspace_id.as_deref()||job.session_id.as_deref()!=Some(session)
        ||job.run_id.as_deref()!=p["run_id"].as_str()
        ||!db.prepare_cached("SELECT 1 FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
            WHERE r.status='succeeded' AND r.id=? AND r.session_id=? AND c.digest=?")?
            .exists(params![job.run_id,session,digest(cfg)?])?{return Err(conflict())}
    let (target, owner) = authority(db, session, cfg)?;
    if p["authority"] != owner || target.model_ref().as_deref() != p["model_ref"].as_str() {
        return Err(denied());
    }
    let records = records(
        db,
        session,
        cfg["context_epoch"].as_i64().ok_or_else(conflict)?,
        Some(&job.job_id),
    )?;
    let ids = records.iter().map(|v| v["id"].clone()).collect::<Vec<_>>();
    if records.is_empty()
        || p["sources"] != json!(sources(&records))
        || p["source_digest"] != digest(&p["sources"])?
        || p["messages"] != json!(ids)
        || p["records_digest"] != digest(&json!(records))?
    {
        return Err(conflict());
    }
    Ok((target, records))
}

pub(crate) fn binding(db: &Connection, job: &JobLease) -> Result<Binding> {
    let (target, records) = load(db, job)?;
    for segment in job.payload["segments"].as_array().ok_or_else(conflict)? {
        segments::validate(db, job, segment, &records)?;
    }
    Ok(target)
}

pub(super) async fn execute(
    store: &Arc<Store>,
    job: &Arc<JobLease>,
    cancel: &Cancellation,
) -> Result<Value> {
    let segments = job.payload["segments"]
        .as_array()
        .filter(|v| !v.is_empty())
        .ok_or_else(conflict)?;
    for ordinal in 0..segments.len() {
        if cancel.cancelled() {
            return Err(conflict());
        }
        let work = job.clone();
        let request = store
            .read(move |db| {
                let (target, records) = load(db, &work)?;
                if db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_memory_job_steps
                WHERE job_id=? AND ordinal=? AND proposals IS NOT NULL",
                    )?
                    .exists(params![work.job_id, ordinal])?
                {
                    return Ok(None);
                }
                Ok(Some(segments::request(
                    db, &work, ordinal, &records, &target,
                )?))
            })
            .await?;
        if let Some(request) = request {
            inference::memory::extract(store.clone(), job.clone(), ordinal, request, cancel)
                .await?;
        }
    }
    let current = job.clone();
    let stop = cancel.clone();
    store
        .write(move |db| {
            if stop.cancelled() {
                return Err(conflict());
            }
            proposals::publish(db, &current)
        })
        .await
}
