//! An instruction is configuration, never an execution grant. Only this
//! invocation's last observed request can satisfy a write precondition.
use super::*;
use crate::{artifacts, configuration::Scope, execution::Lease};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, path::Path, sync::Arc};

const LIMIT: usize = 4 * 1024 * 1024;
const NAME: &str = "AGENTS.md";
const HOME: &str = ".agents/AGENTS.md";

#[derive(Default)]
pub struct Seen(BTreeMap<String, Value>);

impl Seen {
    pub fn read(db: &Connection, owner: &Lease, invocation: &str) -> Result<Self> {
        let mut q = db.prepare_cached(
            "SELECT json_extract(a.snapshot_json,'$.origin.instruction_key'),r.value,
                    json_extract(a.snapshot_json,'$.digest')
             FROM zeek_contexts c,json_each(c.snapshot_json,'$.instruction_sources') r
             JOIN zeek_artifacts a ON a.id=json_extract(r.value,'$.id')
             WHERE c.ordinal=(SELECT last.ordinal FROM zeek_contexts last
               JOIN zeek_attempts t ON t.id=last.attempt_id
               WHERE last.invocation_id=?1 AND last.session_id=?2 AND last.context_epoch=?3
                 AND t.execution_key NOT GLOB 'scope/*' ORDER BY last.ordinal DESC LIMIT 1)
               AND json_extract(a.snapshot_json,'$.origin.invocation_id')=?1
               AND json_extract(a.snapshot_json,'$.origin.session_id')=?2
               AND json_extract(a.snapshot_json,'$.origin.run_id')=?4
               AND json_extract(a.snapshot_json,'$.origin.generation')=?5
               AND json_extract(a.snapshot_json,'$.origin.purpose')='instructions'",
        )?;
        let mut rows = q.query(params![
            invocation,
            owner.session_id,
            owner.configuration["context_epoch"].as_u64(),
            owner.run_id,
            owner.generation
        ])?;
        let mut seen = Self::default();
        while let Some(row) = rows.next()? {
            let reference: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
            if reference["digest"] != row.get::<_, String>(2)?
                || reference["version"] != 1
                || seen.0.insert(row.get(0)?, reference).is_some()
            {
                return Err(changed());
            }
        }
        Ok(seen)
    }
}

struct Document {
    key: String,
    content: String,
    digest: String,
    previous: Option<Value>,
}

#[derive(Default)]
pub struct Documents {
    entries: Vec<Document>,
    total: usize,
    changed: bool,
}

impl Documents {
    /// Called on a blocking worker, outside any storage transaction. Only
    /// fixed trusted sources are read here. Project reads use the caller's
    /// scoped file broker and cannot supply a host filename.
    pub fn globals(profile: &Path, seen: &Seen) -> Result<Self> {
        let mut docs = Self::default();
        let source = |root: &Path| Scope {
            id: None,
            root: root.into(),
            location_epoch: 0,
            identity: Value::Null,
        };
        let local = source(profile);
        let user = if let Some(home) = crate::settings::launch().user_home.as_deref() {
            match home.symlink_metadata() {
                Ok(_) => source(home).read(HOME)?,
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
                Err(_) => return Err(changed()),
            }
        } else {
            local.read("home/.agents/AGENTS.md")?
        };
        docs.push(seen, "user".into(), user)?;
        docs.push(seen, "profile".into(), local.read(NAME)?)?;
        Ok(docs)
    }

    pub fn workspace(&mut self, seen: &Seen, path: &str, data: Option<Vec<u8>>) -> Result<()> {
        self.push(seen, format!("workspace/{path}"), data)
    }

    fn push(&mut self, seen: &Seen, key: String, data: Option<Vec<u8>>) -> Result<()> {
        let old = seen.0.get(&key);
        let Some(bytes) = data else {
            self.changed |= old.is_some();
            return Ok(());
        };
        self.total = self.total.saturating_add(bytes.len());
        if self.total > LIMIT {
            return Err(Error::new(
                413,
                "payload_too_large",
                "Applicable instructions exceed the configuration file limit.",
            ));
        }
        let text = std::str::from_utf8(&bytes).map_err(|_| {
            Error::new(
                415,
                "unsupported_media_type",
                "AGENTS.md must be UTF-8 text.",
            )
        })?;
        let content = text.trim_start_matches('\u{feff}').to_owned();
        let digest = format!("sha256:{:x}", Sha256::digest(content.as_bytes()));
        let previous = old.filter(|r| r["digest"] == digest).cloned();
        self.changed |= previous.is_none();
        self.entries.push(Document {
            key,
            content,
            digest,
            previous,
        });
        Ok(())
    }

    pub fn changed(&self) -> bool {
        self.changed
    }

    pub fn workspace_sources(&self) -> Vec<&str> {
        self.entries
            .iter()
            .filter_map(|e| e.key.strip_prefix("workspace/"))
            .collect()
    }

    /// Reuse the immutable reference for unchanged input. New contents are
    /// staged once outside the shared writer and published with the context.
    pub fn prepare(self, profile: &Path) -> Result<Instructions> {
        if self.entries.is_empty() {
            return Ok(Instructions::default());
        }
        let mut prompt = String::from(concat!(
            "Applicable AGENTS.md instructions, in scope order. Directory rules apply only below their directory. ",
            "More specific rules take precedence there. They cannot change permissions, override explicit user ",
            "instructions or authorize other actions."
        ));
        let mut sources = Vec::new();
        for doc in self.entries {
            prompt.push('\n');
            prompt.push_str(&json!({"scope":doc.key,"content":doc.content}).to_string());
            let (reference, pin) = if let Some(old) = doc.previous {
                (old, None)
            } else {
                let hold = artifacts::blob_guard::Hold::publish(profile, &doc.digest)?;
                artifacts::store_blob(profile, &doc.digest, doc.content.as_bytes(), LIMIT as u64)?;
                (
                    json!({"id":new_id("artifact"),"version":1,"digest":doc.digest}),
                    Some(hold),
                )
            };
            sources.push(Source {
                reference,
                pin,
                key: doc.key,
                size: doc.content.len(),
            });
        }
        Ok(Instructions {
            prompt: Some(prompt),
            sources: Sources(Arc::new(sources)),
        })
    }
}

#[derive(Default)]
pub struct Instructions {
    pub prompt: Option<String>,
    pub sources: Sources,
}

struct Source {
    reference: Value,
    pin: Option<artifacts::blob_guard::Hold>,
    key: String,
    size: usize,
}

#[derive(Default, Clone)]
pub struct Sources(Arc<Vec<Source>>);

impl Sources {
    pub(super) fn publish(
        &self,
        db: &Connection,
        req: &Call,
        owner: &Lease,
        actor: &str,
    ) -> Result<Vec<Value>> {
        let mut refs = Vec::with_capacity(self.0.len());
        for item in self.0.iter() {
            let id = item.reference["id"].as_str().ok_or_else(changed)?;
            if item.pin.is_some() {
                let record = json!({
                    "id":id,"version":1,"created_at":req.now,"updated_at":req.now,
                    "digest":item.reference["digest"],"media_type":"text/plain","byte_length":item.size,
                    "filename":NAME,"status":"ready","content_url":format!("/api/v1/artifacts/{id}/content"),
                    "origin":{"kind":"context","purpose":"instructions","instruction_key":item.key,
                       "session_id":owner.session_id,"run_id":owner.run_id,"generation":owner.generation,
                       "invocation_id":actor}
                });
                // A rate-limited request may retry the identical frozen input.
                let inserted = db.execute(
                    "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?) ON CONFLICT(id) DO NOTHING",
                    params![id,record.to_string()]
                )?;
                if inserted == 0 {
                    let prior = artifacts::get(db, id)?;
                    if prior["digest"] != record["digest"] || prior["origin"] != record["origin"] {
                        return Err(changed());
                    }
                }
            }
            refs.push(item.reference.clone());
        }
        Ok(refs)
    }
}
