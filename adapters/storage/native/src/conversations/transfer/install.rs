//! Restore selected public history with new identifiers. The import is an
//! archive, not a runnable checkpoint, delegation, approval or model request.
use super::*;
use crate::conversations::{jobs, messages};

pub(super) struct Install {
    data: Value,
    counts: Value,
    _held: Vec<artifacts::blob_guard::Hold>,
}

fn hold(
    root: &Path,
    files: &Files,
    items: &[Value],
    max: u64,
) -> Result<Vec<artifacts::blob_guard::Hold>> {
    let mut held = vec![];
    let mut saved = BTreeSet::new();
    for asset in items {
        let digest = field(asset, "digest")?;
        if !saved.insert(digest) {
            continue;
        }
        let key = format!(
            "artifacts/{}",
            digest.strip_prefix("sha256:").ok_or_else(invalid)?
        );
        let bytes = files.get(&key).ok_or_else(invalid)?;
        held.push(artifacts::blob_guard::Hold::publish(root, digest)?);
        artifacts::store_blob(root, digest, bytes, max)?;
    }
    Ok(held)
}

pub(super) async fn prepare(
    store: &Store,
    lease: &JobLease,
    mut data: Value,
    files: Files,
    stop: &Cancellation,
) -> Result<Install> {
    let mut counts = json!({});
    let allowed = &lease.payload;
    data["selection"] = allowed["selection"].clone();
    for category in [
        "configuration",
        "agents",
        "skills",
        "memories",
        "workflows",
        "sessions",
    ] {
        if !selected(allowed, category) {
            data[category] = if category == "configuration" {
                Value::Null
            } else {
                json!([])
            };
        }
    }
    if !selected(allowed, "sessions") {
        data["artifacts"] = json!([]);
    }
    if LOCAL.iter().any(|key| selected(allowed, key)) {
        counts = configuration::import_workspace(store, lease, &data, &files).await?;
    }
    if stop.cancelled() {
        return Err(changed());
    }
    if selected(allowed, "workflows") {
        counts["workflows"] = json!(workflows::import_workspace(store, lease, &data).await?);
    }
    let mut held = vec![];
    if selected(allowed, "sessions") {
        counts["sessions"] = json!(list(&data, "sessions")?.len());
        let root = store.directory().to_owned();
        let max = store.read(max_size).await?;
        let items = list(&data, "artifacts")?.to_vec();
        held = tokio::task::spawn_blocking(move || hold(&root, &files, &items, max))
            .await
            .map_err(|_| Error::unavailable())??;
    }
    Ok(Install {
        data,
        counts,
        _held: held,
    })
}

struct Destination<'a> {
    db: &'a Connection,
    call: &'a Call,
    transfer: &'a str,
    workspace: &'a str,
    source: &'a str,
    job: &'a str,
}

impl Install {
    pub(super) fn publish(self, db: &Connection, req: &Call, lease: &JobLease) -> Result<Value> {
        let source = field(&lease.payload, "archive_id")?;
        let workspace = field(&lease.payload, "workspace_id")?;
        if selected(&lease.payload, "sessions") {
            let target = Destination {
                db,
                call: req,
                transfer: field(&lease.payload, "transfer_id")?,
                workspace,
                source,
                job: &lease.job_id,
            };
            target.artifacts(&self.data)?;
            target.sessions(&self.data)?;
            target.history(&self.data)?;
            target.messages(&self.data)?;
        }
        Ok(
            json!({"kind":"workspace_import","workspace_id":workspace,"imported_counts":self.counts,
            "diagnostics":[{"code":"portable_history_imported","severity":"info",
                "message":"Declarations require activation. Imported history has new identities and no runnable checkpoints.",
                "details":{"archive_artifact_id":source}}]}),
        )
    }
}

fn terminal(item: &Value) -> &str {
    match item["status"].as_str() {
        Some(value @ ("succeeded" | "failed" | "cancelled")) => value,
        _ => "cancelled",
    }
}

impl Destination<'_> {
    fn id(&self, prefix: &str, source: &str) -> Result<String> {
        let hash = digest(&json!({"import_job":self.transfer,"source_id":source}))?;
        Ok(format!("{prefix}_{}", &hash[7..39]))
    }
    fn remap(&self, prefix: &str, value: &Value) -> Result<Value> {
        match value.as_str() {
            Some(id) => Ok(json!(self.id(prefix, id)?)),
            None if value.is_null() => Ok(Value::Null),
            _ => Err(invalid()),
        }
    }
    fn attachments(&self, list: &mut Value) -> Result<()> {
        if let Some(items) = list.as_array_mut() {
            for item in items {
                *item = self.remap("artifact", item)?;
            }
        } else if !list.is_null() {
            return Err(invalid());
        }
        Ok(())
    }
    fn blocks(&self, body: &mut Value) -> Result<()> {
        let content = body["content_blocks"].as_array_mut().ok_or_else(invalid)?;
        for block in content {
            if block.get("block_id").is_some() {
                block["block_id"] = self.remap("block", &block["block_id"])?;
            }
            if block.get("artifact_id").is_some() {
                block["artifact_id"] = self.remap("artifact", &block["artifact_id"])?;
            }
        }
        Ok(())
    }
    fn artifacts(&self, data: &Value) -> Result<()> {
        for item in list(data, "artifacts")? {
            let id = self.id("artifact", field(item, "id")?)?;
            let metadata = json!({"id":id,"version":1,"created_at":self.call.now,"updated_at":self.call.now,
                "media_type":item["media_type"],"byte_length":item["byte_length"],"digest":item["digest"],
                "filename":item["filename"],"status":"ready","content_url":format!("/api/v1/artifacts/{id}/content"),
                "origin":{"kind":"workspace_import","job_id":self.job,"workspace_id":self.workspace}});
            self.db.execute(
                "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?)",
                params![id, metadata.to_string()],
            )?;
            pin(self.db, &id, self.job)?;
        }
        Ok(())
    }

    fn sessions(&self, data: &Value) -> Result<()> {
        let db = self.db;
        let mut sessions = BTreeMap::new();
        for item in list(data, "sessions")? {
            let src = &item["session"];
            sessions.insert(field(src, "id")?, src);
        }
        for session in graph::ordered(&sessions, "parent_session_id")? {
            let key = self.id("session", field(session, "id")?)?;
            let parent = self.remap("session", &session["parent_session_id"])?;
            let archive = (session["archived"] == true).then_some(&self.call.now);
            db.execute(
                "INSERT INTO zeek_sessions(id,version,created_at,updated_at,workspace_id,title,
                permission_level,execution_mode,parent_session_id,context_epoch,archived_at)
                VALUES(?,1,?,?,?,?,'workspace_readonly',?,?,?,?)",
                params![
                    key,
                    field(session, "created_at")?,
                    self.call.now,
                    self.workspace,
                    session["title"].as_str().ok_or_else(invalid)?,
                    field(session, "execution_mode")?,
                    parent.as_str(),
                    session["context_epoch"].as_i64().unwrap_or(0),
                    archive
                ],
            )?;
            let copy = jobs::allocate_copy(db, self.call, &key, self.workspace)?;
            db.execute(
                "UPDATE zeek_sessions SET working_copy_id=? WHERE id=?",
                params![copy, key],
            )?;
            crate::conversations::configuration(
                db,
                self.call,
                "session",
                &current(db, "session", &key)?,
            )?;
        }
        Ok(())
    }

    fn history(&self, data: &Value) -> Result<()> {
        let runs = graph::records(data, "runs")?;
        for item in graph::records(data, "turns")?.into_values() {
            let mut input = item["input"].clone();
            input["mentioned_agents"] = json!([]);
            self.attachments(&mut input["attachments"])?;
            self.blocks(&mut input)?;
            let status = match field(item, "status")? {
                state @ ("completed" | "failed" | "cancelled") => state,
                _ => "cancelled",
            };
            self.db.execute(
                "INSERT INTO zeek_turns(id,version,created_at,updated_at,session_id,ordinal,status,
                 input_json,effective_run_id) VALUES(?,1,?,?,?,?,?,?,?)",
                params![
                    self.id("turn", field(item, "id")?)?,
                    field(item, "created_at")?,
                    self.call.now,
                    self.id("session", field(item, "session_id")?)?,
                    item["ordinal"].as_i64(),
                    status,
                    input.to_string(),
                    self.remap("run", &item["effective_run_id"])?.as_str()
                ],
            )?;
        }
        for (&id, run) in &runs {
            let session = self.id("session", field(run, "session_id")?)?;
            let config = json!({"permission_level":"workspace_readonly","execution_mode":"isolated",
                "model_ref":null,"workspace_id":self.workspace,"context_epoch":0,"limits":{},
                "source_digests":{"import_archive":self.source}});
            let hash = digest(&config)?;
            let thread = self.id("thread", id)?;
            let config_id = self.id("config", id)?;
            let status = terminal(run);
            let format = "zeek-imported-history-v1";
            let mut snapshot = (*run).clone();
            snapshot["id"] = json!(self.id("run", id)?);
            snapshot["version"] = json!(1);
            snapshot["updated_at"] = json!(self.call.now);
            snapshot["turn_id"] = self.remap("turn", &run["turn_id"])?;
            snapshot["session_id"] = json!(session);
            snapshot["thread_id"] = json!(thread);
            snapshot["graph_version"] = json!(format);
            snapshot["config_digest"] = json!(hash);
            snapshot["status"] = json!(status);
            snapshot["checkpoint_sync"] = json!("unverified");
            snapshot["pending_input_ids"] = json!([]);
            snapshot["pending_approval_ids"] = json!([]);
            snapshot["awaiting_children"] = json!(false);
            for key in [
                "pending_hyper_adoption",
                "execution_limit",
                "execution_limit_ref",
                "workflow_version_id",
                "checkpoint_ref",
                "origin_run_id",
                "development_id",
            ] {
                snapshot.as_object_mut().ok_or_else(invalid)?.remove(key);
            }
            snapshot["retry_of_run_id"] = if run["retry_of_run_id"]
                .as_str()
                .is_some_and(|prior| runs.contains_key(prior))
            {
                self.remap("run", &run["retry_of_run_id"])?
            } else {
                Value::Null
            };
            self.db.execute("INSERT INTO zeek_config_snapshots(id,digest,snapshot_json,created_at) VALUES(?,?,?,?)",
                params![config_id,hash,config.to_string(),self.call.now])?;
            self.db.execute("INSERT INTO zeek_graph_threads(thread_id,session_id,graph_version,config_digest,status)
                VALUES(?,?,?,?,?)",params![thread,session,format,hash,status])?;
            self.db.execute("INSERT INTO zeek_runs(id,version,created_at,updated_at,session_id,turn_id,thread_id,
                config_snapshot_id,generation,status,snapshot_json) VALUES(?,1,?,?,?,?,?,?,?,?,?)",
                params![snapshot["id"].as_str(),field(run,"created_at")?,self.call.now,session,
                    snapshot["turn_id"].as_str(),thread,config_id,run["generation"].as_i64(),status,snapshot.to_string()])?;
        }
        self.executions(data)
    }

    fn executions(&self, data: &Value) -> Result<()> {
        for (name, kind, parent) in [
            ("invocations", "invocation", "parent_id"),
            ("attempts", "attempt", "parent_attempt_id"),
        ] {
            let mut sequence = BTreeMap::<&str, usize>::new();
            for record in graph::ordered(&graph::records(data, name)?, parent)? {
                let source = field(record, "run_id")?;
                let ordinal = sequence.entry(source).or_default();
                *ordinal += 1;
                let key = self.id(kind, field(record, "id")?)?;
                let run = self.id("run", source)?;
                let status = terminal(record);
                let created_at = field(record, "created_at")?;
                let mut value = record.clone();
                value["id"] = json!(key);
                value["run_id"] = json!(run);
                value["version"] = json!(1);
                value["updated_at"] = json!(self.call.now);
                value["status"] = json!(status);
                value[parent] = self.remap(kind, &record[parent])?;
                if kind == "invocation" {
                    self.attachments(&mut value["artifact_ids"])?;
                    value["debug_capabilities"] = json!(["events"]);
                    for k in ["task_id", "input_snapshot_id", "output_snapshot_id"] {
                        value[k] = Value::Null;
                    }
                    value["output_integrated"] = json!(false);
                    self.db.execute("INSERT INTO zeek_invocations(id,version,created_at,updated_at,run_id,parent_id,
                        ordinal,execution_key,generation,status,snapshot_json) VALUES(?,1,?,?,?,?,?,?,?,?,?)",
                        params![key,created_at,self.call.now,run,value[parent].as_str(),*ordinal,format!("import:{key}"),
                            value["generation"].as_i64(),status,value.to_string()])?;
                } else {
                    value["invocation_id"] = self.remap("invocation", &record["invocation_id"])?;
                    self.db.execute("INSERT INTO zeek_attempts(id,version,created_at,updated_at,run_id,invocation_id,
                        parent_attempt_id,ordinal,execution_key,kind,attempt_number,status,snapshot_json)
                        VALUES(?,1,?,?,?,?,?,?,?,?,?,?,?)",
                        params![key,created_at,self.call.now,run,value["invocation_id"].as_str(),
                            value[parent].as_str(),*ordinal,format!("import:{key}"),field(&value,"kind")?,
                            value["attempt_number"].as_i64(),status,value.to_string()])?;
                }
            }
        }
        Ok(())
    }

    fn messages(&self, data: &Value) -> Result<()> {
        let mut versions = BTreeMap::<&str, BTreeMap<i64, Value>>::new();
        for item in list(data, "sessions")? {
            for msg in list(item, "messages")? {
                let source = field(msg, "id")?;
                let version = msg["version"].as_i64().ok_or_else(invalid)?;
                let rows = versions.entry(source).or_default();
                if rows.contains_key(&version) {
                    continue;
                }
                let mut value = msg.clone();
                for (name, kind) in [
                    ("id", "msg"),
                    ("turn_id", "turn"),
                    ("session_id", "session"),
                    ("invocation_id", "invocation"),
                    ("attempt_id", "attempt"),
                ] {
                    value[name] = self.remap(kind, &msg[name])?;
                }
                if value["status"] == "streaming" {
                    value["status"] = json!("failed")
                }
                self.blocks(&mut value)?;
                value["content_digest"] = json!(digest(&value["content_blocks"])?);
                value["source_ids"] = json!([self.source]);
                rows.insert(version, value);
            }
        }
        for group in versions.values() {
            let (number, row) = group.last_key_value().ok_or_else(invalid)?;
            self.db.execute("INSERT INTO zeek_messages(id,version,created_at,updated_at,owner_session_id,turn_id,
                invocation_id,attempt_id,role,agent_name,content_json,content_digest,status,source_ids)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",params![field(row,"id")?,number,field(row,"created_at")?,
                    field(row,"updated_at")?,field(row,"session_id")?,row["turn_id"].as_str(),
                    row["invocation_id"].as_str(),row["attempt_id"].as_str(),field(row,"role")?,
                    row["agent_name"].as_str(),row["content_blocks"].to_string(),field(row,"content_digest")?,
                    field(row,"status")?,row["source_ids"].to_string()])?;
            for message in group.values() {
                messages::save_version(self.db, message)?;
            }
        }
        for item in list(data, "sessions")? {
            let links = list(item, "links")?
                .iter()
                .map(|link| {
                    Ok((
                        field(link, "message_id")?,
                        link["context_epoch"].as_i64().ok_or_else(invalid)?,
                    ))
                })
                .collect::<Result<BTreeMap<_, _>>>()?;
            let source = field(&item["session"], "id")?;
            let session = self.id("session", source)?;
            for (ordinal, message) in list(item, "messages")?.iter().enumerate() {
                let id = field(message, "id")?;
                // Historical displays retain immutable, searchable versions.
                // A foreign archive never grants an instruction or tool call
                // authority in a newly started conversation.
                self.db.execute(
                    "INSERT INTO zeek_session_messages(session_id,ordinal,message_id,
                    frozen_version,context_visible,context_epoch) VALUES(?,?,?,?,0,?)",
                    params![
                        session,
                        ordinal + 1,
                        self.id("msg", id)?,
                        message["version"].as_i64(),
                        links.get(id).ok_or_else(invalid)?
                    ],
                )?;
            }
        }
        Ok(())
    }
}
