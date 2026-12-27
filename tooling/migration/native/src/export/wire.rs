//! Stream signed logical rows and a separately authenticated compressed
//! representation. Duplicate pieces can recur arbitrarily far apart.
use super::{Error, MAX, Result, finish, sha, writer};
use flate2::{Compression, write::ZlibEncoder};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, HashMap},
    fs::File,
    io::{BufWriter, Write},
    path::Path,
};

const INLINE: usize = 4096;
const MIN: usize = 16384;
const MAX_CHUNK: usize = 65536;
const SLOTS: usize = 262_144;
const HEADER: &[u8] = b"ZEEKGR2\n";

pub(super) struct Archive {
    data: BufWriter<File>,
    layout: BufWriter<File>,
    pieces: HashMap<[u8; 32], u64>,
    unique: u64,
    expanded: u64,
    size: u64,
    counts: BTreeMap<String, u64>,
    logical: Sha256,
    physical: Sha256,
    index: Sha256,
}

impl Archive {
    pub fn new(dir: &Path) -> Result<Self> {
        let mut data = writer(&dir.join("checkpoints.blocks"))?;
        data.write_all(HEADER)?;
        Ok(Self {
            data,
            layout: writer(&dir.join("checkpoints.ndjson"))?,
            pieces: HashMap::new(),
            unique: 0,
            expanded: 0,
            size: HEADER.len() as u64,
            counts: BTreeMap::new(),
            logical: Sha256::new(),
            physical: Sha256::new().chain_update(HEADER),
            index: Sha256::new(),
        })
    }

    fn piece(&mut self, bytes: &[u8]) -> Result<u64> {
        let hash: [u8; 32] = Sha256::digest(bytes).into();
        if let Some(&id) = self.pieces.get(&hash) {
            return Ok(id);
        }
        let mut encoder = ZlibEncoder::new(Vec::new(), Compression::new(3));
        encoder.write_all(bytes)?;
        let compressed = encoder.finish()?;
        let stored = if compressed.len() < bytes.len() {
            compressed.as_slice()
        } else {
            bytes
        };
        for data in [
            &(bytes.len() as u32).to_le_bytes()[..],
            &(stored.len() as u32).to_le_bytes(),
            &hash,
            stored,
        ] {
            self.data.write_all(data)?;
            self.physical.update(data);
            self.size += data.len() as u64;
        }
        self.unique += 1;
        if self.pieces.len() >= SLOTS {
            self.pieces.clear();
        }
        self.pieces.insert(hash, self.unique);
        Ok(self.unique)
    }
    fn frame(&mut self, bytes: &[u8]) -> Result<Vec<u8>> {
        let mut refs = Vec::new();
        let mut start = bytes[..INLINE]
            .windows(2)
            .rposition(|b| b == b"{\"")
            .unwrap_or(0);
        if start != 0 {
            refs.push(self.piece(&bytes[..start])?);
        }
        while start < bytes.len() {
            let hi = bytes.len().min(start + MAX_CHUNK);
            let lo = hi.min(start + MIN);
            let range = &bytes[lo..hi];
            let offset = range.windows(2).position(|p| p == b"{\"").or_else(|| {
                (hi < bytes.len())
                    .then(|| range.windows(2).position(|p| p == b"\\n"))
                    .flatten()
            });
            let end = offset.map_or(hi, |pos| pos + lo);
            refs.push(self.piece(&bytes[start..end])?);
            start = end;
        }
        let mut value =
            serde_json::to_vec(&json!({"$blocks":refs,"length":bytes.len(),"sha256":sha(bytes)}))?;
        value.push(b'\n');
        Ok(value)
    }

    pub fn append(&mut self, mut row: Value) -> Result<()> {
        row.sort_all_objects();
        let kind = row["category"]
            .as_str()
            .or_else(|| row["kind"].as_str())
            .ok_or(Error::Identity)?;
        let mut bytes = serde_json::to_vec(&row)?;
        bytes.push(b'\n');
        if bytes.len() > MAX {
            return Err(Error::Payload);
        }
        *self.counts.entry(kind.to_owned()).or_default() += 1;
        self.expanded += bytes.len() as u64;
        self.logical.update(&bytes);
        let frame = if matches!(kind, "checkpoint" | "write") && bytes.len() > INLINE {
            self.frame(&bytes)?
        } else {
            bytes
        };
        self.layout.write_all(&frame)?;
        self.index.update(&frame);
        Ok(())
    }
    pub fn close(self, source: &str) -> Result<(Value, Value)> {
        finish(self.data)?;
        finish(self.layout)?;
        Ok((
            json!({
                "format":zeekagent_history::FORMAT,
                "revision":"current-26",
                "framework":super::layout::versions(),
                "source_sha256":source,
                "archive_sha256":hex::encode(self.logical.finalize()),
                "counts":self.counts
            }),
            json!({
                "codec":"zeek.graph.zlib.v1","expanded_bytes":self.expanded,"blocks":self.unique,
                "bytes":self.size,"sha256":hex::encode(self.physical.finalize()),
                "layout_sha256":hex::encode(self.index.finalize())
            }),
        ))
    }
}
