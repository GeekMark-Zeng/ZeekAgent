//! One bounded ingest pass verifies the original graph and persists the
//! already authenticated storage frames. A later review checks the signed
//! layout, all frames and all relational links without inflating the same
//! conversation hundreds of times or allocating a second graph database.
use super::{
    file_digest, hash, invalid,
    package::{Manifest, Package},
    parse, retention, stage, text,
};
use crate::Result;
use rusqlite::{Connection, params};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    io::{BufRead, BufReader, Read},
};
use zeekagent_history::{
    blocks::{self, Cache},
    retained::{Row, Validator},
};

const MAX_ROW: u64 = 64 * 1024 * 1024;
const TRANSACTION_BYTES: usize = 8 * 1024 * 1024;
const TRANSACTION_INFLATED: usize = 128 * 1024 * 1024;

fn write(
    db: &Connection,
    ordinal: u64,
    row: &Row,
    digest: &str,
    line: &[u8],
    owners: &[u64],
) -> Result<()> {
    let values = params![
        ordinal,
        row.kind,
        row.owner,
        row.namespace,
        row.id,
        row.parent,
        row.task,
        row.slot,
        row.full_state,
        digest,
        line
    ];
    let fresh=db.prepare_cached(
        "INSERT INTO zeek_history_graph(ordinal,kind,owner,namespace,resource_id,parent_id,task_id,slot,
            full_state,digest,source) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ordinal) DO NOTHING"
    )?.execute(values)?==1;
    if fresh && !owners.is_empty() {
        db.prepare_cached(
            "INSERT INTO zeek_history_chunk_references(record,chunk) SELECT ?,value FROM json_each(?)"
        )?.execute(params![ordinal,serde_json::to_string(owners)?])?;
    }
    if !fresh {
        let mut q = db.prepare_cached(
            "SELECT chunk FROM zeek_history_chunk_references WHERE record=? ORDER BY chunk",
        )?;
        let previous = q
            .query_map([ordinal], |r| r.get(0))?
            .collect::<rusqlite::Result<Vec<u64>>>()?;
        if previous != owners {
            return Err(invalid());
        }
        if !db.prepare_cached(
            "SELECT 1 FROM zeek_history_graph WHERE ordinal=? AND kind=? AND owner=? AND namespace=?
            AND resource_id=? AND parent_id IS ? AND task_id=? AND slot=? AND full_state=? AND digest=? AND source=?"
        )?.exists(values)?{
            return Err(invalid());
        }
        let mut q=db.prepare_cached(
            "SELECT namespace,resource_id FROM zeek_history_dependencies WHERE ordinal=? ORDER BY namespace"
        )?;
        let retained = q
            .query_map([ordinal], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<rusqlite::Result<Vec<(String, String)>>>()?;
        if retained != row.dependencies {
            return Err(invalid());
        }
    } else if !row.dependencies.is_empty() {
        let mut put = db.prepare_cached(
            "INSERT INTO zeek_history_dependencies(ordinal,namespace,resource_id) VALUES(?,?,?)",
        )?;
        for (namespace, parent) in &row.dependencies {
            put.execute(params![ordinal, namespace, parent])?;
        }
    }
    Ok(())
}

fn layout_hash(manifest: &Manifest) -> Result<&str> {
    match &manifest.graph_storage {
        Some(layout) => Ok(&layout.layout_sha256),
        None => text(&manifest.graph, "archive_sha256"),
    }
}

pub(super) fn confirm_files(package: &Package) -> Result<()> {
    let (_, layout) = file_digest(package.stream("checkpoints.ndjson")?)?;
    if layout != layout_hash(&package.manifest)? {
        return Err(invalid());
    }
    if let Some(meta) = &package.manifest.graph_storage {
        let (size, hash) = file_digest(package.stream("checkpoints.blocks")?)?;
        if size != meta.bytes || hash != meta.sha256 {
            return Err(invalid());
        }
    }
    Ok(())
}

pub(super) fn ingest(db: &mut Connection, package: &Package) -> Result<()> {
    let manifest = &package.manifest;
    let mut validator =
        Validator::new(serde_json::from_value(manifest.graph.clone())?).map_err(|_| invalid())?;
    let packed = manifest.graph_storage.as_ref();
    if let Some(storage) = packed {
        let source = package.stream("checkpoints.blocks")?;
        if source.metadata().map_err(|_| invalid())?.len() != storage.bytes {
            return Err(invalid());
        }
        blocks::ingest(db, source, storage).map_err(|_| stage("graph_block")(invalid()))?;
    }
    let mut file = BufReader::new(package.stream("checkpoints.ndjson")?);
    let mut ordinal = 0u64;
    let mut total = 0u64;
    let mut line = Vec::new();
    let mut digest = Sha256::new();
    let mut cache = Cache::default();
    let mut done = false;
    while !done {
        let tx = db.transaction()?;
        let mut physical = 0usize;
        let mut expanded = 0usize;
        while physical < TRANSACTION_BYTES && expanded < TRANSACTION_INFLATED {
            line.clear();
            let n = file
                .by_ref()
                .take(MAX_ROW + 1)
                .read_until(b'\n', &mut line)
                .map_err(|_| invalid())?;
            if n == 0 {
                done = true;
                break;
            }
            if n as u64 > MAX_ROW || !line.ends_with(b"\n") {
                return Err(invalid());
            }
            ordinal += 1;
            digest.update(&line);
            let (data, owners) = cache
                .expand_with_owners(&tx, &line)
                .map_err(|_| stage("graph_block")(invalid()))?;
            total = total.checked_add(data.len() as u64).ok_or_else(invalid)?;
            if packed.is_some_and(|meta| total > meta.expanded_bytes) {
                return Err(invalid());
            }
            let value = parse(std::str::from_utf8(&data).map_err(|_| invalid())?)?;
            let row = validator
                .append(&data, value)
                .map_err(|_| stage("graph_record")(invalid()))?;
            if matches!(data, std::borrow::Cow::Owned(_))
                && (packed.is_none() || !matches!(row.kind.as_str(), "checkpoint" | "write"))
            {
                return Err(invalid());
            }
            write(&tx, ordinal, &row, &hash(&data), &line, &owners)
                .map_err(stage("graph_record"))?;
            physical += n;
            expanded += data.len();
        }
        tx.commit()?;
    }
    if packed.is_some_and(|meta| meta.expanded_bytes != total)
        || hex::encode(digest.finalize()) != layout_hash(manifest)?
    {
        return Err(stage("graph_digest")(invalid()));
    }
    validator
        .finish()
        .map_err(|_| stage("graph_digest")(invalid()))?;
    if db
        .prepare_cached("SELECT 1 FROM zeek_history_graph WHERE ordinal>?")?
        .exists([ordinal])?
    {
        return Err(invalid());
    }
    Ok(())
}

pub(super) fn verify(db: &Connection, manifest: &Manifest) -> Result<()> {
    blocks::verify(db, manifest.graph_storage.as_ref())
        .map_err(|_| stage("graph_block")(invalid()))?;
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_history_chunks c
        WHERE NOT EXISTS(SELECT 1 FROM zeek_history_chunk_references r WHERE r.chunk=c.ordinal)",
        )?
        .exists([])?
    {
        return Err(stage("graph_block")(invalid()));
    }
    let mut q =
        db.prepare_cached("SELECT ordinal,kind,source FROM zeek_history_graph ORDER BY ordinal")?;
    let mut rows = q.query([])?;
    let mut counts = BTreeMap::<String, u64>::new();
    let mut digest = Sha256::new();
    let mut ordinal = 0u64;
    while let Some(row) = rows.next()? {
        ordinal += 1;
        let data = row.get_ref(2)?.as_blob().map_err(|_| invalid())?;
        if data.len() as u64 > MAX_ROW || row.get::<_, u64>(0)? != ordinal {
            return Err(invalid());
        }
        *counts.entry(row.get(1)?).or_default() += 1;
        digest.update(data);
    }
    if manifest.graph["counts"] != serde_json::json!(counts)
        || hex::encode(digest.finalize()) != layout_hash(manifest)?
    {
        return Err(stage("graph_digest")(invalid()));
    }
    retention::verify(db)
}
