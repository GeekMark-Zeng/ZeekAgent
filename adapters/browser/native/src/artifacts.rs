use std::collections::BTreeMap;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::execution::{Artifact, Job};
use crate::{Error, Result, assets::is_hex, scenario::simple_name};

const FILE_LIMIT: usize = 16 * 1024 * 1024;
const CHUNK_LIMIT: usize = 512 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Chunk {
    name: String,
    kind: String,
    media_type: String,
    digest: String,
    offset: usize,
    data: String,
    #[serde(rename = "final")]
    last: bool,
}

struct Buffer {
    digest: String,
    kind: String,
    media: String,
    bytes: Vec<u8>,
}

struct Published {
    kind: String,
    media: String,
    reference: Value,
    snapshot: Option<Value>,
}

#[derive(Default)]
pub(crate) struct Artifacts {
    staging: BTreeMap<String, Buffer>,
    published: BTreeMap<String, Published>,
    pub logs: Vec<Value>,
}

impl Chunk {
    fn validate(&self, index: usize, pending: bool) -> bool {
        if !simple_name(&self.name, 255)
            || !is_hex(&self.digest, 64)
            || self.media_type.len() > 256
            || self.media_type.chars().any(char::is_control)
            || self.data.len() > CHUNK_LIMIT.div_ceil(3) * 4
        {
            return false;
        }
        match self.kind.as_str() {
            "log" => {
                !pending
                    && index > 0
                    && self.media_type == "text/plain"
                    && matches!(
                        self.name.as_str(),
                        "console-messages.jsonl" | "network-requests.jsonl"
                    )
            }
            "image" => {
                pending
                    && self.name.starts_with(&format!("image-{index}-"))
                    && matches!(self.media_type.as_str(), "image/png" | "image/jpeg")
            }
            "text" => {
                pending
                    && self.name == format!("result-{index}.json")
                    && self.media_type == "application/json"
            }
            "download" => {
                pending
                    && self.name.starts_with(&format!("download-{index}-"))
                    && self.name.ends_with(".bin")
            }
            "snapshot" => {
                pending
                    && self.name == format!("snapshot-{index}.yml")
                    && self.media_type == "text/plain"
            }
            _ => false,
        }
    }
}

impl Artifacts {
    pub fn complete(&self) -> bool {
        self.staging.is_empty() && self.published.is_empty()
    }

    pub async fn save(
        &mut self,
        job: &Job,
        payload: &Value,
        index: usize,
        pending: bool,
    ) -> Result<Option<Value>> {
        let chunk: Chunk = serde_json::from_value(payload.clone()).map_err(|_| Error::Invalid)?;
        let name = &chunk.name;
        if !chunk.validate(index, pending)
            || self.published.contains_key(name)
            || self.logs.iter().any(|saved| saved["filename"] == *name)
            || (!self.staging.contains_key(name) && self.staging.len() + self.published.len() >= 16)
        {
            return Err(Error::Conflict);
        }
        let bytes = STANDARD.decode(&chunk.data).map_err(|_| Error::Invalid)?;
        let current = self.staging.entry(name.clone()).or_insert_with(|| Buffer {
            digest: chunk.digest.clone(),
            kind: chunk.kind.clone(),
            media: chunk.media_type.clone(),
            bytes: Vec::new(),
        });
        if current.digest != chunk.digest
            || current.kind != chunk.kind
            || current.media != chunk.media_type
            || current.bytes.len() != chunk.offset
            || bytes.len() > CHUNK_LIMIT
            || (!chunk.last && bytes.is_empty())
            || chunk.offset + bytes.len() > FILE_LIMIT
        {
            return Err(Error::Conflict);
        }
        current.bytes.extend_from_slice(&bytes);
        if !chunk.last {
            return Ok(None);
        }
        let saved = self.staging.remove(name).ok_or(Error::Conflict)?;
        if hex::encode(Sha256::digest(&saved.bytes)) != saved.digest {
            return Err(Error::Conflict);
        }
        let text = if saved.kind == "snapshot" {
            let source = std::str::from_utf8(&saved.bytes).map_err(|_| Error::Invalid)?;
            let complete = source.chars().take(16001).count() <= 16000;
            let value = if complete {
                source.to_owned()
            } else {
                source.chars().take(12000).collect::<String>()
                    + "\n[Full text retained in artifact.]"
            };
            Some((value, complete))
        } else {
            None
        };
        let artifact_id = job
            .journal
            .publish(Artifact {
                execution_id: job.id.clone(),
                filename: name.clone(),
                media_type: saved.media.clone(),
                digest: saved.digest.clone(),
                data: saved.bytes,
            })
            .await
            .map_err(|_| Error::Unknown)?;
        if artifact_id.is_empty() || artifact_id.len() > 256 {
            return Err(Error::Conflict);
        }
        let reference = json!({
            "filename":name,"media_type":saved.media,"digest":saved.digest,"artifact_id":artifact_id,
        });
        if saved.kind == "log" {
            self.logs.push(reference.clone());
        } else {
            let snapshot = text.map(|(value,complete)| {
                json!({"artifact_id":artifact_id,"text":value,"complete":complete})
            });
            self.published.insert(
                name.clone(),
                Published {
                    kind: saved.kind,
                    media: saved.media,
                    reference: reference.clone(),
                    snapshot,
                },
            );
        }
        Ok(Some(reference))
    }

    pub fn bind(&mut self, step: &mut Value) -> Result<()> {
        let object = step.as_object_mut().ok_or(Error::Invalid)?;
        if object.contains_key("artifacts") || object.contains_key("snapshots") {
            return Err(Error::Conflict);
        }
        let files = object.remove("files").unwrap_or_else(|| json!([]));
        let mut references = Vec::new();
        let mut snapshots = Vec::new();
        for file in files.as_array().ok_or(Error::Invalid)? {
            let name = file["filename"].as_str().ok_or(Error::Invalid)?;
            let artifact = self.published.remove(name).ok_or(Error::Conflict)?;
            if file["kind"] != artifact.kind || file["media_type"] != artifact.media {
                return Err(Error::Conflict);
            }
            references.push(artifact.reference);
            if let Some(contents) = artifact.snapshot {
                snapshots.push(contents);
            }
        }
        if !self.complete() {
            return Err(Error::Conflict);
        }
        step["artifacts"] = json!(references);
        step["snapshots"] = json!(snapshots);
        Ok(())
    }
}
