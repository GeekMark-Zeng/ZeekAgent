//! Offline projection of a verified legacy handoff. The old database is
//! never attached to the running store. Only a reviewed, activated profile
//! can be admitted by normal startup.
mod backup;
pub mod cutover;
mod fragments;
mod graph;
mod package;
mod probes;
mod projection;
mod retention;
mod review;
mod stream;
mod tables;
mod transfer;

pub use backup::resume::{activate_backup, prepare_backup_resume};
pub use backup::{BackupKey, backup, compact, restore, validate_backup};
pub use review::Inspection;
pub use transfer::{activate, apply_answer, archive_probe, import, prepare_resume, status};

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

fn cutover_required() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "Legacy imports require a verified cutover and a retired original writer.",
    )
    .details(json!({"check":"cutover_required"}))
}

fn stage(name: &'static str) -> impl FnOnce(Error) -> Error {
    move |err| {
        if err.details["check"].is_string() {
            err
        } else {
            err.details(json!({"check":name}))
        }
    }
}

/// Maintenance failures never print data from an imported row, path, SQL
/// error, credential, or the contents of a source-supplied exception.
pub fn diagnostic(error: &Error) -> Value {
    const ALLOWED: &[&str] = &[
        "available_space",
        "cutover_binding",
        "cutover_required",
        "manual_recovery_required",
        "workspace_overlap",
        "legacy_graph",
        "held_owner",
        "suspended_graph",
        "unresolved_review",
        "already_applied",
        "unsupported_boundary",
        "database_integrity",
        "unsettled_journal",
        "pending_configuration",
        "authenticated_object",
        "workspace_identity_changed",
        "legacy_table",
        "credentials",
        "identity",
        "configuration",
        "delegations",
        "workflows",
        "memory",
        "hyper",
        "message_index",
        "runs",
        "manifest",
        "entities",
        "checkpoints",
        "row_integrity",
        "loading_baseline",
        "loading_ownership",
        "backup_ownership",
        "backup_boundary",
        "copy_objects",
        "verify_objects",
        "checkpoint_projection",
        "snapshot_inventory",
        "fragment_owners",
        "model_routes",
        "probe_review",
        "projection",
        "verify_review",
        "workspace_authority",
        "profile_owner",
        "idempotency",
        "verify_database",
        "destination",
        "retention_proof",
        "retention_identity",
        "graph_parent",
        "graph_write",
        "graph_owner",
        "graph_dependency",
        "graph_block",
        "graph_record",
        "graph_digest",
        "retention_report",
        "retention_owners",
        "history_hyper_config",
        "workspace_intake_reimport_required",
        "coordinator_selection_reimport_required",
        "provider_catalog_reimport_required",
        "history_hyper_conversations",
        "history_hyper_inputs",
        "history_hyper_tasks",
        "history_hyper_work_items",
        "history_hyper_delivery",
        "history_hyper_notices",
        "history_hyper_context",
        "history_hyper_handoffs",
        "history_hyper_restore",
    ];
    let allowed = ALLOWED.iter().find(|name| error.details["check"] == **name);
    let mut message =
        json!({"check":allowed.copied().unwrap_or("validation"),"status":error.status});
    if allowed == Some(&"legacy_table")
        && let Some(table) = projection::DIRECT
            .iter()
            .find(|key| error.details["table"] == **key)
    {
        message["table"] = json!(table);
    }
    if allowed == Some(&"available_space")
        && let Some(bytes) = error.details["required"].as_u64()
    {
        message["required_bytes"] = json!(bytes);
    }
    message
}

fn hash(bytes: impl AsRef<[u8]>) -> String {
    hex::encode(Sha256::digest(bytes))
}

fn parse(text: &str) -> Result<Value> {
    zeekagent_domain::strict_json(text).map_err(|_| invalid())
}

/// Look up an original row by its own identity, never by a nested reference.
/// The ownership index is also removed on reclamation. Native-only receipts
/// cannot qualify for a legacy read path by imitating an old JSON shape.
pub(crate) fn original_snapshot(db: &Connection, table: &str, id: &str) -> Result<Value> {
    let mut stmt = db.prepare_cached(
        "SELECT r.entity_json,r.digest FROM zeek_history_owners i
         JOIN zeek_history_rows r ON r.table_name=i.table_name AND r.ordinal=i.ordinal
         WHERE i.table_name=?1 AND i.identity=?2 AND json_extract(r.entity_json,'$.id')=?2",
    )?;
    let mut rows = stmt.query([table, id])?;
    let row = rows.next()?.ok_or_else(Error::missing)?;
    let encoded = row.get_ref(0)?.as_str().map_err(|_| invalid())?;
    if hash(encoded) != row.get_ref(1)?.as_str().map_err(|_| invalid())? {
        return Err(invalid());
    }
    let entity = parse(encoded)?;
    if rows.next()?.is_some() || entity["id"] != id {
        return Err(invalid());
    }
    parse(text(&entity, "snapshot_json")?)
}

/// Read only authenticated, individually bounded source records. The caller
/// owns the offline transaction and decides how to project each resource.
pub(crate) fn retained(
    db: &Connection,
    table: &str,
    mut project: impl FnMut(Value) -> Result<()>,
) -> Result<()> {
    if table == fragments::TABLE {
        return fragments::retained(db, project);
    }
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
    cutover::ready(db)?;
    if backup::marker(db)?.is_some_and(|value|value["stage"]!="activated") || db.prepare_cached(
        "SELECT 1 FROM zeek_history_transfer WHERE stage<>'activated' OR activated_at IS NULL
            OR review_digest IS NULL OR review_json IS NULL OR json_array_length(review_json,'$.blockers') IS NOT 0
         UNION ALL SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM zeek_history_transfer)
            AND (EXISTS(SELECT 1 FROM zeek_history_rows) OR EXISTS(SELECT 1 FROM zeek_history_graph)
                 OR EXISTS(SELECT 1 FROM zeek_history_objects) OR EXISTS(SELECT 1 FROM zeek_history_chunks)
                 OR EXISTS(SELECT 1 FROM zeek_history_stream_chunks))"
    )?.exists([])? {
        return Err(Error::new(409,"dependency_conflict",
            "Review the offline transfer before starting this profile.").details(json!({"reason":"migration_review"})));
    }
    review::check_marker(db, None)
}
