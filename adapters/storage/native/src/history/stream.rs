//! Streaming, restartable ingestion. Each committed chunk is private until
//! the complete stream and its independently supplied manifest agree.
use std::io::{BufRead, BufReader, Read};

use rusqlite::{Connection, params};
use serde::Serialize;
use serde_json::Value;
use sha2::{Digest, Sha256};

use super::{
    fragments, hash, invalid,
    package::{Manifest, Package},
    parse, text,
};
use crate::Result;

const MAX_LINE: u64 = 64 * 1024 * 1024;
const CHUNK_BYTES: usize = 8 * 1024 * 1024;

// Field order, escaping and the trailing LF are part of the transfer format.
// Borrow the row and reuse one buffer even for millions of tiny stream fragments.
#[derive(Serialize)]
struct Entity<'a> {
    digest: &'a str,
    entity_json: &'a str,
    ordinal: u64,
    table: &'a str,
}

#[derive(Default)]
struct CanonicalLine(Vec<u8>);

impl CanonicalLine {
    fn encode(&mut self, table: &str, ordinal: u64, data: &str, digest: &str) -> Result<&[u8]> {
        if self.0.capacity() > CHUNK_BYTES {
            self.0 = Vec::new();
        } else {
            self.0.clear();
        }
        let row = Entity {
            digest,
            entity_json: data,
            ordinal,
            table,
        };
        serde_json::to_writer(&mut self.0, &row)?;
        self.0.push(b'\n');
        Ok(&self.0)
    }
}

fn check_table(table: &str) -> bool {
    (table == "store" || table.starts_with("zeek_"))
        && table.len() < 128
        && table
            .bytes()
            .all(|c| c.is_ascii_lowercase() || c == b'_' || c.is_ascii_digit())
}

fn entity(
    db: &Connection,
    line: &[u8],
    value: &Value,
    streams: &mut fragments::Buffer,
    canonical: &mut CanonicalLine,
) -> Result<()> {
    let table = text(value, "table")?;
    let ordinal = value["ordinal"].as_u64().ok_or_else(invalid)?;
    let data = text(value, "entity_json")?;
    let digest = text(value, "digest")?;
    let entity = parse(data)?;
    if !check_table(table)
        || !entity.is_object()
        || hash(data) != digest
        || canonical.encode(table, ordinal, data, digest)? != line
    {
        return Err(invalid());
    }
    if table == fragments::TABLE {
        return streams.append(db, ordinal, &entity, data);
    }
    let fresh = db
        .prepare_cached(
            "INSERT INTO zeek_history_rows(table_name,ordinal,entity_json,digest) VALUES(?,?,?,?)
         ON CONFLICT(table_name,ordinal) DO NOTHING",
        )?
        .execute(params![table, ordinal, data, digest])?
        == 1;
    let keys: &[&str] = if table.starts_with("zeek_hyper_") || table.starts_with("zeek_memory_") {
        &[]
    } else {
        &[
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
        ]
    };
    let labels = keys
        .iter()
        .filter_map(|&key| entity[key].as_str().filter(|s| !s.is_empty()));
    if !fresh {
        // A row and its complete ownership index commit together. Silently
        // appending a missing owner on retry could hide a partial overwrite.
        let mut expected: Vec<_> = labels.collect();
        expected.sort_unstable();
        expected.dedup();
        let mut q = db.prepare_cached(
            "SELECT identity FROM zeek_history_owners WHERE table_name=? AND ordinal=? ORDER BY identity",
        )?;
        let mut rows = q.query(params![table, ordinal])?;
        for id in expected {
            let row = rows
                .next()?
                .ok_or_else(|| super::stage("loading_ownership")(invalid()))?;
            if row.get_ref(0)?.as_str().map_err(|_| invalid())? != id {
                return Err(super::stage("loading_ownership")(invalid()));
            }
        }
        if rows.next()?.is_some() {
            return Err(super::stage("loading_ownership")(invalid()));
        }
        return Ok(());
    }
    if !keys.is_empty() {
        let mut owner = db.prepare_cached(
            "INSERT OR IGNORE INTO zeek_history_owners(identity,table_name,ordinal) VALUES(?,?,?)",
        )?;
        for identifier in labels {
            owner.execute(params![identifier, table, ordinal])?;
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
    let mut streams = fragments::Buffer::default();
    let mut canonical = CanonicalLine::default();
    let mut next_fragment = 1u64;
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
            if value["table"] == fragments::TABLE {
                if value["ordinal"] != next_fragment {
                    return Err(invalid());
                }
                next_fragment = next_fragment.checked_add(1).ok_or_else(invalid)?;
            }
            entity(&tx, &line, &value, &mut streams, &mut canonical)?;
        }
        streams.flush(&tx)?;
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
    let mut canonical = CanonicalLine::default();
    // Merge the packed table at its original position in the canonical
    // inventory. Its row digests and the full manifest digest are unchanged.
    let mut packed = Some(|stream: &mut Sha256, line: &mut CanonicalLine| {
        let mut encoded = [0u8; 64];
        fragments::ordered(db, |i, body| {
            hex::encode_to_slice(Sha256::digest(body), &mut encoded).map_err(|_| invalid())?;
            let sha = std::str::from_utf8(&encoded).map_err(|_| invalid())?;
            stream.update(line.encode(fragments::TABLE, i, body, sha)?);
            Ok(())
        })
    });
    while let Some(row) = rows.next()? {
        let name: String = row.get(0)?;
        if name == fragments::TABLE {
            return Err(invalid());
        }
        if name.as_str() > fragments::TABLE
            && let Some(f) = packed.take()
        {
            counts.insert(fragments::TABLE.into(), f(&mut digest, &mut canonical)?);
        }
        let n = counts.get_mut(&name).ok_or_else(invalid)?;
        *n += 1;
        let body = row.get_ref(2)?.as_str().map_err(|_| invalid())?;
        let expected = row.get_ref(3)?.as_str().map_err(|_| invalid())?;
        if *n != row.get::<_, u64>(1)? || hash(body) != expected {
            return Err(invalid());
        }
        digest.update(canonical.encode(&name, *n, body, expected)?);
    }
    if let Some(f) = packed {
        counts.insert(fragments::TABLE.into(), f(&mut digest, &mut canonical)?);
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
