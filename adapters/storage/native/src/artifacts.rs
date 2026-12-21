//! Immutable artifact files. Only a metadata commit makes prepared bytes addressable.

use std::{
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::{Call, Error, Reply, RequestKey, Result, Store, emit, new_id, profile::plain};

pub(crate) const SCHEMA: &str = r#"
CREATE TABLE zeek_artifacts(
    id TEXT PRIMARY KEY, snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_zeek_artifacts_snapshot_id ON zeek_artifacts(json_extract(snapshot_json,'$.origin.snapshot_id'))
    WHERE json_extract(snapshot_json,'$.origin.snapshot_id') IS NOT NULL;
"#;

pub const UPLOAD_LIMIT: usize = 16 * 1024 * 1024;

pub fn get(conn: &Connection, id: &str) -> Result<Value> {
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
    check_owner(conn, &metadata["origin"], false)?;
    Ok(metadata)
}

fn check_owner(conn: &Connection, meta: &Value, writable: bool) -> Result<()> {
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

fn blob_path(directory: &Path, hash: &str) -> Result<PathBuf> {
    let name = hash
        .strip_prefix("sha256:")
        .filter(|n| {
            n.len() == 64
                && n.bytes()
                    .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
        })
        .ok_or_else(Error::unavailable)?;
    let root = directory.join("blobs");
    plain(&root, true)?;
    Ok(root.join(name))
}

fn read_blob(file: &Path, hash: &str, size: u64) -> Result<Vec<u8>> {
    if size > UPLOAD_LIMIT as u64 || !plain(file, false)? {
        return Err(Error::unavailable());
    }
    let handle = File::open(file).map_err(|_| Error::unavailable())?;
    let mut bytes = Vec::with_capacity(size as usize);
    handle
        .take(size + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| Error::unavailable())?;
    if bytes.len() as u64 != size || digest(&bytes) != hash {
        return Err(Error::unavailable());
    }
    Ok(bytes)
}

fn prepare_blob(dir: &Path, hash: &str, data: &[u8]) -> Result<()> {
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
    read_blob(&file, hash, data.len() as u64)?;
    Ok(())
}

pub async fn download(store: &Store, id: String) -> Result<(Value, Vec<u8>)> {
    let initial = id.clone();
    let metadata = store.read(move |db| get(db, &initial)).await?;
    let file = blob_path(
        store.directory(),
        metadata["digest"].as_str().ok_or_else(Error::unavailable)?,
    )?;
    let (metadata, data) = tokio::task::spawn_blocking(move || {
        let hash = metadata["digest"].as_str().ok_or_else(Error::unavailable)?;
        let size = metadata["byte_length"]
            .as_u64()
            .ok_or_else(Error::unavailable)?;
        let data = read_blob(&file, hash, size)?;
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
    let (req,data)=tokio::task::spawn_blocking(move||{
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
        Ok((req,data))
    }).await.map_err(|_|Error::unavailable())??;
    let identity = RequestKey::new("POST", "/api/v1/artifacts", key, &req)?;
    store
        .mutate(
            req,
            identity,
            move |conn, req| {
                check_owner(conn, &req.body, true)?;
                prepare_blob(
                    &folder,
                    req.body["digest"].as_str().ok_or_else(Error::unavailable)?,
                    &data,
                )
            },
            publish,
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
