//! Immutable artifact files. Only a metadata commit makes prepared bytes addressable.
pub(crate) mod blob_guard;
mod legacy;
pub(crate) mod process_output;
pub use process_output::PreparedStream;

use std::{
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::{
    Call, Error, Reply, RequestKey, Result, Store,
    effects::{self, Owner},
    emit, new_id,
    profile::plain,
};

pub(crate) const SCHEMA: &str = r#"
CREATE TABLE zeek_artifacts(
    id TEXT PRIMARY KEY, snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_zeek_artifacts_snapshot_id ON zeek_artifacts(json_extract(snapshot_json,'$.origin.snapshot_id'))
    WHERE json_extract(snapshot_json,'$.origin.snapshot_id') IS NOT NULL;
CREATE INDEX ix_zeek_artifacts_digest ON zeek_artifacts(json_extract(snapshot_json,'$.digest'));
CREATE INDEX ix_zeek_artifacts_session ON zeek_artifacts(json_extract(snapshot_json,'$.origin.session_id'));
"#;

pub const UPLOAD_LIMIT: usize = 16 * 1024 * 1024;

pub fn get(conn: &Connection, id: &str) -> Result<Value> {
    let metadata = raw(conn, id)?;
    check_owner(conn, legacy::read_origin(conn, &metadata)?.as_ref(), false)?;
    Ok(metadata)
}

/// A fork may read an exact, frozen attachment even after source retirement.
/// A pin alone cannot authorize content from another session or a later turn.
pub fn get_for_session(conn: &Connection, id: &str, session: &str) -> Result<Value> {
    crate::conversations::require_session(conn, session, false)?;
    let metadata = raw(conn, id)?;
    let origin = legacy::read_origin(conn, &metadata)?;
    let source = origin["session_id"].as_str();
    if source.is_none_or(|owner| owner == session) {
        check_owner(conn, &origin, false)?;
        return Ok(metadata);
    }
    if !conn
        .prepare_cached(
            "SELECT 1 FROM zeek_session_messages l
           JOIN zeek_sessions s ON s.id=l.session_id AND s.parent_session_id=l.inherited_from
           JOIN zeek_message_versions v ON v.message_id=l.message_id AND v.version=l.frozen_version
           JOIN zeek_retention_pins p ON p.owner_kind='session' AND p.owner_id=l.session_id
             AND p.target_kind='artifact' AND p.target_id=?1
           WHERE l.session_id=?2 AND l.inherited_from IS NOT NULL
             AND json_extract(v.snapshot_json,'$.session_id')=?3
             AND EXISTS(SELECT 1 FROM json_each(v.snapshot_json,'$.content_blocks')
                  WHERE json_extract(value,'$.artifact_id')=?1)",
        )?
        .exists(params![id, session, source])?
    {
        return Err(Error::missing());
    }
    Ok(metadata)
}

fn raw(conn: &Connection, id: &str) -> Result<Value> {
    let snapshot = conn
        .query_row(
            "SELECT snapshot_json FROM zeek_artifacts WHERE id=?",
            [id],
            |r| r.get::<_, String>(0),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    let metadata: Value = serde_json::from_str(&snapshot)?;
    if metadata["id"] != id || !metadata["origin"].is_object() {
        return Err(Error::unavailable());
    }
    Ok(metadata)
}

fn check_owner(conn: &Connection, meta: &Value, writable: bool) -> Result<()> {
    if let Some(run) = meta["run_id"].as_str() {
        crate::visible_run(conn, run)?;
        if !conn
            .prepare_cached("SELECT 1 FROM zeek_runs WHERE id=? AND session_id=?")?
            .exists(params![run, meta["session_id"].as_str()])?
        {
            return Err(Error::missing());
        }
    }
    if let Some(job) = meta["job_id"].as_str() {
        crate::visible_job(conn, job)?;
    }
    if let Some(id) = meta["operation_id"].as_str() {
        let operation = effects::get(conn, id)?;
        if operation["run_id"] != meta["run_id"]
            || operation["job_id"] != meta["job_id"]
            || (!meta["generation"].is_null() && operation["generation"] != meta["generation"])
        {
            return Err(Error::missing());
        }
    }
    match meta.get("session_id") {
        None | Some(Value::Null) => Ok(()),
        Some(Value::String(session)) => {
            crate::conversations::require_session(conn, session, writable)
        }
        _ => Err(Error::invalid("Invalid artifact owner.")),
    }
}

fn media_type<'a>(bytes: &[u8], declared: &'a str, purpose: &str) -> Result<&'a str> {
    let generic = matches!(declared, "" | "application/octet-stream");
    let image = if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        Some("image/png")
    } else if bytes.starts_with(b"\xff\xd8\xff") {
        Some("image/jpeg")
    } else if bytes.starts_with(b"GIF87a") || bytes.starts_with(b"GIF89a") {
        Some("image/gif")
    } else if bytes.starts_with(b"RIFF") && bytes.get(8..12) == Some(b"WEBP") {
        Some("image/webp")
    } else {
        None
    };
    if let Some(format) = image {
        if generic || format == declared {
            return Ok(format);
        }
    } else if (generic || declared.starts_with("text/") || declared == "application/json")
        && declared.bytes().all(|b| b.is_ascii_graphic())
        && std::str::from_utf8(bytes).is_ok()
        && !bytes.iter().any(|v| *v < 32 && !b"\t\n\r".contains(v))
    {
        return Ok(if generic { "text/plain" } else { declared });
    }
    if matches!(purpose, "import" | "evidence") {
        return Ok("application/octet-stream");
    }
    Err(Error::new(
        415,
        "unsupported_media_type",
        "Message artifacts require UTF-8 text or a supported image with a matching MIME type.",
    ))
}

fn digest(bytes: &[u8]) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(bytes)))
}

fn filename(name: &str) -> Option<String> {
    let name: String = name
        .rsplit(['/', '\\'])
        .next()?
        .chars()
        .filter(|c| !c.is_ascii_control())
        .collect();
    let name: String = name.trim().chars().take(240).collect();
    if matches!(name.as_str(), "" | "." | "..") {
        None
    } else {
        Some(name)
    }
}

fn blob_name(hash: &str) -> Result<&str> {
    hash.strip_prefix("sha256:")
        .filter(|n| {
            n.len() == 64
                && n.bytes()
                    .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
        })
        .ok_or_else(Error::unavailable)
}

fn blob_path(directory: &Path, hash: &str) -> Result<PathBuf> {
    let name = blob_name(hash)?;
    let root = directory.join("blobs");
    plain(&root, true)?;
    Ok(root.join(name))
}

pub(crate) fn load_blob(
    directory: &Path,
    hash: &str,
    size: u64,
    max_bytes: u64,
) -> Result<Vec<u8>> {
    let file = blob_path(directory, hash)?;
    if size > max_bytes || !plain(&file, false)? {
        return Err(Error::unavailable());
    }
    let handle = File::open(file).map_err(|_| Error::unavailable())?;
    if handle.metadata().map_err(|_| Error::unavailable())?.len() != size {
        return Err(Error::unavailable());
    }
    let mut bytes = Vec::new();
    bytes
        .try_reserve_exact(size.try_into().map_err(|_| Error::unavailable())?)
        .map_err(|_| Error::unavailable())?;
    handle
        .take(size.checked_add(1).ok_or_else(Error::unavailable)?)
        .read_to_end(&mut bytes)
        .map_err(|_| Error::unavailable())?;
    if bytes.len() as u64 != size || digest(&bytes) != hash {
        return Err(Error::unavailable());
    }
    Ok(bytes)
}

pub(crate) fn store_blob(dir: &Path, hash: &str, data: &[u8], max_bytes: u64) -> Result<()> {
    if data.len() as u64 > max_bytes {
        return Err(Error::new(
            413,
            "payload_too_large",
            "The object exceeds its authorized size.",
        ));
    }
    if digest(data) != hash {
        return Err(Error::invalid(
            "The object does not match its declared digest.",
        ));
    }
    let file = blob_path(dir, hash)?;
    let root = file.parent().ok_or_else(Error::unavailable)?;
    if !plain(root, true)? {
        match fs::create_dir(root) {
            Ok(()) => (),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => (),
            Err(_) => return Err(Error::unavailable()),
        }
    }
    if !plain(root, true)? {
        return Err(Error::unavailable());
    }
    if !plain(&file, false)? {
        let mut tmp = tempfile::Builder::new()
            .prefix(".pending-")
            .tempfile_in(root)
            .map_err(|_| Error::unavailable())?;
        tmp.write_all(data)
            .and_then(|_| tmp.as_file().sync_all())
            .map_err(|_| Error::unavailable())?;
        match tmp.persist_noclobber(&file) {
            Ok(_) => (),
            Err(e) if e.error.kind() == std::io::ErrorKind::AlreadyExists => (),
            Err(_) => return Err(Error::unavailable()),
        }
    }
    load_blob(dir, hash, data.len() as u64, max_bytes)?;
    Ok(())
}

pub async fn download(store: &Store, id: String) -> Result<(Value, Vec<u8>)> {
    let initial = id.clone();
    let metadata = store.read(move |db| get(db, &initial)).await?;
    let directory = store.directory().to_owned();
    let (metadata, data) = tokio::task::spawn_blocking(move || {
        let hash = metadata["digest"].as_str().ok_or_else(Error::unavailable)?;
        let size = metadata["byte_length"]
            .as_u64()
            .ok_or_else(Error::unavailable)?;
        let limit = if metadata["origin"]["kind"] == "upload" {
            UPLOAD_LIMIT as u64
        } else {
            size
        };
        let data = load_blob(&directory, hash, size, limit)?;
        Ok::<_, Error>((metadata, data))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    let current = store.read(move |db| get(db, &id)).await?;
    if current != metadata {
        return Err(Error::unavailable());
    }
    Ok((current, data))
}

pub async fn upload(
    store: &Store,
    meta: Value,
    key: &str,
    data: Vec<u8>,
    declared: String,
) -> Result<Reply> {
    if data.len() > UPLOAD_LIMIT {
        return Err(Error::new(
            413,
            "payload_too_large",
            "The artifact is too large.",
        ));
    }
    let folder = store.directory().to_owned();
    let (req,data,folder,hold)=tokio::task::spawn_blocking(move||{
        let purpose=meta.get("purpose").and_then(Value::as_str).unwrap_or("message");
        if !matches!(purpose,"message"|"evidence"|"import") || meta["session_id"]=="" {
            return Err(Error::new(422,"invalid_request","Invalid upload metadata."));
        }
        let mut req=Call::new("uploadArtifact");
        let declared=declared.split(';').next().unwrap_or_default().trim().to_ascii_lowercase();
        req.body=json!({
            "media_type":media_type(&data,&declared,purpose)?, "filename":meta["filename"],
            "purpose":purpose, "session_id":meta["session_id"], "digest":digest(&data),"byte_length":data.len()
        });
        let hold=blob_guard::Hold::publish(&folder,req.body["digest"].as_str().ok_or_else(Error::unavailable)?)?;
        Ok((req,data,folder,hold))
    }).await.map_err(|_|Error::unavailable())??;
    let identity = RequestKey::new("POST", "/api/v1/artifacts", key, &req)?;
    store
        .mutate(
            req,
            identity,
            move |conn, req| {
                check_owner(conn, &req.body, true)?;
                store_blob(
                    &folder,
                    req.body["digest"].as_str().ok_or_else(Error::unavailable)?,
                    &data,
                    UPLOAD_LIMIT as u64,
                )
            },
            move |db, request| {
                let _hold = hold;
                publish(db, request)
            },
        )
        .await
}

fn publish(db: &Connection, req: &Call) -> Result<Reply> {
    let b = &req.body;
    check_owner(db, b, true)?;
    let id = new_id("artifact");
    let location = format!("/api/v1/artifacts/{id}");
    let published = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,"digest":b["digest"],
        "media_type":b["media_type"], "byte_length":b["byte_length"],
        "filename":b["filename"].as_str().and_then(filename),
        "status":"ready","content_url":format!("{location}/content"),
        "origin":{"kind":"upload","purpose":b["purpose"],"session_id":b["session_id"]}
    });
    db.execute(
        "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?)",
        params![id, published.to_string()],
    )?;
    emit(
        db,
        req,
        "artifact.created",
        json!({"artifact_id":id,"digest":b["digest"],
        "media_type":b["media_type"],"byte_length":b["byte_length"]}),
        json!({"session_id":b["session_id"]}),
    )?;
    Ok(Reply::json(201, published).version(1).location(location))
}

/// An opaque, privately prepared output. The public origin is constructed
/// inside the transaction from the matching job or run and operation.
pub struct PreparedOutput {
    _hold: blob_guard::Hold,
    id: String,
    epoch: String,
    owner_key: String,
    token: String,
    operation_id: String,
    digest: String,
    size: u64,
    filename: Option<String>,
    media_type: String,
}

impl PreparedOutput {
    pub fn id(&self) -> &str {
        &self.id
    }
    pub fn digest(&self) -> &str {
        &self.digest
    }
    pub fn byte_length(&self) -> u64 {
        self.size
    }
}

/// Prepare immutable bytes outside the writer. A prepared object does not
/// confer permission to publish, and cannot be submitted over HTTP.
pub fn prepare_output(
    store: &Store,
    owner: Owner<'_>,
    operation_id: &str,
    file_name: &str,
    declared: &str,
    data: &[u8],
    max_bytes: u64,
) -> Result<PreparedOutput> {
    let epoch = match owner {
        Owner::Run(l) => &l.epoch,
        Owner::Job(l) => &l.epoch,
    };
    if store.epoch() != epoch || operation_id.trim().is_empty() || owner.token().is_empty() {
        return Err(Error::invalid("Invalid operation owner."));
    }
    if data.len() as u64 > max_bytes {
        return Err(Error::new(
            413,
            "payload_too_large",
            "The output is too large.",
        ));
    }
    let declared = declared
        .split(';')
        .next()
        .unwrap_or_default()
        .trim()
        .to_ascii_lowercase();
    let kind = media_type(data, &declared, "evidence")?.to_owned();
    let hash = digest(data);
    let hold = blob_guard::Hold::publish(store.directory(), &hash)?;
    store_blob(store.directory(), &hash, data, max_bytes)?;
    Ok(PreparedOutput {
        _hold: hold,
        id: new_id("artifact"),
        epoch: epoch.to_owned(),
        owner_key: owner.key(),
        token: owner.token().to_owned(),
        operation_id: operation_id.to_owned(),
        digest: hash,
        size: data.len() as u64,
        filename: filename(file_name),
        media_type: kind,
    })
}

pub fn attach(
    db: &Connection,
    req: &Call,
    owner: Owner<'_>,
    output: &PreparedOutput,
    mut origin: Value,
) -> Result<Value> {
    owner.validate(db, req, false)?;
    let invalid = || {
        Error::new(
            409,
            "dependency_conflict",
            "The output does not match its operation.",
        )
    };
    if req.epoch != output.epoch || owner.token() != output.token || owner.key() != output.owner_key
    {
        return Err(invalid());
    }
    let op = effects::get(db, &output.operation_id)?;
    if op["run_id"] != json!(owner.run())
        || op["job_id"] != json!(owner.job())
        || op["generation"] != json!(owner.generation())
        || !matches!(
            op["status"].as_str(),
            Some("running" | "succeeded" | "failed")
        )
    {
        return Err(invalid());
    }
    let object = origin.as_object_mut().ok_or_else(invalid)?;
    for (key, actual) in [
        ("session_id", json!(owner.session())),
        ("run_id", json!(owner.run())),
        ("job_id", json!(owner.job())),
        ("generation", json!(owner.generation())),
        ("operation_id", json!(output.operation_id)),
    ] {
        if object.get(key).is_some_and(|v| *v != actual) {
            return Err(invalid());
        }
        object.insert(key.to_owned(), actual);
    }
    object.entry("kind").or_insert(json!("tool"));
    object.entry("purpose").or_insert(json!("evidence"));
    if origin["kind"] == "upload" || !origin["kind"].is_string() {
        return Err(invalid());
    }
    check_owner(db, &origin, true)?;
    let id = &output.id;
    // Claim receipts and output identities are committed together. A
    // completed operation may replay only the original prepared object.
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_operations WHERE id=?1 AND status='running' AND claim_token=?2
         UNION ALL SELECT 1 FROM zeek_artifacts WHERE id=?3 LIMIT 1",
        )?
        .exists(params![output.operation_id, output.token, id])?
    {
        return Err(invalid());
    }
    let published = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,"digest":output.digest,
        "media_type":output.media_type,"byte_length":output.size,"filename":output.filename,
        "status":"ready","content_url":format!("/api/v1/artifacts/{id}/content"),"origin":origin
    });
    if db.execute(
        "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?) ON CONFLICT(id) DO NOTHING",
        params![id, published.to_string()],
    )? == 0
    {
        let previous = get(db, id)?;
        if previous["origin"] != origin
            || previous["digest"] != output.digest
            || previous["byte_length"] != output.size
            || previous["media_type"] != output.media_type
            || previous["filename"] != json!(output.filename)
        {
            return Err(invalid());
        }
        return Ok(previous);
    }
    emit(
        db,
        req,
        "artifact.created",
        json!({
            "artifact_id":id,"digest":output.digest,"media_type":output.media_type,"byte_length":output.size
        }),
        json!({
            "session_id":owner.session(),"job_id":owner.job(),"run_id":owner.run(),"generation":owner.generation()
        }),
    )?;
    Ok(published)
}
