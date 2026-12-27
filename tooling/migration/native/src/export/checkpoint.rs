//! Reconstruct the exact bytes from the chunk index before decoding them.
//! A compressed stream must terminate at the declared boundary.
use super::{Error::Payload, MAX, Result, pack};
use base64::{Engine, engine::general_purpose::STANDARD};
use flate2::{Decompress, FlushDecompress, Status};
use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};

const CHUNK: usize = 256 * 1024;
const SELECT: &str = "SELECT c.digest,c.size,c.codec,c.content FROM zeek_checkpoint_chunks c
    JOIN zeek_checkpoint_parts p ON p.chunk=c.digest WHERE p.payload=?";

fn digest(kind: &str, data: &[u8]) -> [u8; 32] {
    Sha256::new()
        .chain_update(kind)
        .chain_update([0])
        .chain_update(data)
        .finalize()
        .into()
}

fn hydrate(db: &Connection, reference: &[u8]) -> Result<(String, Vec<u8>)> {
    if reference.len() != 32 {
        return Err(Payload);
    }
    let mut manifest =
        db.prepare_cached("SELECT manifest FROM zeek_checkpoint_payloads WHERE digest=?")?;
    let doc = manifest.query_row([reference], |r| r.get::<_, Vec<u8>>(0))?;
    let shape = pack::decode(&doc)?;
    let [kind, size, pieces] = shape.as_array().ok_or(Payload)?.as_slice() else {
        return Err(Payload);
    };
    let kind = kind.as_str().ok_or(Payload)?;
    let length = size
        .as_u64()
        .filter(|&len| len <= MAX as u64)
        .ok_or(Payload)? as usize;
    let pieces = pieces.as_array().ok_or(Payload)?;
    if pieces.len() > length {
        return Err(Payload);
    }
    let order = pieces
        .iter()
        .map(|piece| -> Result<[u8; 32]> {
            if piece["$zeek.legacy"] != "Bytes" {
                return Err(Payload);
            }
            STANDARD
                .decode(piece["data"].as_str().ok_or(Payload)?)
                .map_err(|_| Payload)?
                .try_into()
                .map_err(|_| Payload)
        })
        .collect::<Result<Vec<_>>>()?;
    let mut required: HashSet<_> = order.iter().copied().collect();
    let mut chunks = HashMap::new();
    let mut query = db.prepare_cached(SELECT)?;
    let mut rows = query.query([reference])?;
    let mut left = length;
    while let Some(piece) = rows.next()? {
        let hash: [u8; 32] = piece.get(0)?;
        let n: usize = piece.get(1)?;
        let scheme: String = piece.get(2)?;
        let data = piece.get_ref(3)?.as_blob().map_err(|_| Payload)?;
        if !(1..=CHUNK).contains(&n) || data.len() > CHUNK || !required.remove(&hash) {
            return Err(Payload);
        }
        left = left.checked_sub(n).ok_or(Payload)?;
        let decoded = match scheme.as_str() {
            "raw" if data.len() == n => data.to_vec(),
            "zlib" => {
                let mut reader = Decompress::new(true);
                let mut bytes = vec![0; n + 1];
                if reader
                    .decompress(data, &mut bytes, FlushDecompress::Finish)
                    .map_err(|_| Payload)?
                    != Status::StreamEnd
                    || reader.total_in() != data.len() as u64
                    || reader.total_out() != n as u64
                {
                    return Err(Payload);
                }
                bytes.truncate(n);
                bytes
            }
            _ => return Err(Payload),
        };
        if Sha256::digest(&decoded)[..] != hash {
            return Err(Payload);
        }
        chunks.insert(hash, decoded);
    }
    if !required.is_empty() {
        return Err(Payload);
    }
    let mut bytes = Vec::with_capacity(length);
    for id in order {
        let piece = chunks.get(&id).ok_or(Payload)?;
        if bytes.len() + piece.len() > length {
            return Err(Payload);
        }
        bytes.extend_from_slice(piece);
    }
    if bytes.len() != length || digest(kind, &bytes) != reference {
        return Err(Payload);
    }
    Ok((kind.to_owned(), bytes))
}

pub(super) fn decode(db: &Connection, kind: &str, raw: &[u8]) -> Result<Value> {
    let storage;
    let (kind, raw) = if kind == "zeek-checkpoint/1" {
        storage = hydrate(db, raw)?;
        (storage.0.as_str(), storage.1.as_slice())
    } else {
        (kind, raw)
    };
    if raw.len() > MAX {
        return Err(Payload);
    }
    let value = match kind {
        "msgpack" => pack::decode(raw)?,
        "null" if raw.is_empty() => Value::Null,
        "bytes" | "bytearray" => pack::bytes(raw),
        _ => return Err(Payload),
    };
    Ok(json!({"encoding":kind,"source_digest":hex::encode(digest(kind,raw)),"value":value}))
}
