//! A conversation conversion pins message versions. Workers recover the
//! original bytes from those versions rather than copying live history.
use super::*;
use crate::execution::JobLease;

const LIMIT: usize = 16 * 1024 * 1024;

fn limit() -> Error {
    Error::new(
        413,
        "payload_too_large",
        "The selected conversation exceeds the workflow input limit.",
    )
}

fn session(db: &Connection, id: &str) -> Result<Value> {
    conversations::require_session(db, id, true)?;
    conversations::current(db, "session", id)
}

pub(super) async fn accept(store: &Store, req: Call, key: RequestKey) -> Result<Reply> {
    ensure_fields(
        &req.body,
        &["source", "target", "session_id", "through_message_id"],
    )?;
    if !matches!(req.body["target"].as_str(), Some("graph" | "yaml")) {
        return Err(invalid());
    }
    let id = field(&req.body, "session_id")?.to_string();
    let workspace = store
        .read(move |db| {
            Ok(session(db, &id)?["workspace_id"]
                .as_str()
                .map(str::to_owned))
        })
        .await?;
    configuration::refresh_resources(store, workspace.as_deref(), None).await?;
    store.mutate(req, key, prepare, enqueue).await
}

fn prepare(db: &Connection, req: &mut Call) -> Result<()> {
    let id = field(&req.body, "session_id")?;
    let mut choice = Call::new("createTurn");
    choice.epoch = req.epoch.clone();
    choice.path.insert("session_id".into(), id.into());
    choice.body =
        json!({"input":{"content_blocks":[{"type":"text","text":"Prepare a workflow draft."}]}});
    let selection = conversations::admission::prepare(db, &choice)?;
    let end = if req.body.get("through_message_id").is_some() {
        db.prepare_cached(
            "SELECT ordinal FROM zeek_session_messages WHERE session_id=? AND message_id=?",
        )?
        .query_row([id, field(&req.body, "through_message_id")?], |r| {
            r.get::<_, i64>(0)
        })
        .optional()?
        .ok_or_else(Error::missing)?
    } else {
        i64::MAX
    };
    let mut stmt=db.prepare_cached(
        "SELECT l.message_id,v.version,json_extract(v.snapshot_json,'$.content_digest'),
               length(cast(v.snapshot_json AS BLOB))
         FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
          JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(l.frozen_version,m.version)
         WHERE l.session_id=? AND l.ordinal<=? ORDER BY l.ordinal"
    )?;
    let mut used = 0usize;
    let mut rows = stmt.query(params![id, end])?;
    let mut records = vec![];
    while let Some(row) = rows.next()? {
        used = used
            .checked_add(row.get::<_, usize>(3)?)
            .filter(|v| *v <= LIMIT)
            .ok_or_else(limit)?;
        records.push(
            json!({"id":row.get::<_,String>(0)?,"version":row.get::<_,u64>(1)?,
            "digest":row.get::<_,String>(2)?}),
        );
    }
    if records.is_empty() {
        return Err(Error::new(
            422,
            "invalid_request",
            "Choose a conversation with saved messages.",
        ));
    }
    let sources = Value::Array(records);
    req.prepared = json!({"version":selection["session_version"],"job":{
        "session_id":id,"workspace_id":selection["config"]["workspace_id"],
        "permission_revision":execution::permission_revision(db,id)?,"configuration":selection["config"],
        "target":req.body["target"],"source_digest":digest(&sources),"sources":sources
    }});
    Ok(())
}

fn enqueue(db: &Connection, req: &Call) -> Result<Reply> {
    let payload = &req.prepared["job"];
    let id = field(payload, "session_id")?;
    let current = session(db, id)?;
    if current["version"] != req.prepared["version"]
        || current["workspace_id"] != payload["workspace_id"]
        || payload["permission_revision"] != execution::permission_revision(db, id)?
    {
        return Err(conflict());
    }
    configuration::verify_selection(db, &payload["configuration"])?;
    let accepted = execution::enqueue_job(
        db,
        req,
        "workflow_conversion",
        payload.clone(),
        "restart",
        None,
    )?;
    let job = field(&accepted, "job_id")?.to_owned();
    let pinned=db.execute("INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
         SELECT 'message_version',l.message_id||':'||v.version,'job',?3,'Workflow draft input'
         FROM json_each(?1) j JOIN zeek_session_messages l ON l.message_id=json_extract(j.value,'$.id')
          JOIN zeek_messages m ON m.id=l.message_id
          JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(l.frozen_version,m.version)
         WHERE l.session_id=?2 AND v.version=json_extract(j.value,'$.version')
           AND json_extract(v.snapshot_json,'$.content_digest')=json_extract(j.value,'$.digest')",
           params![payload["sources"].to_string(),id,job])?;
    if pinned != payload["sources"].as_array().ok_or_else(conflict)?.len() {
        return Err(conflict());
    }
    Ok(Reply::json(202, accepted).location(format!("/api/v1/jobs/{job}")))
}

pub(crate) fn verify(db: &Connection, job: &JobLease) -> Result<()> {
    let id = job.session_id.as_deref().ok_or_else(conflict)?;
    let cfg = &job.payload["configuration"];
    if job.kind != "workflow_conversion"
        || cfg["workspace_id"].as_str() != job.workspace_id.as_deref()
        || job.payload["permission_revision"] != execution::permission_revision(db, id)?
        || job.payload["session_id"] != id
        || job.run_id.is_some()
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_sessions WHERE id=? AND workspace_id IS ?
                AND archived_at IS NULL AND deleted_at IS NULL AND context_epoch=?",
            )?
            .exists(params![id, job.workspace_id, cfg["context_epoch"].as_u64()])?
    {
        return Err(conflict());
    }
    configuration::verify_selection(db, cfg)
}

pub(crate) fn messages(db: &Connection, job: &JobLease) -> Result<Value> {
    verify(db, job)?;
    let sources = &job.payload["sources"];
    if digest(sources) != job.payload["source_digest"] {
        return Err(conflict());
    }
    let mut query=db.prepare_cached(
        "SELECT v.snapshot_json FROM json_each(?1) j
          JOIN zeek_session_messages l ON l.message_id=json_extract(j.value,'$.id') AND l.session_id=?2
          JOIN zeek_message_versions v ON v.message_id=l.message_id
            AND v.version=json_extract(j.value,'$.version') AND (l.frozen_version IS NULL OR l.frozen_version=v.version)
          JOIN zeek_retention_pins p ON p.target_id=v.message_id||':'||v.version AND p.target_kind='message_version'
            AND p.owner_kind='job' AND p.owner_id=?3
         ORDER BY j.key")?;
    let mut rows = query.query(params![sources.to_string(), job.session_id, job.job_id])?;
    let mut result = vec![];
    let mut used = 0usize;
    for source in sources.as_array().ok_or_else(conflict)? {
        let raw: String = rows.next()?.ok_or_else(conflict)?.get(0)?;
        used = used
            .checked_add(raw.len())
            .filter(|v| *v <= LIMIT)
            .ok_or_else(limit)?;
        let saved = zeekagent_domain::strict_json(&raw).map_err(|_| conflict())?;
        if saved["id"] != source["id"]
            || saved["version"] != source["version"]
            || saved["content_digest"] != source["digest"]
            || digest(&saved["content_blocks"]) != source["digest"]
        {
            return Err(conflict());
        }
        let content: Vec<_> = saved["content_blocks"]
            .as_array()
            .ok_or_else(conflict)?
            .iter()
            .filter(|block| matches!(block["type"].as_str(), Some("text" | "tool_result")))
            .map(|block| json!({"type":block["type"],"text":block["text"]}))
            .collect();
        result.push(json!({"id":saved["id"],"role":saved["role"],"status":saved["status"],"content":content}));
    }
    if result.is_empty() || rows.next()?.is_some() {
        return Err(conflict());
    }
    Ok(Value::Array(result))
}

pub(crate) fn convert_reply(text: &str, job: &JobLease) -> Result<Value> {
    if text.len() > LIMIT {
        return Err(limit());
    }
    let reply = zeekagent_domain::strict_json(text).map_err(|_| invalid())?;
    ensure_fields(&reply, &["yaml"])?;
    let document = decode_yaml(field(&reply, "yaml")?.as_bytes())?;
    let mut call = Call::new("convertWorkflow");
    call.body = json!({"source":"graph","target":job.payload["target"],"document":document});
    conversion(&mut call)?;
    let draft = &mut call.prepared;
    draft["diagnostics"].as_array_mut().ok_or_else(conflict)?.push(json!({
        "code":"workflow_conversation_sources","severity":"info",
        "message":"Review the frozen conversation draft before publication.",
        "details":{"source_digest":job.payload["source_digest"],"sources":job.payload["sources"]}
    }));
    if draft.to_string().len() > LIMIT {
        return Err(limit());
    }
    Ok(call.prepared)
}
