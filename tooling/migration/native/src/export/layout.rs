//! Only fixed, versioned allowlists supply SQL identifiers. Missing tables
//! predating a feature are empty unless a documented conversion creates rows.
use super::{Error, Result, digest, parse};
use rusqlite::Connection;
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

const DERIVED: &[&str] = &[
    "sqlite_sequence",
    "store_migrations",
    "zeek_page_cursors",
    "zeek_list_snapshots",
    "zeek_list_snapshot_items",
    "zeek_hyper_item_totals",
    "zeek_memory_search",
    "zeek_message_search",
    "zeek_memory_search_idx",
    "zeek_memory_search_data",
    "zeek_memory_search_content",
    "zeek_memory_search_docsize",
    "zeek_memory_search_config",
    "zeek_message_search_idx",
    "zeek_message_search_data",
    "zeek_message_search_content",
    "zeek_message_search_docsize",
    "zeek_message_search_config",
];

#[derive(Deserialize)]
pub struct Table {
    pub since: u8,
    pub columns: Vec<String>,
}

pub struct Layout {
    pub revision: u8,
    pub tables: BTreeMap<String, Table>,
    pub protected: BTreeSet<String>,
    pub task_path: bool,
    pub previous_chats: bool,
}

fn missing(table: &str, col: &str, revision: u8) -> bool {
    match (table, col) {
        ("writes", "task_path") => revision < 26,
        ("zeek_hyper_conversations", "title" | "created_at") => revision == 24,
        ("zeek_workspaces", "purpose_revision") => revision < 20,
        (
            "zeek_workspaces",
            "display_name_key"
            | "description"
            | "aliases"
            | "profile_modified_at"
            | "directory_edits"
            | "location_epoch",
        )
        | ("zeek_hyper_inputs", "alias_cutoff" | "profile_edit") => revision < 19,
        _ => false,
    }
}

pub fn versions() -> Value {
    json!({"langgraph":"1.3.3","langgraph-checkpoint":"4.3.2","langgraph-checkpoint-sqlite":"3.2.0"})
}

fn metadata(db: &Connection, name: &str) -> Result<Option<Value>> {
    let mut stmt = db.prepare_cached("SELECT value_json FROM zeek_service_meta WHERE key=?")?;
    let mut rows = stmt.query([name])?;
    let item = rows
        .next()?
        .map(|row| parse(&row.get::<_, String>(0)?))
        .transpose()?;
    if rows.next()?.is_some() {
        return Err(Error::Database);
    }
    Ok(item)
}

fn guards(db: &Connection) -> Result<BTreeSet<String>> {
    if let Some(envelope) = metadata(db, "database_restore")? {
        let report = &envelope["report"];
        let required = [
            "restore_id",
            "created_at",
            "data_directory",
            "backup_directory",
            "backup_sha256",
            "source_revision",
            "restored_revision",
            "rescue_directory",
            "event_epoch",
        ];
        let lists = [
            "held_run_ids",
            "held_job_ids",
            "unknown_operation_ids",
            "reopened_approval_ids",
        ];
        if envelope["state"] != "activated"
            || envelope["schema_version"] != "zeek.restore/1"
            || required
                .iter()
                .any(|k| report[*k].as_str().is_none_or(str::is_empty))
            || lists.iter().any(|k| {
                report[*k]
                    .as_array()
                    .is_none_or(|items| items.iter().any(|v| !v.is_string()))
            })
            || !report["revoked_grants"].is_u64()
            || !report["blocked_configuration_writes"].is_array()
            || report["database_only"] != true
            || digest(report)? != envelope["review_digest"]
        {
            return Err(Error::Review);
        }
    }
    match metadata(db, "restore_pending_run_ids")? {
        None => Ok(BTreeSet::new()),
        Some(Value::Array(items)) => items
            .into_iter()
            .map(|v| v.as_str().map(str::to_owned).ok_or(Error::Review))
            .collect(),
        _ => Err(Error::Review),
    }
}

impl Layout {
    pub fn inspect(db: &Connection) -> Result<Self> {
        let tables: BTreeMap<String, Table> = serde_json::from_str(include_str!("layouts.json"))?;
        let mut present = BTreeSet::new();
        let mut stmt =
            db.prepare("SELECT name,type,sql FROM sqlite_schema WHERE type IN ('table','view')")?;
        let mut rows = stmt.query([])?;
        while let Some(row) = rows.next()? {
            let name: String = row.get(0)?;
            let kind: String = row.get(1)?;
            let sql: String = row.get(2)?;
            if kind != "table"
                || (!DERIVED.contains(&name.as_str()) && !tables.contains_key(&name))
                || (sql.to_ascii_lowercase().starts_with("create virtual table")
                    && !matches!(name.as_str(), "zeek_memory_search" | "zeek_message_search"))
            {
                return Err(Error::Revision);
            }
            present.insert(name);
        }
        let mut revs = db.prepare("SELECT version_num FROM zeek_schema_version")?;
        let mut rows = revs.query([])?;
        let raw: String = rows.next()?.ok_or(Error::Revision)?.get(0)?;
        let revision = raw
            .strip_prefix("current-")
            .and_then(|s| s.parse::<u8>().ok())
            .filter(|n| (10..=26).contains(n))
            .ok_or(Error::Revision)?;
        if rows.next()?.is_some() || raw != format!("current-{revision}") {
            return Err(Error::Revision);
        }
        let mut task_path = false;
        let mut previous_chats = false;
        for (name, spec) in &tables {
            if present.contains(name) != (spec.since <= revision) {
                return Err(Error::Revision);
            }
            if revision < spec.since {
                continue;
            }
            let mut stmt = db.prepare_cached("SELECT name,hidden FROM pragma_table_xinfo(?)")?;
            let mut records = stmt.query([name])?;
            let mut fields = BTreeSet::new();
            while let Some(row) = records.next()? {
                if row.get::<_, i64>(1)? != 0 {
                    return Err(Error::Revision);
                }
                fields.insert(row.get::<_, String>(0)?);
            }
            if fields.iter().any(|n| !spec.columns.contains(n))
                || spec
                    .columns
                    .iter()
                    .any(|n| !fields.contains(n) && !missing(name, n, revision))
            {
                return Err(Error::Revision);
            }
            if name == "writes" {
                task_path = fields.contains("task_path");
            }
            if name == "zeek_hyper_conversations" {
                previous_chats = !fields.contains("title");
                if previous_chats == fields.contains("created_at") {
                    return Err(Error::Revision);
                }
            }
        }
        if db.query_row("PRAGMA integrity_check", [], |r| r.get::<_, String>(0))? != "ok"
            || db.prepare("PRAGMA foreign_key_check")?.exists([])?
        {
            return Err(Error::Database);
        }
        let old = json!({"langgraph":"1.2.14","langgraph-checkpoint":"4.2.0","langgraph-checkpoint-sqlite":"3.1.1"});
        let version = metadata(db, "framework_versions")?.ok_or(Error::Revision)?;
        if version != versions() && (revision == 26 || version != old) {
            return Err(Error::Revision);
        }
        if present.contains("zeek_hyper_item_totals") {
            let inconsistent = if revision < 12 {
                "SELECT 1 FROM zeek_hyper_item_totals LIMIT 1"
            } else {
                "WITH counts AS (SELECT objective_id,count(*) AS total FROM zeek_hyper_work_items GROUP BY objective_id)
                 SELECT 1 FROM counts a FULL JOIN zeek_hyper_item_totals b ON a.objective_id=b.objective_id
                 WHERE a.total IS NOT b.total LIMIT 1"
            };
            if db.prepare(inconsistent)?.exists([])? {
                return Err(Error::Identity);
            }
        }
        let protected = guards(db)?;
        Ok(Self {
            revision,
            tables,
            protected,
            task_path,
            previous_chats,
        })
    }
}
