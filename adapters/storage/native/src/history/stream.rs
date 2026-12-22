//! Streaming, restartable ingestion. Each committed chunk is private until
//! the complete stream and its independently supplied manifest agree.
use std::io::{BufRead, BufReader, Read};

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

pub(super) fn ingest(db: &mut Connection, package: &Package) -> Result<()> {
    let path = "entities.ndjson";
    let expected = package.manifest.entities.sha256.as_str();
    let mut stream = BufReader::new(package.stream(path)?);
    let mut digest = Sha256::new();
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
            digest.update(&line);
            let value = parse(std::str::from_utf8(&line).map_err(|_| invalid())?)?;
            entity(&tx, &line, &value)?;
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
    super::graph::verify(db, manifest)
}
