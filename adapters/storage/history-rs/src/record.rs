use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::{Error, Result};

pub const FORMAT: &str = "zeek-checkpoint-transfer/1";

/// Supplied by the isolated exporter over a separate, trusted maintenance channel.
#[derive(Clone, Debug, Eq, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Manifest {
    pub format: String,
    pub revision: String,
    pub framework: BTreeMap<String, String>,
    pub source_sha256: String,
    pub archive_sha256: String,
    pub counts: BTreeMap<String, u64>,
}

impl Manifest {
    pub(crate) fn validate(&self) -> Result<()> {
        let framework: BTreeMap<_, _> = [
            ("langgraph", "1.3.3"),
            ("langgraph-checkpoint", "4.3.2"),
            ("langgraph-checkpoint-sqlite", "3.2.0"),
        ]
        .into_iter()
        .map(|(name, version)| (name.to_owned(), version.to_owned()))
        .collect();

        if self.format != FORMAT
            || self.revision != "current-26"
            || self.framework != framework
            || !valid_hash(&self.source_sha256)
            || !valid_hash(&self.archive_sha256)
        {
            return Err(Error::Format);
        }
        Ok(())
    }
}

pub(crate) fn valid_hash(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

pub(crate) fn digest(value: &str) -> bool {
    value.strip_prefix("sha256:").is_some_and(valid_hash)
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CheckpointKey {
    pub thread_id: String,
    pub checkpoint_ns: String,
    pub checkpoint_id: String,
}

impl CheckpointKey {
    fn valid(&self) -> bool {
        valid_id(&self.thread_id)
            && valid_id(&self.checkpoint_id)
            && !self.checkpoint_ns.contains('\0')
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Payload {
    encoding: String,
    source_digest: String,
    pub value: Value,
}

impl Payload {
    fn validate(&self) -> Result<()> {
        let valid_type = match &*self.encoding {
            "msgpack" => true,
            "null" => self.value.is_null(),
            "bytes" | "bytearray" => {
                self.value["$zeek.legacy"] == "Bytes" && self.value["data"].is_string()
            }
            _ => false,
        };
        if !valid_type || !valid_hash(&self.source_digest) {
            return Err(Error::Format);
        }
        validate_tags(&self.value)
    }
}

fn validate_tags(value: &Value) -> Result<()> {
    match value {
        Value::Object(fields) => {
            if let Some(tag) = fields.get("$zeek.legacy") {
                let valid = match tag.as_str() {
                    Some("Send") => value["data"].is_array(),
                    Some("Bytes") => value["data"].is_string(),
                    Some(
                        "Interrupt" | "Overwrite" | "AIMessage" | "HumanMessage" | "SystemMessage"
                        | "ToolMessage" | "RemoveMessage",
                    ) => value["data"].is_object(),
                    _ => false,
                };
                if !valid || fields.len() != 2 {
                    return Err(Error::Format);
                }
            }
            fields.values().try_for_each(validate_tags)
        }
        Value::Array(items) => items.iter().try_for_each(validate_tags),
        _ => Ok(()),
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case", tag = "kind", deny_unknown_fields)]
pub(crate) enum Record {
    Run {
        snapshot: Value,
        requires_review: bool,
        owns_slot: bool,
    },
    Fact {
        category: String,
        snapshot: Value,
    },
    Checkpoint {
        key: CheckpointKey,
        parent_id: Option<String>,
        metadata: Value,
        payload: Payload,
    },
    Write {
        key: CheckpointKey,
        task_path: String,
        task_id: String,
        index: i64,
        channel: String,
        payload: Payload,
    },
}

/// Index fields derived only from the authenticated archive row.
#[derive(Default, PartialEq)]
pub(crate) struct Identity<'a> {
    pub kind: &'a str,
    pub owner: &'a str,
    pub id: &'a str,
    pub namespace: &'a str,
    pub parent: Option<&'a str>,
    pub task: &'a str,
    pub idx: i64,
}

pub(crate) fn valid_id(value: &str) -> bool {
    !value.is_empty() && !value.contains('\0')
}

pub(crate) fn id<'a>(value: &'a Value, field: &str) -> Result<&'a str> {
    value[field]
        .as_str()
        .filter(|s| valid_id(s))
        .ok_or(Error::Identity)
}

impl Record {
    pub(crate) fn identity(&self) -> Result<Identity<'_>> {
        let record = match self {
            Self::Run { snapshot, .. } => {
                id(snapshot, "thread_id")?;
                if !digest(id(snapshot, "config_digest")?)
                    || snapshot["generation"].as_u64().unwrap_or(0) == 0
                {
                    return Err(Error::Identity);
                }
                Identity {
                    kind: "run",
                    owner: id(snapshot, "session_id")?,
                    id: id(snapshot, "id")?,
                    ..Identity::default()
                }
            }
            Self::Fact { category, snapshot } => {
                if !matches!(
                    &**category,
                    "operation"
                        | "process"
                        | "invocation"
                        | "attempt"
                        | "question"
                        | "input"
                        | "continuation"
                        | "approval"
                ) {
                    return Err(Error::Format);
                }
                let owner = id(snapshot, "run_id")?;
                let object_id = id(snapshot, "id")?;
                if category == "continuation" && owner != object_id {
                    return Err(Error::Identity);
                }
                id(snapshot, "status")?;
                Identity {
                    kind: category,
                    owner,
                    id: object_id,
                    ..Identity::default()
                }
            }
            Self::Checkpoint {
                key,
                parent_id,
                metadata,
                payload,
            } => {
                payload.validate()?;
                // The pinned framework's empty_checkpoint() emits format 2.
                // It can own standalone store data, never executable work.
                let standalone = payload.value["v"] == 2
                    && payload.value["pending_sends"]
                        .as_array()
                        .is_some_and(Vec::is_empty)
                    && payload.value["channel_values"].get("run_id").is_none()
                    && key.checkpoint_ns.is_empty();
                if payload.encoding != "msgpack" || (payload.value["v"] != 4 && !standalone) {
                    return Err(Error::Format);
                }
                if !key.valid()
                    || payload.value["id"] != key.checkpoint_id
                    || !payload.value["channel_values"].is_object()
                    || !payload.value["channel_versions"].is_object()
                    || !payload.value["versions_seen"].is_object()
                    || !metadata.is_object()
                    || parent_id
                        .as_ref()
                        .is_some_and(|p| !valid_id(p) || p >= &key.checkpoint_id)
                {
                    return Err(Error::Identity);
                }
                Identity {
                    kind: "checkpoint",
                    owner: &key.thread_id,
                    id: &key.checkpoint_id,
                    namespace: &key.checkpoint_ns,
                    parent: parent_id.as_deref(),
                    ..Identity::default()
                }
            }
            Self::Write {
                key,
                task_id,
                index,
                task_path,
                channel,
                payload,
            } => {
                payload.validate()?;
                if !key.valid()
                    || !valid_id(task_id)
                    || !valid_id(channel)
                    || task_path.contains('\0')
                    || (*index < 0
                        && !matches!(
                            (*index, channel.as_str()),
                            (-1, "__error__")
                                | (-2, "__scheduled__")
                                | (-3, "__interrupt__")
                                | (-4, "__resume__")
                        ))
                {
                    return Err(Error::Identity);
                }
                Identity {
                    kind: "write",
                    owner: &key.thread_id,
                    id: &key.checkpoint_id,
                    namespace: &key.checkpoint_ns,
                    task: task_id,
                    idx: *index,
                    ..Identity::default()
                }
            }
        };
        Ok(record)
    }
}
