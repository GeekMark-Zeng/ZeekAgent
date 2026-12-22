//! Data-only checkpoint transport. Independent bounded frames make damage
//! local and retries idempotent. A signed layout binds physical bytes; the
//! existing graph manifest still authenticates the exact decoded records.
use super::{Error, MAX_ROW, Result, record::valid_hash};
use flate2::{Decompress, FlushDecompress, Status};
use rusqlite::{Connection, params};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{
    borrow::Cow,
    collections::{HashMap, VecDeque},
    io::{BufReader, Read},
};

const MAGIC: &[u8; 8] = b"ZEEKGR2\n";
const MAX_CHUNK: usize = 65536;
const MAX_REFS: usize = MAX_ROW as usize / 16384 + 2;
const CACHE_BYTES: usize = 32 * 1024 * 1024;
const BATCH_BYTES: usize = 8 * 1024 * 1024;
const REF_PREFIX: &[u8] = b"{\"$blocks\":";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Layout {
    codec: String,
    pub expanded_bytes: u64,
    pub blocks: u64,
    pub bytes: u64,
    pub sha256: String,
    pub layout_sha256: String,
}

impl Layout {
    pub fn validate(&self) -> Result<()> {
        let Some(size) = self.bytes.checked_sub(MAGIC.len() as u64) else {
            return Err(Error::Format);
        };
        if self.codec != "zeek.graph.zlib.v1"
            || !valid_hash(&self.sha256)
            || !valid_hash(&self.layout_sha256)
            || self.blocks > size / 41
            || size
                > self
                    .blocks
                    .checked_mul((MAX_CHUNK + 40) as u64)
                    .ok_or(Error::Format)?
            || self.expanded_bytes < self.blocks
            || self.expanded_bytes > i64::MAX as u64
        {
            return Err(Error::Format);
        }
        Ok(())
    }
}

/// Verify a single data-only frame. The compressed stream must be fully
/// consumed and the authenticated output is capped at 64 KiB.
pub fn decode(size: usize, stored: &[u8], expected: &[u8]) -> Result<Vec<u8>> {
    if !(1..=MAX_CHUNK).contains(&size)
        || stored.is_empty()
        || stored.len() > size
        || expected.len() != 32
    {
        return Err(Error::Format);
    }
    let raw = if size == stored.len() {
        stored.to_vec()
    } else {
        let mut decoder = Decompress::new(true);
        let mut raw = vec![0; size + 1];
        let status = decoder
            .decompress(stored, &mut raw, FlushDecompress::Finish)
            .map_err(|_| Error::Integrity)?;
        if status != Status::StreamEnd
            || decoder.total_in() != stored.len() as u64
            || decoder.total_out() != size as u64
        {
            return Err(Error::Integrity);
        }
        raw.truncate(size);
        raw
    };
    if Sha256::digest(&raw).as_slice() != expected {
        return Err(Error::Integrity);
    }
    Ok(raw)
}

/// Process one independently bounded batch at a time. The destination
/// remains inactive until every frame, reference, graph row and parent is
/// authenticated. A duplicate ordinal must have exactly the original bytes.
pub fn ingest(db: &mut Connection, source: impl Read, layout: &Layout) -> Result<()> {
    layout.validate()?;
    let mut file = BufReader::new(source);
    let mut magic = [0; 8];
    file.read_exact(&mut magic)?;
    if &magic != MAGIC {
        return Err(Error::Format);
    }
    let mut digest = Sha256::new();
    digest.update(magic);
    let mut ordinal = 0u64;
    let mut remaining = layout.bytes - 8;
    let mut buf = vec![0; MAX_CHUNK];
    while ordinal < layout.blocks {
        let tx = db.transaction()?;
        let mut n = 0;
        {
            let mut put=tx.prepare_cached(
                "INSERT INTO zeek_history_chunks(ordinal,byte_length,digest,stored) VALUES(?1,?2,?3,?4)
                 ON CONFLICT(ordinal) DO NOTHING"
            )?;
            let mut same=tx.prepare_cached(
                "SELECT 1 FROM zeek_history_chunks WHERE ordinal=? AND byte_length=? AND digest=? AND stored=?"
            )?;
            while n < BATCH_BYTES && ordinal < layout.blocks {
                let mut header = [0u8; 40];
                file.read_exact(&mut header)?;
                digest.update(header);
                let raw = u32::from_le_bytes(header[0..4].try_into().map_err(|_| Error::Format)?)
                    as usize;
                let size = u32::from_le_bytes(header[4..8].try_into().map_err(|_| Error::Format)?)
                    as usize;
                let hash = &header[8..];
                remaining = remaining
                    .checked_sub(40 + size as u64)
                    .ok_or(Error::Format)?;
                let data = buf.get_mut(..size).ok_or(Error::Format)?;
                file.read_exact(data)?;
                decode(raw, data, hash)?;
                digest.update(&*data);
                ordinal += 1;
                n += size + 40;
                if put.execute(params![ordinal, raw, hash, &*data])? == 0
                    && !same.exists(params![ordinal, raw, hash, &*data])?
                {
                    return Err(Error::Integrity);
                }
            }
        }
        tx.commit()?;
    }
    if remaining != 0
        || file.read(&mut [0])? != 0
        || hex::encode(digest.finalize()) != layout.sha256
    {
        return Err(Error::Integrity);
    }
    Ok(())
}

/// The bound physical stream includes the magic, length fields and order.
/// A recheck need not decompress a block once per referencing checkpoint.
pub fn verify(db: &Connection, layout: Option<&Layout>) -> Result<()> {
    let Some(expected) = layout else {
        if db
            .prepare_cached("SELECT 1 FROM zeek_history_chunks")?
            .exists([])?
        {
            return Err(Error::Integrity);
        }
        return Ok(());
    };
    expected.validate()?;
    let mut digest = Sha256::new();
    digest.update(MAGIC);
    let mut remaining = expected.bytes - 8;
    let mut count = 0;
    let mut statement = db.prepare_cached(
        "SELECT ordinal,byte_length,digest,stored FROM zeek_history_chunks ORDER BY ordinal",
    )?;
    let mut rows = statement.query([])?;
    while let Some(row) = rows.next()? {
        count += 1;
        let length = row.get::<_, u32>(1)?;
        let hash = row.get_ref(2)?.as_blob().map_err(|_| Error::Format)?;
        let content = row.get_ref(3)?.as_blob().map_err(|_| Error::Format)?;
        if row.get::<_, u64>(0)? != count
            || hash.len() != 32
            || length as usize > MAX_CHUNK
            || content.is_empty()
            || content.len() > length as usize
        {
            return Err(Error::Integrity);
        }
        remaining = remaining
            .checked_sub(40 + content.len() as u64)
            .ok_or(Error::Integrity)?;
        digest.update(length.to_le_bytes());
        digest.update((content.len() as u32).to_le_bytes());
        digest.update(hash);
        digest.update(content);
    }
    if count != expected.blocks
        || remaining != 0
        || hex::encode(digest.finalize()) != expected.sha256
    {
        return Err(Error::Integrity);
    }
    Ok(())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Frame {
    #[serde(rename = "$blocks")]
    pieces: Vec<u64>,
    length: usize,
    sha256: String,
}

#[derive(Default)]
pub struct Cache {
    entries: HashMap<u64, Vec<u8>>,
    order: VecDeque<u64>,
    used: usize,
}

impl Cache {
    fn chunk(&mut self, db: &Connection, id: u64) -> Result<&[u8]> {
        if !self.entries.contains_key(&id) {
            let row:(usize,Vec<u8>,Vec<u8>)=db.prepare_cached(
                "SELECT byte_length,digest,stored FROM zeek_history_chunks WHERE ordinal=?1
                   AND byte_length BETWEEN 1 AND 65536 AND length(digest)=32 AND length(stored) BETWEEN 1 AND 65536"
            )?.query_row([id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?;
            let plain = decode(row.0, &row.2, &row.1)?;
            while self.used + plain.len() > CACHE_BYTES || self.entries.len() >= 8192 {
                let old = self.order.pop_front().ok_or(Error::Integrity)?;
                self.used -= self.entries.remove(&old).ok_or(Error::Integrity)?.len();
            }
            self.used += plain.len();
            self.order.push_back(id);
            self.entries.insert(id, plain);
        }
        self.entries
            .get(&id)
            .map(Vec::as_slice)
            .ok_or(Error::Integrity)
    }

    pub fn expand<'a>(&mut self, db: &Connection, line: &'a [u8]) -> Result<Cow<'a, [u8]>> {
        Ok(self.expand_with_owners(db, line)?.0)
    }

    pub fn expand_with_owners<'a>(
        &mut self,
        db: &Connection,
        line: &'a [u8],
    ) -> Result<(Cow<'a, [u8]>, Vec<u64>)> {
        if !line.ends_with(b"\n") || line.len() as u64 > MAX_ROW {
            return Err(Error::Format);
        }
        if !line.starts_with(REF_PREFIX) {
            return Ok((Cow::Borrowed(line), vec![]));
        }
        if line.len() > MAX_REFS * 22 + 512 {
            return Err(Error::Format);
        }
        let frame: Frame = serde_json::from_slice(line).map_err(|_| Error::Format)?;
        if frame.length as u64 > MAX_ROW
            || frame.length <= 4096
            || frame.pieces.is_empty()
            || frame.pieces.len() > MAX_REFS
            || !valid_hash(&frame.sha256)
        {
            return Err(Error::Format);
        }
        let mut data = Vec::with_capacity(frame.length);
        for &index in &frame.pieces {
            let bytes = self.chunk(db, index)?;
            if bytes.len() > frame.length - data.len() {
                return Err(Error::Integrity);
            }
            data.extend_from_slice(bytes);
        }
        if data.len() != frame.length
            || !data.ends_with(b"\n")
            || hex::encode(Sha256::digest(&data)) != frame.sha256
        {
            return Err(Error::Integrity);
        }
        let mut owners = frame.pieces;
        owners.sort_unstable();
        owners.dedup();
        Ok((Cow::Owned(data), owners))
    }
}
