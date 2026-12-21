//! Offline projection of a verified legacy handoff. The old database is
//! never attached to the running store. Only a reviewed, activated profile
//! can be admitted by normal startup.
mod backup;
mod package;
mod projection;
mod review;
mod stream;
mod tables;
mod transfer;

pub use backup::{BackupKey, backup, restore, validate_backup};
pub use review::Inspection;
pub use transfer::{activate, apply_answer, import, status};

pub(crate) use projection::legacy_config;

use std::{fs::File, path::Path};

use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::{Error, Result};

pub(crate) const SCHEMA: &str = include_str!("schema.sql");

fn invalid() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The retained legacy state failed validation.",
    )
}

fn hash(bytes: impl AsRef<[u8]>) -> String {
    hex::encode(Sha256::digest(bytes))
}

fn parse(text: &str) -> Result<Value> {
    zeekagent_domain::strict_json(text).map_err(|_| invalid())
}

/// Read only authenticated, individually bounded source records. The caller
/// owns the offline transaction and decides how to project each resource.
pub(crate) fn retained(
    db: &Connection,
    table: &str,
    mut project: impl FnMut(Value) -> Result<()>,
) -> Result<()> {
    let mut scan = db.prepare_cached(
        "SELECT entity_json,digest FROM zeek_history_rows WHERE table_name=? ORDER BY ordinal",
    )?;
    let mut rows = scan.query([table])?;
    while let Some(row) = rows.next()? {
        let raw = row.get_ref(0)?.as_str().map_err(|_| invalid())?;
        if hash(raw) != row.get_ref(1)?.as_str().map_err(|_| invalid())? {
            return Err(invalid());
        }
        project(parse(raw)?)?;
    }
    Ok(())
}

fn text<'a>(value: &'a Value, key: &str) -> Result<&'a str> {
    value[key]
        .as_str()
        .filter(|v| !v.is_empty())
        .ok_or_else(invalid)
}

fn regular(path: &Path) -> Result<File> {
    if !crate::profile::plain(path, false)? {
        return Err(invalid());
    }
    crate::profile::require_single_link(path)?;
    File::open(path).map_err(|_| invalid())
}

fn file_digest(mut file: File) -> Result<(u64, String)> {
    let mut digest = Sha256::new();
    let n = std::io::copy(&mut file, &mut digest).map_err(|_| invalid())?;
    Ok((n, hex::encode(digest.finalize())))
}

pub(crate) fn ready(db: &Connection) -> Result<()> {
    if backup::marker(db)?.is_some_and(|value|value["stage"]!="activated") || db.prepare_cached(
        "SELECT 1 FROM zeek_history_transfer WHERE stage<>'activated' OR activated_at IS NULL
            OR review_digest IS NULL OR review_json IS NULL OR json_array_length(review_json,'$.blockers') IS NOT 0
         UNION ALL SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM zeek_history_transfer)
            AND (EXISTS(SELECT 1 FROM zeek_history_rows) OR EXISTS(SELECT 1 FROM zeek_history_graph)
                 OR EXISTS(SELECT 1 FROM zeek_history_objects))"
    )?.exists([])? {
        return Err(Error::new(409,"dependency_conflict",
            "Review the offline transfer before starting this profile.").details(json!({"reason":"migration_review"})));
    }
    review::check_marker(db, None)
}
