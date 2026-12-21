//! Streaming, restartable ingestion. Each committed chunk is private until
//! the complete stream and its independently supplied manifest agree.
use std::{
    collections::BTreeMap,
    io::{BufRead, BufReader, Read},
};

use rusqlite::{Connection, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::{
    hash, invalid,
    package::{Manifest, Package},
    parse, text,
};
use crate::Result;

const MAX_LINE: u64 = 64 * 1024 * 1024;
const CHUNK_BYTES: usize = 8 * 1024 * 1024;

fn encoded(table: &str, ordinal: u64, data: &str, digest: &str) -> Result<Vec<u8>> {
    let mut row = json!({"table":table,"ordinal":ordinal,"entity_json":data,"digest":digest});
    row.sort_all_objects();
    let mut line = serde_json::to_vec(&row)?;
    line.push(b'\n');
    Ok(line)
}

fn check_table(table: &str) -> bool {
    (table == "store" || table.starts_with("zeek_"))
        && table.len() < 128
        && table
            .bytes()
            .all(|c| c.is_ascii_lowercase() || c == b'_' || c.is_ascii_digit())
}

fn entity(db: &Connection, line: &[u8], value: &Value) -> Result<()> {
    let table = text(value, "table")?;
    let ordinal = value["ordinal"].as_u64().ok_or_else(invalid)?;
    let data = text(value, "entity_json")?;
    let digest = text(value, "digest")?;
    let entity = parse(data)?;
    if !check_table(table)
        || !entity.is_object()
        || hash(data) != digest
        || encoded(table, ordinal, data, digest)? != line
    {
        return Err(invalid());
    }
    db.prepare_cached(
        "INSERT INTO zeek_history_rows(table_name,ordinal,entity_json,digest) VALUES(?,?,?,?)
         ON CONFLICT(table_name,ordinal) DO NOTHING",
    )?
    .execute(params![table, ordinal, data, digest])?;
    if !table.starts_with("zeek_hyper_") && !table.starts_with("zeek_memory_") {
        let mut owner = db.prepare_cached(
            "INSERT OR IGNORE INTO zeek_history_owners(identity,table_name,ordinal)
             VALUES(?,?,?)",
        )?;
        for key in [
            "session_id",
            "owner_session_id",
            "run_id",
            "job_id",
            "operation_id",
            "task_id",
            "thread_id",
            "message_id",
            "attempt_id",
            "invocation_id",
            "working_copy_id",
            "development_id",
            "process_id",
            "id",
        ] {
            if let Some(identifier) = entity[key].as_str().filter(|v| !v.is_empty()) {
                owner.execute(params![identifier, table, ordinal])?;
            }
        }
    }
    Ok(())
}

fn identity(value: &Value) -> Result<(&str, &str, &str, &str)> {
    let snapshot = &value["snapshot"];
    Ok(match text(value, "kind")? {
        "run" => (
            "run",
            text(snapshot, "session_id")?,
            "",
            text(snapshot, "id")?,
        ),
        "fact" => (
            text(value, "category")?,
            text(snapshot, "run_id")?,
            "",
            text(snapshot, "id")?,
        ),
        kind @ ("write" | "checkpoint") => {
            let key = &value["key"];
            (
                kind,
                text(key, "thread_id")?,
                key["checkpoint_ns"].as_str().ok_or_else(invalid)?,
                text(key, "checkpoint_id")?,
            )
        }
        _ => return Err(invalid()),
    })
}

fn graph(db: &Connection, ordinal: u64, line: &[u8], value: &Value) -> Result<()> {
    let (kind, owner, ns, id) = identity(value)?;
    db.prepare_cached(
        "INSERT INTO zeek_history_graph(ordinal,kind,owner,namespace,resource_id,digest,source)
         VALUES(?,?,?,?,?,?,?) ON CONFLICT(ordinal) DO NOTHING",
    )?
    .execute(params![ordinal, kind, owner, ns, id, hash(line), line])?;
    Ok(())
}

pub(super) fn ingest(db: &mut Connection, package: &Package, checkpoints: bool) -> Result<()> {
    let path = if checkpoints {
        "checkpoints.ndjson"
    } else {
        "entities.ndjson"
    };
    let expected = if checkpoints {
        text(&package.manifest.graph, "archive_sha256")?
    } else {
        &package.manifest.entities.sha256
    };
    let mut stream = BufReader::new(package.stream(path)?);
    let mut digest = Sha256::new();
    let mut n = 0u64;
    let mut line = Vec::new();
    let mut complete = false;
    while !complete {
        let tx = db.transaction()?;
        let mut volume = 0;
        while volume < CHUNK_BYTES {
            line.clear();
            let bytes = (&mut stream)
                .take(MAX_LINE + 1)
                .read_until(b'\n', &mut line)
                .map_err(|_| invalid())?;
            if bytes == 0 {
                complete = true;
                break;
            }
            if bytes as u64 > MAX_LINE || !line.ends_with(b"\n") {
                return Err(invalid());
            }
            volume += bytes;
            n = n.checked_add(1).ok_or_else(invalid)?;
            digest.update(&line);
            let value = parse(std::str::from_utf8(&line).map_err(|_| invalid())?)?;
            if checkpoints {
                graph(&tx, n, &line, &value)?;
            } else {
                entity(&tx, &line, &value)?;
            }
        }
        tx.commit()?;
    }
    if hex::encode(digest.finalize()) != expected {
        return Err(invalid());
    }
    Ok(())
}

fn verify_entities(db: &Connection, manifest: &Manifest) -> Result<()> {
    let mut q=db.prepare_cached(
        "SELECT table_name,ordinal,entity_json,digest FROM zeek_history_rows ORDER BY table_name,ordinal"
    )?;
    let mut rows = q.query([])?;
    let mut counts = manifest.entities.counts.clone();
    if counts.keys().any(|name| !check_table(name)) {
        return Err(invalid());
    }
    for count in counts.values_mut() {
        *count = 0;
    }
    let mut digest = Sha256::new();
    while let Some(row) = rows.next()? {
        let name: String = row.get(0)?;
        let n = counts.get_mut(&name).ok_or_else(invalid)?;
        *n += 1;
        let body: String = row.get(2)?;
        let expected: String = row.get(3)?;
        if *n != row.get::<_, u64>(1)? || hash(&body) != expected {
            return Err(invalid());
        }
        digest.update(encoded(&name, *n, &body, &expected)?);
    }
    if counts != manifest.entities.counts
        || hex::encode(digest.finalize()) != manifest.entities.sha256
    {
        return Err(invalid());
    }
    Ok(())
}

pub(super) fn verify(db: &Connection, manifest: &Manifest) -> Result<()> {
    verify_entities(db, manifest)?;
    let mut q=db.prepare_cached(
        "SELECT ordinal,kind,owner,namespace,resource_id,digest,source FROM zeek_history_graph ORDER BY ordinal"
    )?;
    let mut rows = q.query([])?;
    let mut counts = BTreeMap::<String, u64>::new();
    let mut digest = Sha256::new();
    let mut ordinal = 0;
    while let Some(row) = rows.next()? {
        ordinal += 1;
        let data = row.get_ref(6)?.as_blob().map_err(|_| invalid())?;
        if row.get::<_, u64>(0)? != ordinal || hash(data) != row.get::<_, String>(5)? {
            return Err(invalid());
        }
        let value = parse(std::str::from_utf8(data).map_err(|_| invalid())?)?;
        let (kind, owner, ns, id) = identity(&value)?;
        if kind != row.get::<_, String>(1)?
            || owner != row.get::<_, String>(2)?
            || ns != row.get::<_, String>(3)?
            || id != row.get::<_, String>(4)?
        {
            return Err(invalid());
        }
        *counts.entry(kind.into()).or_default() += 1;
        digest.update(data);
    }
    if manifest.graph["counts"] != json!(counts)
        || hex::encode(digest.finalize()) != text(&manifest.graph, "archive_sha256")?
    {
        return Err(invalid());
    }
    Ok(())
}
