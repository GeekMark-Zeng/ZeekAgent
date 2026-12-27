//! Import the data-only legacy handoff into a separate recovery database.
//!
//! No executable callbacks, deserialization constructors, credentials, tool executors,
//! network clients or outbound queues are part of this crate.
#![forbid(unsafe_code)]

pub mod blocks;
mod record;
mod resume;
pub mod retained;

use std::collections::BTreeMap;
use std::io::{BufRead, Read};

use record::{Identity, Record};
use rusqlite::{Connection, OptionalExtension, Transaction, TransactionBehavior, params};
use sha2::{Digest, Sha256};
use thiserror::Error;

pub use record::{CheckpointKey, FORMAT, Manifest};
pub use resume::{AnswerStep, Boundary, Pending, Recovery, RetainedEffect, Reviewed, ToolResult};

#[derive(Debug, Error)]
pub enum Error {
    #[error("unsupported or malformed legacy format")]
    Format,
    #[error("unsafe source or destination for checkpoint recovery")]
    Destination,
    #[error("checkpoint transfer failed integrity checks")]
    Integrity,
    #[error("invalid identity, version or relationship")]
    Identity,
    #[error("unsupported or unresolved recovery boundary")]
    Blocked,
    #[error("the continuation has already been consumed")]
    AlreadyApplied,
    #[error("storage error during isolated recovery")]
    Storage(#[from] rusqlite::Error),
    #[error("I/O error in checkpoint transfer")]
    Input(#[from] std::io::Error),
}

pub type Result<T> = std::result::Result<T, Error>;

/// One isolated recovery store per cold source. It cannot attach to a production service DB.
pub struct History {
    db: Connection,
    manifest: Manifest,
    verified_version: i64,
}

const MAX_ROW: u64 = 64 * 1024 * 1024;
const APPLICATION_ID: i64 = 0x5a484331; // ZHC1
const SCHEMA: &str = r#"
CREATE TABLE transfer(manifest TEXT NOT NULL) STRICT;
CREATE TABLE records(
    position INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    parent TEXT,
    task TEXT NOT NULL,
    idx INTEGER NOT NULL,
    source BLOB NOT NULL,
    UNIQUE(kind,owner,namespace,id,task,idx)
) STRICT;
CREATE UNIQUE INDEX unique_resources ON records(kind,id) WHERE kind NOT IN ('checkpoint','write');
CREATE INDEX owner_records ON records(owner,kind);
CREATE TABLE applied(
    run_id TEXT NOT NULL,
    dispatch_id TEXT NOT NULL UNIQUE,
    checkpoint_id TEXT NOT NULL,
    result BLOB NOT NULL,
    PRIMARY KEY(run_id,checkpoint_id)
) STRICT;
"#;

// Match within a thread and namespace. The strict parent ordering checked while
// parsing each row precludes cycles, even if records were exported out of order.
const MISSING_REFERENCE: &str = r#"
SELECT 1 FROM records AS r WHERE
    (r.kind='checkpoint' AND r.parent IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM records AS p WHERE p.kind='checkpoint' AND p.owner=r.owner
        AND p.namespace=r.namespace AND p.id=r.parent))
    OR (r.kind='write' AND NOT EXISTS (
        SELECT 1 FROM records AS p WHERE p.kind='checkpoint' AND p.owner=r.owner
        AND p.namespace=r.namespace AND p.id=r.id))
    OR (r.kind NOT IN ('checkpoint','write','run') AND NOT EXISTS (
        SELECT 1 FROM records AS p WHERE p.kind='run' AND p.id=r.owner))
LIMIT 1
"#;

#[derive(Default)]
struct Audit {
    digest: Sha256,
    counts: BTreeMap<String, u64>,
}

impl Audit {
    fn observe(&mut self, kind: &str, line: &[u8]) {
        *self.counts.entry(kind.to_owned()).or_default() += 1;
        self.digest.update(line);
    }

    fn verify_stream(self, manifest: &Manifest) -> Result<()> {
        if manifest.counts != self.counts
            || manifest.archive_sha256 != hex::encode(self.digest.finalize())
        {
            return Err(Error::Integrity);
        }
        Ok(())
    }
    fn verify(self, db: &Connection, manifest: &Manifest) -> Result<()> {
        self.verify_stream(manifest)?;
        if db
            .query_row(MISSING_REFERENCE, [], |_| Ok(()))
            .optional()?
            .is_some()
        {
            return Err(Error::Identity);
        }
        Ok(())
    }
}

fn parse(line: &[u8]) -> Result<Record> {
    if !line.ends_with(b"\n") || line.len() as u64 > MAX_ROW {
        return Err(Error::Format);
    }
    serde_json::from_slice(line).map_err(|_| Error::Format)
}

fn ingest(tx: &Transaction<'_>, manifest: &Manifest, mut source: impl BufRead) -> Result<()> {
    let mut audit = Audit::default();
    let mut line = Vec::new();
    let mut insert = tx.prepare(
        "INSERT INTO records(kind,owner,id,namespace,parent,task,idx,source) VALUES(?,?,?,?,?,?,?,?)",
    )?;
    loop {
        line.clear();
        if source
            .by_ref()
            .take(MAX_ROW + 1)
            .read_until(b'\n', &mut line)?
            == 0
        {
            break;
        }
        let entry = parse(&line)?;
        let i = entry.identity()?;
        insert.execute(params![
            i.kind,
            i.owner,
            i.id,
            i.namespace,
            i.parent,
            i.task,
            i.idx,
            &line
        ])?;
        audit.observe(i.kind, &line);
    }
    audit.verify(tx, manifest)
}

fn verify_store(tx: &Transaction<'_>, manifest: &Manifest) -> Result<()> {
    let saved: String = tx.query_row("SELECT manifest FROM transfer", [], |row| row.get(0))?;
    if serde_json::from_str::<Manifest>(&saved).map_err(|_| Error::Format)? != *manifest {
        return Err(Error::Integrity);
    }
    let mut audit = Audit::default();
    let mut stmt = tx.prepare(
        "SELECT kind,owner,id,namespace,parent,task,idx,source FROM records ORDER BY position",
    )?;
    let mut rows = stmt.query([])?;
    while let Some(row) = rows.next()? {
        let data = row.get_ref(7)?.as_blob().map_err(|_| Error::Integrity)?;
        let record = parse(data)?;
        let key = Identity {
            kind: row.get_ref(0)?.as_str().map_err(|_| Error::Integrity)?,
            owner: row.get_ref(1)?.as_str().map_err(|_| Error::Integrity)?,
            id: row.get_ref(2)?.as_str().map_err(|_| Error::Integrity)?,
            namespace: row.get_ref(3)?.as_str().map_err(|_| Error::Integrity)?,
            parent: row
                .get_ref(4)?
                .as_str_or_null()
                .map_err(|_| Error::Integrity)?,
            task: row.get_ref(5)?.as_str().map_err(|_| Error::Integrity)?,
            idx: row.get(6)?,
        };
        if key != record.identity()? {
            return Err(Error::Identity);
        }
        audit.observe(key.kind, data);
    }
    audit.verify(tx, manifest)
}

fn prepare(db: &Connection) -> Result<()> {
    db.execute_batch("PRAGMA trusted_schema=OFF; PRAGMA foreign_keys=ON;")?;
    let attached: i64 = db.query_row(
        "SELECT count(*) FROM pragma_database_list WHERE name!='main'",
        [],
        |r| r.get(0),
    )?;
    if attached != 0 {
        return Err(Error::Destination);
    }
    db.execute_batch("CREATE TEMP VIEW zeek_history_records AS SELECT * FROM main.records")?;
    Ok(())
}

fn data_version(tx: &Transaction<'_>) -> Result<i64> {
    // A deferred transaction pins its snapshot only on the first database read.
    tx.query_row("SELECT 1 FROM transfer", [], |_| Ok(()))?;
    Ok(tx.pragma_query_value(None, "data_version", |row| row.get(0))?)
}

fn existing(tx: &Transaction<'_>) -> Result<bool> {
    let id: i64 = tx.pragma_query_value(None, "application_id", |row| row.get(0))?;
    let table_count: i64 =
        tx.query_row("SELECT count(*) FROM sqlite_schema", [], |row| row.get(0))?;
    if id == 0 && table_count == 0 {
        return Ok(false);
    }
    let matching: i64 = tx.query_row(
        "SELECT count(*) FROM sqlite_schema WHERE type='table' AND name IN ('transfer','records','applied')",
        [], |row| row.get(0),
    )?;
    let foreign: i64 = tx.query_row(
        "SELECT count(*) FROM sqlite_schema WHERE type IN ('trigger','view')
         OR (type='table' AND name NOT IN ('transfer','records','applied'))",
        [],
        |row| row.get(0),
    )?;
    if id != APPLICATION_ID || matching != 3 || foreign != 0 {
        return Err(Error::Destination);
    }
    Ok(true)
}

impl History {
    /// Atomically import a stream into a dedicated empty database or verify a repeat import.
    /// Supply a trusted manifest directly from the maintenance job, never from the data stream.
    pub fn import(mut db: Connection, manifest: Manifest, source: impl BufRead) -> Result<Self> {
        manifest.validate()?;
        prepare(&db)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        if existing(&tx)? {
            verify_store(&tx, &manifest)?;
            let mut hasher = Sha256::new();
            std::io::copy(&mut source.take(u64::MAX), &mut hasher)?;
            if hex::encode(hasher.finalize()) != manifest.archive_sha256 {
                return Err(Error::Integrity);
            }
        } else {
            tx.pragma_update(None, "application_id", APPLICATION_ID)?;
            tx.execute_batch(SCHEMA)?;
            let json = serde_json::to_string(&manifest).map_err(|_| Error::Format)?;
            tx.execute("INSERT INTO transfer VALUES(?)", [json])?;
            ingest(&tx, &manifest, source)?;
        }
        let verified_version = data_version(&tx)?;
        tx.commit()?;
        Ok(Self {
            db,
            manifest,
            verified_version,
        })
    }

    /// Reopen a stopped candidate, including any prior local recovery transitions.
    pub fn reopen(mut db: Connection, manifest: Manifest) -> Result<Self> {
        manifest.validate()?;
        prepare(&db)?;
        let tx = db.transaction()?;
        if !existing(&tx)? {
            return Err(Error::Destination);
        }
        verify_store(&tx, &manifest)?;
        let verified_version = data_version(&tx)?;
        tx.commit()?;
        Ok(Self {
            db,
            manifest,
            verified_version,
        })
    }

    pub fn manifest(&self) -> &Manifest {
        &self.manifest
    }
}
