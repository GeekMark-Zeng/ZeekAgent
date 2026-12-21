//! Read-only pagination. A cursor fixes membership and versions, without
//! copying the result set or holding a read transaction across requests.

use rusqlite::Connection;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};

use crate::{Call, Error, Reply, Result, new_id, seal, unseal};

use super::{digest, invalid};

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    nonce: String,
    query: String,
    expires: i64,
    page_size: usize,
    invalidation: i64,
    catalog: i64,
    version: i64,
    membership: i64,
    artifacts: i64,
}

pub(crate) struct Page {
    snapshot: Snapshot,
    token: String,
    pub position: String,
    pub key: String,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Position {
    snapshot: String,
    position: String,
    key: String,
}

fn expired() -> Error {
    Error::new(410, "snapshot_expired", "The list snapshot expired.")
}

fn decoded<T: serde::de::DeserializeOwned>(
    conn: &Connection,
    purpose: &str,
    cursor: &str,
) -> Result<T> {
    let data =
        unseal(conn, purpose, cursor).map_err(|e| if e.status >= 500 { e } else { expired() })?;
    serde_json::from_value(data).map_err(|_| expired())
}

pub(crate) fn flag(req: &Call, name: &str) -> Result<Option<bool>> {
    let Some(raw) = req.query.get(name) else {
        return Ok(None);
    };
    match raw.to_ascii_lowercase().as_str() {
        "true" | "1" | "on" | "t" | "yes" | "y" => Ok(Some(true)),
        "false" | "0" | "off" | "f" | "no" | "n" => Ok(Some(false)),
        _ => Err(invalid("Invalid boolean query parameter.")),
    }
}

impl Page {
    pub fn start(conn: &Connection, req: &Call, filter: Value) -> Result<Self> {
        let limit = match req.query.get("limit") {
            Some(v) => v
                .parse::<usize>()
                .ok()
                .filter(|v| (1..=200).contains(v))
                .ok_or_else(|| invalid("The page limit must be between 1 and 200."))?,
            None => 50,
        };
        let now = OffsetDateTime::parse(&req.now, &Rfc3339)
            .map_err(|_| Error::unavailable())?
            .unix_timestamp();
        let query = digest(&json!([req.operation, req.path, filter]))?;
        let cursor = req
            .query
            .get("cursor")
            .map(|value| decoded::<Position>(conn, "list-position", value))
            .transpose()?;
        let requested = req.query.get("snapshot_cursor");
        if let (Some(cursor), Some(requested)) = (&cursor, requested)
            && cursor.snapshot != *requested
        {
            return Err(Error::invalid("The cursor belongs to another snapshot."));
        }
        let invalidation = conn.query_row(
            "SELECT invalidation FROM zeek_catalog_safety WHERE singleton=1",
            [],
            |r| r.get(0),
        )?;
        let snapshot_token = cursor.as_ref().map(|c| &c.snapshot).or(requested);
        let (snapshot, token) = match snapshot_token {
            Some(token) => {
                let anchor: Snapshot = decoded(conn, "list-snapshot", token)?;
                if anchor.expires <= now || anchor.invalidation != invalidation {
                    return Err(expired());
                }
                if anchor.query != query {
                    return Err(Error::invalid(
                        "List filters cannot change within a snapshot.",
                    ));
                }
                (anchor, token.clone())
            }
            None => {
                let (catalog, version, membership, artifacts) = conn.query_row(
                    "SELECT (SELECT coalesce(max(revision),0) FROM zeek_catalog_versions),
                        (SELECT coalesce(max(search_id),0) FROM zeek_message_versions),
                        (SELECT coalesce(max(link_seq),0) FROM zeek_session_messages),
                        (SELECT coalesce(max(rowid),0) FROM zeek_artifacts)",
                    [],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
                )?;
                let anchor = Snapshot {
                    nonce: new_id("list"),
                    query,
                    expires: now + 900,
                    page_size: limit,
                    invalidation,
                    catalog,
                    version,
                    membership,
                    artifacts,
                };
                let token = seal(conn, "list-snapshot", &serde_json::to_value(&anchor)?)?;
                (anchor, token)
            }
        };
        let (position, key) = cursor.map(|v| (v.position, v.key)).unwrap_or_default();
        Ok(Self {
            snapshot,
            token,
            position,
            key,
        })
    }

    pub fn limit(&self) -> usize {
        self.snapshot.page_size
    }

    pub fn catalog(&self) -> i64 {
        self.snapshot.catalog
    }

    pub fn version(&self) -> i64 {
        self.snapshot.version
    }

    pub fn membership(&self) -> i64 {
        self.snapshot.membership
    }

    pub fn artifacts(&self) -> i64 {
        self.snapshot.artifacts
    }

    pub fn ordinal(&self) -> Result<i64> {
        if self.position.is_empty() {
            Ok(0)
        } else {
            self.position.parse().map_err(|_| expired())
        }
    }

    pub fn finish(
        self,
        conn: &Connection,
        items: Vec<Value>,
        next: Option<(String, String)>,
    ) -> Result<Reply> {
        let cursor = next
            .map(|(position, key)| {
                let marker = Position {
                    snapshot: self.token.clone(),
                    position,
                    key,
                };
                seal(conn, "list-position", &serde_json::to_value(marker)?)
            })
            .transpose()?;
        Ok(Reply::json(
            200,
            json!({"items":items,"next_cursor":cursor,"snapshot_cursor":self.token}),
        ))
    }
}
