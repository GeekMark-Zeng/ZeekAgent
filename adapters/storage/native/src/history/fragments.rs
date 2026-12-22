//! Archived deltas are immutable idempotency receipts, never fresh worker
//! input. Retain the exact canonical entity lines, including event identity
//! and payload digest. The manifest still covers every row in source order.
use std::{collections::HashSet, io::Write};

use flate2::{Compression, write::ZlibEncoder};
use rusqlite::{Connection, Row, params};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};

use super::{invalid, parse, text};
use crate::Result;

pub(super) const TABLE: &str = "zeek_stream_fragments";
const BLOCK: usize = 65_536;
const MAX_LINE: usize = 64 * 1024 * 1024;
const FIELDS: &str = "first_row,attempt_id,owner_ordinal,row_count,raw_bytes,digest,stored";

#[derive(Default)]
pub(super) struct Buffer {
    source: String,
    first: u64,
    count: u64,
    bytes: Vec<u8>,
}

fn valid_digest(value: &str) -> bool {
    value.strip_prefix("sha256:").is_some_and(|s| {
        s.len() == 64
            && s.bytes()
                .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
    })
}

impl Buffer {
    pub fn append(
        &mut self,
        db: &Connection,
        ordinal: u64,
        entity: &Value,
        body: &str,
    ) -> Result<()> {
        let source = text(entity, "attempt_id")?;
        if entity.as_object().is_none_or(|obj| obj.len() != 3)
            || text(entity, "event_key")?.trim().is_empty()
            || !valid_digest(text(entity, "digest")?)
            || body.contains('\n')
            || body.len() >= MAX_LINE
        {
            return Err(invalid());
        }
        if self.count > 0 {
            if ordinal != self.first.checked_add(self.count).ok_or_else(invalid)? {
                return Err(invalid());
            }
            if self.source != source || self.bytes.len() + body.len() + 1 > BLOCK {
                self.flush(db)?;
            }
        }
        if self.count == 0 {
            self.source.clear();
            self.source.push_str(source);
            self.first = ordinal;
        }
        self.bytes.extend_from_slice(body.as_bytes());
        self.bytes.push(b'\n');
        self.count += 1;
        Ok(())
    }

    pub fn flush(&mut self, db: &Connection) -> Result<()> {
        if self.count == 0 {
            return Ok(());
        }
        // Attempts precede fragments in the independently inventoried stream.
        // Refuse a missing, ambiguous or non-model owner before publishing.
        let mut owner=db.prepare_cached(
            "SELECT r.ordinal FROM zeek_history_owners a JOIN zeek_history_rows r
             ON a.table_name=r.table_name AND a.ordinal=r.ordinal
             WHERE a.identity=?1 AND a.table_name='zeek_attempts' AND json_extract(r.entity_json,'$.id')=?1
               AND json_extract(r.entity_json,'$.kind')='model'"
        )?;
        let mut rows = owner.query([&self.source])?;
        let attempt = rows.next()?.ok_or_else(invalid)?.get::<_, u64>(0)?;
        if rows.next()?.is_some() {
            return Err(invalid());
        }
        let hash = Sha256::digest(&self.bytes);
        let packed = if self.bytes.len() <= BLOCK {
            let mut enc = ZlibEncoder::new(Vec::new(), Compression::fast());
            enc.write_all(&self.bytes).map_err(|_| invalid())?;
            enc.finish().map_err(|_| invalid())?
        } else {
            vec![]
        };
        let stored = if !packed.is_empty() && packed.len() < self.bytes.len() {
            &packed
        } else {
            &self.bytes
        };
        let count=db.prepare_cached(
            "INSERT INTO zeek_history_stream_chunks(first_row,attempt_id,owner_ordinal,row_count,raw_bytes,digest,stored)
               VALUES(?,?,?,?,?,?,?) ON CONFLICT(first_row) DO NOTHING"
        )?.execute(params![self.first,self.source,attempt,self.count,self.bytes.len(),hash.as_slice(),stored])?;
        if count==0 && !db.prepare_cached(
            "SELECT 1 FROM zeek_history_stream_chunks WHERE first_row=? AND attempt_id=? AND owner_ordinal=?
                AND row_count=? AND raw_bytes=? AND digest=?"
        )?.exists(params![self.first,self.source,attempt,self.count,self.bytes.len(),hash.as_slice()])?{
            return Err(invalid());
        }
        self.count = 0;
        if self.bytes.capacity() > BLOCK * 2 {
            self.bytes = vec![]
        } else {
            self.bytes.clear()
        }
        Ok(())
    }
}

struct Batch {
    first: u64,
    owner: String,
    count: u64,
    data: String,
}

impl Batch {
    fn read(row: &Row<'_>) -> Result<Self> {
        let raw: usize = row.get(4)?;
        let expected = row.get_ref(5)?.as_blob().map_err(|_| invalid())?;
        let stored = row.get_ref(6)?.as_blob().map_err(|_| invalid())?;
        let count: u64 = row.get(3)?;
        let bytes = if raw <= BLOCK {
            zeekagent_history::blocks::decode(raw, stored, expected).map_err(|_| invalid())?
        } else {
            // A legal, individually bounded old row can exceed a normal
            // compression block. It is never decompressed or concatenated.
            if raw > MAX_LINE
                || count != 1
                || stored.len() != raw
                || Sha256::digest(stored).as_slice() != expected
            {
                return Err(invalid());
            }
            stored.to_vec()
        };
        let data = String::from_utf8(bytes).map_err(|_| invalid())?;
        if !data.ends_with('\n') || data.contains('\r') || data.lines().count() as u64 != count {
            return Err(invalid());
        }
        Ok(Self {
            first: row.get(0)?,
            owner: row.get(1)?,
            count,
            data,
        })
    }
}

fn batches(
    db: &Connection,
    order: &'static str,
    mut visit: impl FnMut(Batch) -> Result<()>,
) -> Result<()> {
    let mut q = db.prepare_cached(&format!(
        "SELECT {FIELDS} FROM zeek_history_stream_chunks ORDER BY {order}"
    ))?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        visit(Batch::read(row)?)?;
    }
    Ok(())
}

pub(super) fn ordered(
    db: &Connection,
    mut visit: impl FnMut(u64, &str) -> Result<()>,
) -> Result<u64> {
    let mut ordinal = 0u64;
    batches(db, "first_row", |batch| {
        if batch.first != ordinal.checked_add(1).ok_or_else(invalid)? {
            return Err(invalid());
        }
        for line in batch.data.lines() {
            ordinal += 1;
            visit(ordinal, line)?;
        }
        Ok(())
    })?;
    Ok(ordinal)
}

pub(super) fn retained(
    db: &Connection,
    mut project: impl FnMut(Value) -> Result<()>,
) -> Result<()> {
    batches(db, "first_row", |batch| {
        for line in batch.data.lines() {
            let row = parse(line)?;
            if row["attempt_id"] != batch.owner {
                return Err(invalid());
            }
            project(row)?;
        }
        Ok(())
    })
}

pub(super) fn check_probe(db: &Connection, id: &str) -> Result<()> {
    batches(db, "first_row", |batch| {
        if batch.data.contains(id) {
            Err(invalid())
        } else {
            Ok(())
        }
    })
}

// Only the active attempt's event keys are needed. For a very long
// stream move digests (not plaintext or credentials) into an unlinked
// SQLite temporary file. No unbounded in-memory deduplication set.
#[derive(Default)]
struct Keys {
    memory: HashSet<[u8; 32]>,
    overflow: Option<Connection>,
}
impl Keys {
    fn insert(&mut self, key: &str) -> Result<()> {
        let hash: [u8; 32] = Sha256::digest(key.as_bytes()).into();
        if self.overflow.is_none() && self.memory.len() < 32768 {
            return if self.memory.insert(hash) {
                Ok(())
            } else {
                Err(invalid())
            };
        }
        if self.overflow.is_none() {
            let db = Connection::open("")?;
            db.execute_batch("PRAGMA trusted_schema=OFF; CREATE TABLE seen(id BLOB PRIMARY KEY) WITHOUT ROWID; BEGIN")?;
            {
                let mut insert = db.prepare("INSERT INTO seen(id) VALUES(?)")?;
                for value in self.memory.drain() {
                    insert.execute([value.as_slice()])?;
                }
            }
            self.overflow = Some(db);
        }
        if self
            .overflow
            .as_ref()
            .ok_or_else(invalid)?
            .prepare_cached("INSERT OR IGNORE INTO seen(id) VALUES(?)")?
            .execute([hash.as_slice()])?
            != 1
        {
            return Err(invalid());
        }
        Ok(())
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Fragment {
    attempt_id: String,
    event_key: String,
    digest: String,
}

/// Cross-check the compact foreign key against the live projection only
/// after attempts and messages have both been installed by the importer.
pub(super) fn project(db: &Connection, expected: u64) -> Result<()> {
    if db.prepare_cached(
        "SELECT 1 FROM zeek_history_stream_chunks f
         WHERE NOT EXISTS (
            SELECT 1 FROM zeek_history_rows h JOIN zeek_attempts a ON a.id=f.attempt_id
              JOIN zeek_message_streams s ON s.attempt_id=a.id
              JOIN zeek_messages m ON m.id=s.message_id AND m.attempt_id=a.id
                AND m.invocation_id=a.invocation_id AND m.role='assistant'
            WHERE h.table_name='zeek_attempts' AND h.ordinal=f.owner_ordinal
              AND json_extract(h.entity_json,'$.id')=a.id AND a.kind='model'
              AND json_extract(a.snapshot_json,'$.id')=a.id AND json_extract(a.snapshot_json,'$.kind')='model'
              AND json_extract(a.snapshot_json,'$.status')=a.status
         ) LIMIT 1")?.exists([])?{
        return Err(invalid());
    }
    let mut owner = String::new();
    let mut keys = Keys::default();
    let mut total = 0u64;
    batches(db, "attempt_id,first_row", |batch| {
        if owner != batch.owner {
            owner = batch.owner;
            keys = Keys::default();
        }
        total = total.checked_add(batch.count).ok_or_else(invalid)?;
        for line in batch.data.lines() {
            let row: Fragment = serde_json::from_str(line).map_err(|_| invalid())?;
            if row.attempt_id != owner
                || row.event_key.trim().is_empty()
                || !valid_digest(&row.digest)
            {
                return Err(invalid());
            }
            keys.insert(&row.event_key)?;
        }
        Ok(())
    })?;
    if total != expected {
        return Err(invalid());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn replay_keys_survive_the_temporary_file_boundary() {
        let mut keys = Keys::default();
        for n in 0..32_770 {
            keys.insert(&format!("event:{n}")).unwrap();
        }
        assert!(keys.insert("event:0").is_err());
        assert!(keys.insert("event:32769").is_err());
    }
}
