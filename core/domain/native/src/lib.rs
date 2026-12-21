//! Pure service identities, requests and wire values.
#![forbid(unsafe_code)]

mod strict;
pub use strict::strict_json;

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};
use uuid::Uuid;

pub fn new_id(prefix: &str) -> String {
    format!("{prefix}_{}", Uuid::new_v4().simple())
}

pub fn utc_now() -> String {
    OffsetDateTime::now_utc()
        .format(&Rfc3339)
        .expect("system date within RFC 3339")
}

/// A validated operation. Server-only fields are never deserialized from a
/// request. A client's path, body or model output cannot set prepared facts.
pub struct Call {
    pub operation: String,
    pub path: BTreeMap<String, String>,
    pub query: BTreeMap<String, String>,
    pub body: Value,
    pub version: Option<i64>,
    pub now: String,
    pub epoch: String,
    pub prepared: Value,
}

impl Call {
    pub fn new(operation: &str) -> Self {
        Self {
            operation: operation.into(),
            path: BTreeMap::new(),
            query: BTreeMap::new(),
            body: Value::Null,
            version: None,
            now: utc_now(),
            epoch: String::new(),
            prepared: Value::Null,
        }
    }

    pub fn parameter(&self, name: &str) -> Option<&str> {
        self.path.get(name).map(String::as_str)
    }
}

/// Only business response data is replayed. Transport headers such as the
/// request ID and CORS origin belong to the new request on every attempt.
#[derive(Serialize, Deserialize, Debug, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Reply {
    pub status: u16,
    pub body: Value,
    pub version: Option<i64>,
    pub location: Option<String>,
}

impl Reply {
    pub fn json(status: u16, body: Value) -> Self {
        Self {
            status,
            body,
            version: None,
            location: None,
        }
    }

    pub fn empty(status: u16) -> Self {
        Self::json(status, Value::Null)
    }

    pub fn version(mut self, version: i64) -> Self {
        self.version = Some(version);
        self
    }

    pub fn location(mut self, location: impl Into<String>) -> Self {
        self.location = Some(location.into());
        self
    }
}

/// A fail-closed, validated version condition for mutations that require If-Match.
pub fn parse_version(header: &str) -> Option<i64> {
    let value = header.strip_prefix('"')?.strip_suffix('"')?;
    if value.starts_with('0') || !value.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    value.parse().ok()
}

pub fn default_limits() -> Value {
    json!({
        "concurrent_runs": 5, "subagents_per_run": 5, "concurrent_model_requests": 10,
        "tool_timeout_seconds": 120, "event_retention_days": 7, "checkpoints_per_thread": 100,
        "database_backups": 5
    })
}
