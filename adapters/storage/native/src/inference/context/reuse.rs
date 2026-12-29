//! Per-invocation accelerators. Never persist a cached grant, artifact body
//! or provider continuation. All cold paths use the same committed journal.
use super::*;
use rusqlite::types::ValueRef;
use sha2::{Digest, Sha256};

#[derive(Clone)]
pub struct Proposal {
    id: String,
    version: i64,
    digest: String,
}

impl Proposal {
    pub fn issued(message: &Value) -> Result<Self> {
        Ok(Self {
            id: message["id"].as_str().ok_or_else(conflict)?.into(),
            version: message["version"].as_i64().ok_or_else(conflict)?,
            digest: message["content_digest"]
                .as_str()
                .ok_or_else(conflict)?
                .into(),
        })
    }

    /// The live batch must still have its committed, visible assistant row.
    /// Each call signature, lease and current authority is checked separately.
    pub fn verify(&self, db: &Connection, lease: &Lease, actor: &str) -> Result<()> {
        let found=db.prepare_cached(
            "SELECT 1 FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
             JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=m.version
             JOIN zeek_invocations i ON i.id=m.invocation_id
             JOIN zeek_sessions s ON s.id=l.session_id AND s.context_epoch=l.context_epoch
             WHERE l.session_id=?1 AND m.owner_session_id=?1 AND l.context_epoch=?2 AND l.context_visible=1
             AND m.turn_id=?3 AND m.invocation_id=?4 AND i.run_id=?5 AND i.generation=?6 AND i.status='running'
             AND i.parent_id IS NULL AND l.inherited_from IS NULL AND l.frozen_version IS NULL
             AND m.role='assistant' AND m.status='completed' AND m.id=?7 AND m.version=?8
             AND m.content_digest=?9 AND json_extract(v.snapshot_json,'$.content_digest')=?9"
        )?.exists(params![lease.session_id,lease.configuration["context_epoch"].as_u64().ok_or_else(conflict)?,
            lease.turn_id,actor,lease.run_id,lease.generation,self.id,self.version,self.digest])?;
        if !found {
            return Err(conflict());
        }
        Ok(())
    }
}

// Comparing raw bytes catches a corrupted source under an unchanged version.
fn fingerprint(row: &rusqlite::Row<'_>) -> Result<[u8; 32]> {
    let mut hash = Sha256::new();
    for n in 0..8 {
        match row.get_ref(n)? {
            ValueRef::Null => hash.update([0]),
            ValueRef::Integer(i) => {
                hash.update([1]);
                hash.update(i.to_le_bytes());
            }
            ValueRef::Text(t) => {
                hash.update([2]);
                hash.update((t.len() as u64).to_le_bytes());
                hash.update(t);
            }
            _ => return Err(conflict()),
        }
    }
    Ok(hash.finalize().into())
}

pub(super) struct Prefix {
    pub binding: [u8; 32],
    pub revision: u64,
    pub calls: Vec<String>,
    pub readable: BTreeMap<String, bool>,
    rows: Vec<[u8; 32]>,
}

impl Prefix {
    pub fn new(binding: &Binding, revision: u64) -> Self {
        Self {
            binding: binding.fingerprint(),
            revision,
            calls: vec![],
            readable: BTreeMap::new(),
            rows: vec![],
        }
    }
    pub fn remember(&mut self, row: &rusqlite::Row<'_>) -> Result<()> {
        self.rows.push(fingerprint(row)?);
        Ok(())
    }
    pub fn matches(
        &self,
        db: &Connection,
        lease: &Lease,
        actor: &str,
        rows: &mut rusqlite::Rows<'_>,
    ) -> Result<bool> {
        for expected in &self.rows {
            let Some(row) = rows.next()? else {
                return Ok(false);
            };
            if fingerprint(row)? != *expected {
                return Ok(false);
            }
        }
        for (id, prior) in &self.readable {
            if crate::delegations::artifact_allowed(db, lease, actor, id).unwrap_or(false) != *prior
            {
                return Ok(false);
            }
        }
        Ok(true)
    }
}
