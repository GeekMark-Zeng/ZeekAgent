//! Preview captures all eligible history under one source fence. Applying it
//! is a separate compare-and-swap which never edits an observed model input.
use super::*;
use crate::{RequestKey, Store, artifacts, configuration, conversations::digest};
use selection::Selection;
use std::sync::Arc;
use zeekagent_context::{estimate, history_message};

const SCOPE: &str = "context-preview-v1";

fn invalid(message: &str) -> Error {
    Error::new(422, "invalid_request", message)
}
fn reused() -> Error {
    Error::new(
        409,
        "idempotency_conflict",
        "This summary request has already been admitted.",
    )
}

struct Frozen {
    selection: Selection,
    sources: Vec<Value>,
    retained: Vec<String>,
    users: Vec<String>,
    before: u64,
    tail: u64,
    text: String,
}

impl Frozen {
    fn capture(db: &Connection, id: &str, version: u64) -> Result<Self> {
        let selection = Selection::capture(db, id, version)?;
        let items = sources::log(db, id, selection.epoch, None)?;
        let mut sources = Vec::new();
        let mut retained = Vec::new();
        let mut users = Vec::new();
        let mut before = 0u64;
        let mut tail = 0u64;
        let mut text = String::from("[");
        for item in items {
            before = before.saturating_add(item.tokens);
            if item.group.is_none() {
                tail = tail.saturating_add(item.tokens);
                retained.push(item.id);
            } else {
                if !sources.is_empty() {
                    text.push(',')
                }
                sources.push(item.source());
                if let Some(request) = item.user {
                    users.push(request)
                }
                text.push_str(&item.quote.to_string());
            }
        }
        if sources.is_empty() {
            return Err(invalid(
                "There is no complete history before the current input.",
            ));
        }
        text.push(']');
        Ok(Self {
            selection,
            sources,
            retained,
            users,
            before,
            tail,
            text,
        })
    }
}

fn identity(key: &RequestKey) -> Result<(String, String)> {
    let [method, path, name, body] = key.recovery_parts();
    Ok((digest(&json!([method, path, name]))?, body))
}

fn previous(db: &Connection, key: &RequestKey) -> Result<Option<Reply>> {
    if let Some(reply) = key.saved(db)? {
        return Ok(Some(reply));
    }
    let (id, body) = identity(key)?;
    let earlier = db
        .prepare_cached(
            "SELECT id,body_digest,status FROM zeek_context_previews WHERE command_digest=?",
        )?
        .query_row([id], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
            ))
        })
        .optional()?;
    if let Some((preview, digest, status)) = earlier {
        if body != digest || status == "failed" {
            return Err(reused());
        }
        if status == "pending"
            && db
                .prepare_cached(
                    "SELECT 1 FROM zeek_context_preview_requests
             WHERE preview_id=? AND receipt_json IS NULL",
                )?
                .exists([preview])?
        {
            return Err(Error::outstanding());
        }
        return Err(reused());
    }
    Ok(None)
}

pub(super) async fn execute(
    store: &Store,
    req: Call,
    key: RequestKey,
    session: String,
) -> Result<Reply> {
    configuration::validate_api("ContextCompression", &req.body)?;
    let version = req.body["expected_context_version"]
        .as_u64()
        .ok_or_else(changed)?;
    if req.version.and_then(|v| u64::try_from(v).ok()) != Some(version) {
        return Err(invalid("If-Match must match expected_context_version."));
    }
    if req.body["action"] == "preview" && req.body.get("preview_id").is_some() {
        return Err(invalid("New previews cannot select an existing preview."));
    }
    let (key, session, workspace, replay) = store
        .read(move |db| {
            conversations::require_session(db, &session, true)?;
            let workspace = db.query_row(
                "SELECT workspace_id FROM zeek_sessions WHERE id=?",
                [&session],
                |r| r.get::<_, Option<String>>(0),
            )?;
            let prior = previous(db, &key)?;
            Ok((key, session, workspace, prior))
        })
        .await?;
    if let Some(reply) = replay {
        return Ok(reply);
    }
    configuration::refresh(store, workspace.as_deref()).await?;
    if req.body["action"] == "apply" {
        return apply(store, req, key, session, version).await;
    }

    let frozen = Arc::new(
        store
            .read(move |db| Frozen::capture(db, &session, version))
            .await?,
    );
    let preview = new_id("compression");
    let id = preview.clone();
    let task = frozen.selection.clone();
    let (key,existing)=store.write(move|db|{
        if let Some(prior)=previous(db,&key)?{return Ok((key,Some(prior)))}
        task.validate(db)?;
        let (command,body)=identity(&key)?;
        db.execute("INSERT INTO zeek_context_previews(id,session_id,context_epoch,context_version,
             command_digest,body_digest,capture_digest,created_at,status) VALUES(?,?,?,?,?,?,?,?,'pending')",
             params![id,task.session,task.epoch,version,command,body,task.digest,req.now])?;
        Ok((key,None))
    }).await?;
    if let Some(reply) = existing {
        return Ok(reply);
    }
    let result = generate(store, frozen, &preview, key).await;
    if result.is_err() {
        // Do not hide an uncertain request, even after a service restart.
        store.write(move|db|{
            db.execute("UPDATE zeek_context_previews SET status='failed' WHERE id=?1 AND status='pending'
                AND NOT EXISTS(SELECT 1 FROM zeek_context_preview_requests
                     WHERE preview_id=?1 AND receipt_json IS NULL)",[preview])?;
            Ok(())
        }).await?;
    }
    result
}

async fn generate(store: &Store, frozen: Arc<Frozen>, id: &str, key: RequestKey) -> Result<Reply> {
    let (doc, usage) = generation::summarize(store, &frozen.selection, id, &frozen.text).await?;
    let check = frozen.clone();
    store
        .read(move |db| {
            sources::verify_bytes(
                db,
                &check.selection.session,
                check.selection.epoch,
                &check.sources,
            )
        })
        .await?;
    let session = &frozen.selection.session;
    let epoch = frozen.selection.epoch;
    let version = frozen.selection.version;
    let artifact = new_id("artifact");
    let mut event = Call::new("compressContext");
    event.epoch = store.epoch().into();
    let bytes = serde_json::to_vec(&json!({"format":"zeek.context-summary/1","document":doc,
        "sources":frozen.sources,"session_id":session,"context_epoch":epoch,"preview_id":id,"kind":"manual"}))?;
    let checksum = format!(
        "sha256:{}",
        hex::encode(<sha2::Sha256 as sha2::Digest>::digest(&bytes))
    );
    let meta = json!({"id":artifact,"version":1,"created_at":event.now,"updated_at":event.now,
        "digest":checksum,"media_type":"application/json","byte_length":bytes.len(),"status":"ready",
        "filename":"summary.json","content_url":format!("/api/v1/artifacts/{artifact}/content"),
        "origin":{"kind":"context","session_id":session,"purpose":"summary","preview_id":id}});
    let record = json!({"artifact_id":artifact,"artifact_digest":checksum,"session_id":session,
        "context_epoch":epoch,"kind":"manual","sources":frozen.sources});
    let body = json!({"id":id,"preview_id":id,"version":1,"context_version":version,"usage":usage,
        "created_at":event.now,"updated_at":event.now,"summary":generation::render(&doc),
        "tokens_before":frozen.before,"tokens_after":frozen.tail.saturating_add(
            estimate(&history_message(&frozen.users,&doc))),
        "expires_at":conversations::expires(&event,frozen.selection.ttl)?,
        "source_message_ids":frozen.sources.iter().map(|v|&v["id"]).collect::<Vec<_>>()});
    let profile = store.directory().to_owned();
    let hold = tokio::task::spawn_blocking(move || {
        let pin = artifacts::blob_guard::Hold::publish(&profile, &checksum)?;
        artifacts::store_blob(&profile, &checksum, &bytes, artifacts::UPLOAD_LIMIT as u64)?;
        Ok::<_, Error>(pin)
    })
    .await
    .map_err(|_| Error::unavailable())??;
    configuration::refresh(store, frozen.selection.workspace.as_deref()).await?;
    let payload = json!({"public":body,"record":record,"retained":frozen.retained});
    let id = id.to_string();
    let capture = frozen.selection.clone();
    let reply=store.write(move|db|{
        capture.validate(db)?;
        provider::verify(db,&capture,&id)?;
        conversations::fresh(&Call::new("checkPreview"),&body)?;
        let token=crate::seal(db,SCOPE,&json!([id,capture.digest,digest(&payload)?]))?;
        let envelope=json!({"payload":payload,"token":token});
        db.execute("INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?)",params![artifact,meta.to_string()])?;
        if db.execute("UPDATE zeek_context_previews SET artifact_id=?,preview_json=?,status='published'
            WHERE id=? AND capture_digest=? AND status='pending'",
             params![artifact,envelope.to_string(),id,capture.digest])?!=1{return Err(changed())}
        let mut pins=db.prepare_cached("INSERT INTO zeek_retention_pins(owner_kind,owner_id,
             target_kind,target_id,reason) VALUES('compression_preview',?,?,?,'Frozen manual summary')")?;
        pins.execute(params![id,"artifact",artifact])?;
        for source in &frozen.sources{
            let key=format!("{}:{}",source["id"].as_str().ok_or_else(changed)?,source["version"]);
            pins.execute(params![id,"message_version",key])?;
        }
        emit(db,&event,"artifact.created",json!({"artifact_id":artifact,"digest":meta["digest"],
            "media_type":meta["media_type"],"byte_length":meta["byte_length"]}),
            json!({"session_id":capture.session}))?;
        let reply=Reply::json(200,json!({"action":"preview","preview":body}));
        key.save(db,&reply)?;
        Ok(reply)
    }).await;
    drop(hold);
    reply
}

struct Stored {
    payload: Value,
    meta: Value,
    capture: String,
    applied: Option<Value>,
}

fn read(db: &Connection, session: &str, id: &str, version: u64) -> Result<Stored> {
    conversations::require_session(db, session, true)?;
    let (raw, capture, artifact, applied): (String, String, String, Option<String>) = db
        .prepare_cached(
            "SELECT preview_json,capture_digest,artifact_id,applied_json FROM zeek_context_previews
           WHERE id=? AND session_id=? AND status IN ('published','applied')",
        )?
        .query_row(params![id, session], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))
        })
        .optional()?
        .ok_or_else(Error::missing)?;
    let stored: Value = serde_json::from_str(&raw)?;
    let payload = &stored["payload"];
    let record = &payload["record"];
    if crate::unseal(db, SCOPE, stored["token"].as_str().ok_or_else(changed)?)
        .map_err(|_| changed())?
        != json!([id, capture, digest(payload)?])
        || record["session_id"] != session
        || record["artifact_id"] != artifact
        || payload["public"]["id"] != id
        || payload["public"]["context_version"] != version
    {
        return Err(changed());
    }
    let meta = summaries::metadata(db, record)?;
    if meta["origin"]["preview_id"] != id {
        return Err(changed());
    }
    Ok(Stored {
        payload: payload.clone(),
        meta,
        capture,
        applied: applied.map(|v| serde_json::from_str(&v)).transpose()?,
    })
}

async fn apply(
    store: &Store,
    mut req: Call,
    key: RequestKey,
    session: String,
    version: u64,
) -> Result<Reply> {
    let id = req.body["preview_id"]
        .as_str()
        .ok_or_else(changed)?
        .to_string();
    let (id, session, preview) = store
        .read(move |db| {
            let captured = read(db, &session, &id, version)?;
            if captured.applied.is_none() {
                let record = &captured.payload["record"];
                sources::verify_bytes(
                    db,
                    &session,
                    record["context_epoch"].as_u64().ok_or_else(changed)?,
                    record["sources"].as_array().ok_or_else(changed)?,
                )?;
            }
            Ok((id, session, captured))
        })
        .await?;
    let profile = store.directory().to_owned();
    let preview = tokio::task::spawn_blocking(move || {
        let document = summaries::read(&profile, &preview.meta, &preview.payload["record"])?;
        if generation::render(&document) != preview.payload["public"]["summary"] {
            return Err(changed());
        }
        Ok::<_, Error>(preview)
    })
    .await
    .map_err(|_| Error::unavailable())??;
    store.write(move|db|{
        if let Some(existing)=previous(db,&key)?{return Ok(existing)}
        let current=read(db,&session,&id,version)?;
        if current.capture!=preview.capture||current.meta!=preview.meta||current.payload!=preview.payload{
            return Err(changed())
        }
        if let Some(applied)=current.applied{
            let reply=Reply::json(200,applied);
            key.save(db,&reply)?;
            return Ok(reply)
        }
        req.now=crate::utc_now();
        let body=&preview.payload["public"];
        conversations::fresh(&req,body)?;
        let selected=Selection::capture(db,&session,version)?;
        if selected.digest!=preview.capture{return Err(changed())}
        provider::verify(db,&selected,&id)?;
        let epoch=selected.epoch;
        let updated:u64=db.query_row("UPDATE zeek_sessions SET version=version+1,updated_at=?,
           context_revision=context_revision+1 WHERE id=? AND context_epoch=? AND context_revision=?
           RETURNING context_revision",params![req.now,session,epoch,version],|r|r.get(0))?;
        db.execute("UPDATE zeek_context_summaries SET active=0 WHERE session_id=? AND context_epoch=?
           AND kind='manual' AND active=1",params![session,epoch])?;
        let record=&preview.payload["record"];
        db.execute("INSERT INTO zeek_context_summaries(artifact_id,session_id,context_epoch,kind,active,
           created_at,snapshot_json) VALUES(?,?,?,'manual',1,?,?)",
           params![record["artifact_id"].as_str(),session,epoch,req.now,record.to_string()])?;
        let mut ids=body["source_message_ids"].as_array().ok_or_else(changed)?.clone();
        ids.extend(preview.payload["retained"].as_array().ok_or_else(changed)?.iter().cloned());
        let input=digest(&json!([record["artifact_digest"],selected.digest]))?;
        let reply=Reply::json(200,json!({"action":"apply","effective_at":if selected.live{"next_model_call"}else{"next_turn"},
          "context":{"id":new_id("projection"),"version":updated,"kind":"projection","session_id":session,
            "created_at":req.now,"updated_at":req.now,"context_epoch":epoch,"message_ids":ids,
            "message_sources":record["sources"],"memory_ids":[],"skill_names":[],"max_input_tokens":null,
            "estimated_input_tokens":body["tokens_after"],"input_digest":input,
            "usage":{"source":"unavailable","estimated":false},
            "diagnostics":[{"code":"manual_compression_applied","severity":"info",
              "message":"This preview is selected for compatible future model inputs.",
              "details":{"artifact_id":record["artifact_id"],"preview_id":id}}]}}));
        if db.execute("UPDATE zeek_context_previews SET status='applied',applied_json=?
            WHERE id=? AND status='published'",params![reply.body.to_string(),id])?!=1{return Err(changed())}
        emit(db,&req,"configuration.changed",json!({"resource_id":session,"resource_kind":"context_compression",
            "version":updated,"config_digest":input}),json!({"session_id":session}))?;
        key.save(db,&reply)?;
        Ok(reply)
    }).await
}
