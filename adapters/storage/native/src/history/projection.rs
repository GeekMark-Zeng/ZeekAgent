//! Project immutable source entities through explicit adapters. No column,
//! table identifier, SQL fragment or executable comes from the archive.
use std::{collections::BTreeSet, path::Path};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::json;

use super::{
    hash, invalid,
    package::{Manifest, location},
    parse, text,
};
use crate::{
    Result,
    conversations::{messages, workspaces},
};

pub(super) const DIRECT: &[&str] = &[
    "zeek_workspaces",
    "zeek_workspace_aliases",
    "zeek_sessions",
    "zeek_turns",
    "zeek_graph_threads",
    "zeek_config_snapshots",
    "zeek_runs",
    "zeek_developments",
    "zeek_development_executions",
    "zeek_jobs",
    "zeek_snapshots",
    "zeek_working_copies",
    "zeek_workspace_job_owners",
    "zeek_artifacts",
    "zeek_messages",
    "zeek_message_versions",
    "zeek_session_messages",
    "zeek_fork_anchors",
    "zeek_copy_snapshot_cursors",
    "zeek_fork_previews",
    "zeek_share_previews",
    "zeek_replay_previews",
    "zeek_development_baselines",
    "zeek_changesets",
    "zeek_changeset_files",
    "zeek_invocations",
    "zeek_attempts",
    "zeek_message_streams",
    "zeek_usage_records",
    "zeek_contexts",
    "zeek_context_summaries",
    "zeek_operations",
    "zeek_operation_resolutions",
    "zeek_approvals",
    "zeek_grants",
    "zeek_processes",
    "zeek_run_inputs",
    "zeek_run_questions",
    "zeek_run_continuations",
    "zeek_retention_pins",
    "zeek_events",
];

fn expression(table: &str, field: &str) -> Option<String> {
    match (table,field) {
        ("zeek_sessions","permission_revision")|("zeek_session_messages","link_seq"|"context_visible")
            |("zeek_message_versions","token_count")=>None,
        ("zeek_operations","created_at"|"updated_at"|"generation")=>
            Some(format!("json_extract(json_extract(entity_json,'$.snapshot_json'),'$.{field}')")),
        // Legacy terminal operations retained their worker token for audit.
        // Keep it only in the immutable source row, never as a new active claim.
        ("zeek_operations","claim_token")=>Some(
            "CASE WHEN json_extract(entity_json,'$.status')='running'
              THEN json_extract(entity_json,'$.claim_token') END".into()),
        ("zeek_processes","working_copy_id")=>Some(
            "(SELECT json_extract(o.snapshot_json,'$.execution_context.working_copy_id')
              FROM zeek_operations o WHERE o.id=json_extract(entity_json,'$.operation_id'))".into()),
        ("zeek_run_questions","snapshot_json")=>Some(
            "json_set(entity_json,'$.input_schema',json(json_extract(entity_json,'$.input_schema')))".into()),
        ("zeek_events","epoch")=>Some("(SELECT epoch FROM native_profile WHERE id=1)".into()),
        _=>Some(format!("json_extract(entity_json,'$.{field}')"))
    }
}

fn project_table(db: &Connection, table: &str, expected: u64) -> Result<()> {
    let mut stmt = db.prepare("SELECT name FROM pragma_table_info(?) ORDER BY cid")?;
    let columns = stmt
        .query_map([table], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    if columns.is_empty() {
        return Err(invalid());
    }
    let mut names = vec![];
    let mut values = vec![];
    for field in columns {
        if let Some(sql) = expression(table, &field) {
            names.push(field);
            values.push(sql);
        }
    }
    let sql = format!(
        "INSERT INTO {table}({}) SELECT {} FROM zeek_history_rows WHERE table_name=?1 ORDER BY ordinal",
        names.join(","),
        values.join(",")
    );
    if db.execute(&sql, [table])? as u64 != expected {
        return Err(invalid());
    }
    Ok(())
}

fn index_messages(db: &Connection) -> Result<()> {
    let mut stmt =
        db.prepare("SELECT search_id,snapshot_json FROM zeek_message_versions ORDER BY search_id")?;
    let mut rows = stmt.query([])?;
    let mut add = db.prepare_cached("INSERT INTO zeek_message_search(rowid,tokens) VALUES(?,?)")?;
    let mut count =
        db.prepare_cached("UPDATE zeek_message_versions SET token_count=? WHERE search_id=?")?;
    while let Some(row) = rows.next()? {
        let id: i64 = row.get(0)?;
        let snapshot = parse(&row.get::<_, String>(1)?)?;
        let tokens = messages::tokens(&messages::text(&snapshot)?);
        add.execute(params![id, tokens.join(" ")])?;
        count.execute(params![tokens.len(), id])?;
    }
    if db.prepare_cached(
        "SELECT 1 FROM zeek_messages m LEFT JOIN zeek_message_versions v
          ON v.message_id=m.id AND v.version=m.version
         WHERE v.message_id IS NULL OR json_extract(v.snapshot_json,'$.content_digest') IS NOT m.content_digest
           OR json_extract(v.snapshot_json,'$.session_id') IS NOT m.owner_session_id
           OR json_extract(v.snapshot_json,'$.role') IS NOT m.role LIMIT 1"
    )?.exists([])?{return Err(invalid());}
    Ok(())
}

fn idempotency(db: &Connection) -> Result<()> {
    let mut rows=db.prepare(
        "SELECT entity_json FROM zeek_history_rows WHERE table_name='zeek_idempotency' ORDER BY ordinal"
    )?;
    let mut tx = rows.query([])?;
    let mut add=db.prepare_cached(
        "INSERT INTO zeek_idempotency(method,normalized_path,key,request_hash,response_json,created_at)
         VALUES(?,?,?,?,?,?)"
    )?;
    while let Some(row) = tx.next()? {
        let record = parse(&row.get::<_, String>(0)?)?;
        let response = parse(text(&record, "response_json")?)?;
        let headers = response["headers"].as_object();
        let header = |name: &str| {
            headers?
                .iter()
                .find(|(key, _)| key.eq_ignore_ascii_case(name))?
                .1
                .as_str()
        };
        let etag = header("etag").and_then(|v| v.trim_matches('"').parse::<i64>().ok());
        let status = response["status_code"]
            .as_u64()
            .filter(|v| (100..600).contains(v))
            .ok_or_else(invalid)?;
        let data = json!({"status":status,"body":response["body"],"version":etag,"location":header("location")});
        add.execute(params![
            text(&record, "method")?,
            text(&record, "normalized_path")?,
            text(&record, "key")?,
            text(&record, "request_hash")?,
            data.to_string(),
            text(&record, "created_at")?
        ])?;
    }
    Ok(())
}

fn roots(
    db: &Connection,
    manifest: &Manifest,
    profile: &Path,
    blockers: &mut BTreeSet<String>,
) -> Result<()> {
    let mut workspace =
        db.prepare_cached("SELECT canonical_root,root_identity FROM zeek_workspaces WHERE id=?")?;
    let mut bind=db.prepare_cached(
        "INSERT INTO zeek_history_identities(workspace_id,legacy_identity,status,native_identity) VALUES(?,?,?,?)"
    )?;
    for saved in &manifest.entities.identities {
        let id = text(saved, "workspace_id")?;
        let status = text(saved, "status")?;
        let (name, raw): (String, String) =
            workspace.query_row([id], |r| Ok((r.get(0)?, r.get(1)?)))?;
        if saved["canonical_root"] != name {
            return Err(invalid());
        }
        let original = parse(&raw)?;
        let mut current = None;
        if status == "available" {
            let identity = json!({"device":saved["device"],"inode":saved["inode"]});
            let old_number = original["device"].as_u64().ok_or_else(invalid)?;
            let device = if cfg!(windows) {
                old_number & u32::MAX as u64
            } else {
                old_number
            };
            if identity["device"] != device || identity["inode"] != original["inode"] {
                return Err(invalid());
            }
            let root = location(Path::new(&name), false);
            match root {
                Ok(root)
                    if !profile.starts_with(&root)
                        && !root.starts_with(profile)
                        && workspaces::identity(&root).ok().as_ref() == Some(&identity) =>
                {
                    let state = identity.to_string();
                    db.execute(
                        "UPDATE zeek_workspaces SET root_identity=? WHERE id=?",
                        [&state, id],
                    )?;
                    current = Some(state);
                }
                _ => {
                    blockers.insert("workspace_identity_changed".into());
                }
            }
        } else if status != "deleted" {
            blockers.insert("workspace_unavailable".into());
        }
        bind.execute(params![id, raw, status, current])?;
    }
    if db.prepare_cached(
        "SELECT 1 FROM zeek_workspaces w LEFT JOIN zeek_history_identities i ON w.id=i.workspace_id
         WHERE i.workspace_id IS NULL LIMIT 1"
    )?.exists([])? {return Err(invalid());}
    Ok(())
}

pub(super) fn require_current_roots(db: &Connection, target: &Path) -> Result<()> {
    require_disjoint_roots(db, &[target])
}

pub(super) fn require_disjoint_roots(db: &Connection, targets: &[&Path]) -> Result<()> {
    let mut q = db.prepare(
        "SELECT w.canonical_root,w.root_identity FROM zeek_workspaces w WHERE w.deleted_at IS NULL",
    )?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let root = location(Path::new(&row.get::<_, String>(0)?), false)?;
        if targets
            .iter()
            .any(|target| target.starts_with(&root) || root.starts_with(target))
            || workspaces::identity(&root).map_err(|_| invalid())?
                != parse(&row.get::<_, String>(1)?)?
        {
            return Err(invalid().details(json!({"check":"workspace_identity_changed"})));
        }
    }
    Ok(())
}

fn runs(db: &Connection, blockers: &mut BTreeSet<String>) -> Result<()> {
    let mut q=db.prepare(
        "SELECT r.id,r.session_id,r.config_snapshot_id,r.status,c.digest,c.snapshot_json,r.snapshot_json,g.source
         FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
          JOIN zeek_history_graph g ON g.owner=r.session_id AND g.kind='run' AND g.resource_id=r.id"
    )?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let session: String = row.get(1)?;
        let config_id: String = row.get(2)?;
        let status: String = row.get(3)?;
        let source: String = row.get(4)?;
        let raw: String = row.get(5)?;
        let run = parse(&row.get::<_, String>(6)?)?;
        let graph = parse(
            std::str::from_utf8(row.get_ref(7)?.as_blob().map_err(|_| invalid())?)
                .map_err(|_| invalid())?,
        )?;
        if graph["snapshot"] != run
            || run["config_digest"] != source
            || run["id"] != id
            || run["session_id"] != session
            || run["status"] != status
        {
            return Err(invalid());
        }
        let held = !matches!(status.as_str(), "succeeded" | "failed" | "cancelled")
            || graph["requires_review"] == true;
        let reason = held.then_some("legacy_boundary");
        if held {
            blockers.insert("legacy_execution_requires_review".into());
        }
        db.prepare_cached(
            "INSERT INTO zeek_history_runs(run_id,session_id,config_id,source_digest,config_bytes_digest,held,held_reason)
             VALUES(?,?,?,?,?,?,?)"
        )?.execute(params![id,session,config_id,source,hash(raw),held,reason])?;
    }
    if db.prepare_cached(
        "SELECT 1 FROM zeek_runs r LEFT JOIN zeek_history_runs h ON r.id=h.run_id WHERE h.run_id IS NULL LIMIT 1"
    )?.exists([])?{return Err(invalid());}
    db.execute(
        "INSERT INTO zeek_history_jobs(job_id,held)
         SELECT id,status NOT IN ('succeeded','failed','cancelled') FROM zeek_jobs",
        [],
    )?;
    for (sql, block) in [
        (
            "SELECT 1 FROM zeek_history_jobs WHERE held=1",
            "interrupted_jobs",
        ),
        (
            "SELECT 1 FROM zeek_operations WHERE status IN ('unknown','running')",
            "unsettled_effects",
        ),
        (
            "SELECT 1 FROM zeek_processes WHERE status NOT IN ('exited','failed')",
            "unsettled_processes",
        ),
        (
            "SELECT 1 FROM zeek_approvals WHERE status='pending'",
            "pending_approvals",
        ),
    ] {
        if db.prepare_cached(sql)?.exists([])? {
            blockers.insert(block.into());
        }
    }
    Ok(())
}

pub(super) fn materialize(
    db: &Connection,
    manifest: &Manifest,
    profile: &Path,
) -> Result<BTreeSet<String>> {
    let mut blockers = BTreeSet::new();
    for table in DIRECT {
        let count = *manifest.entities.counts.get(*table).ok_or_else(invalid)?;
        project_table(db, table, count)
            .map_err(|_| invalid().details(json!({"check":"legacy_table","table":table})))?;
    }
    super::fragments::project(
        db,
        *manifest
            .entities
            .counts
            .get(super::fragments::TABLE)
            .ok_or_else(invalid)?,
    )
    .map_err(super::stage("fragment_owners"))?;
    idempotency(db).map_err(super::stage("idempotency"))?;
    db.execute("UPDATE zeek_sessions AS s SET context_revision=(
         SELECT max(c.version) FROM zeek_contexts c WHERE c.session_id=s.id
       ) WHERE EXISTS(SELECT 1 FROM zeek_contexts c WHERE c.session_id=s.id AND c.version>s.context_revision)",[])?;
    // Old forks kept all visible rows. Only a verified parent link and
    // immutable main-agent version may reenter an inherited model context.
    if db.execute(
        "UPDATE zeek_session_messages AS l SET context_visible=0 WHERE l.inherited_from IS NOT NULL
          AND NOT EXISTS(
            SELECT 1 FROM zeek_sessions s JOIN zeek_messages m ON m.id=l.message_id
             JOIN zeek_message_versions v ON m.id=v.message_id AND v.version=l.frozen_version
             JOIN zeek_retention_pins p ON p.owner_kind='session' AND p.owner_id=s.id
                AND p.target_kind='message_version' AND p.target_id=m.id||':'||v.version
             WHERE s.id=l.session_id AND s.parent_session_id=l.inherited_from
               AND json_extract(v.snapshot_json,'$.id')=m.id
               AND json_extract(v.snapshot_json,'$.session_id')=m.owner_session_id
               AND json_extract(v.snapshot_json,'$.version')=l.frozen_version
               AND (m.invocation_id IS NULL OR EXISTS(SELECT 1 FROM zeek_invocations i WHERE i.id=m.invocation_id))
          )",[]
    )?>0{blockers.insert("unverifiable_fork_context".into());}
    db.execute("UPDATE zeek_session_messages SET context_visible=0 WHERE inherited_from IS NOT NULL
        AND message_id IN (SELECT m.id FROM zeek_messages m JOIN zeek_invocations i ON m.invocation_id=i.id
                            WHERE i.parent_id IS NOT NULL)",[])?;
    roots(db, manifest, profile, &mut blockers).map_err(super::stage("identity"))?;
    blockers.extend(
        crate::configuration::import_history(db, profile).map_err(super::stage("configuration"))?,
    );
    // File reservations must point at a unique entry in an authenticated
    // manifest. A lower-cased path key alone cannot identify an old write.
    crate::execution::legacy::retain_manifests(db, profile)
        .map_err(super::stage("snapshot_inventory"))?;
    blockers.extend(crate::delegations::import_history(db).map_err(super::stage("delegations"))?);
    blockers
        .extend(crate::workflows::import_history(db, profile).map_err(super::stage("workflows"))?);
    blockers.extend(crate::memory::import_history(db).map_err(super::stage("memory"))?);
    blockers.extend(crate::hyper::import_history(db).map_err(super::stage("hyper"))?);
    blockers.extend(
        crate::inference::direct::history::import_history(db)
            .map_err(super::stage("model_routes"))?,
    );
    index_messages(db).map_err(super::stage("message_index"))?;
    runs(db, &mut blockers).map_err(super::stage("runs"))?;
    Ok(blockers)
}

pub(crate) fn legacy_config(
    db: &Connection,
    run_id: &str,
    source_digest: &str,
    raw: &str,
) -> Result<bool> {
    let row:Option<(String,String)>=db.prepare_cached(
        "SELECT h.source_digest,h.config_bytes_digest FROM zeek_history_runs h JOIN zeek_runs r
            ON r.id=h.run_id AND r.session_id=h.session_id AND r.config_snapshot_id=h.config_id WHERE r.id=?"
    )?.query_row([run_id],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    match row {
        Some((digest, raw_hash)) if digest == source_digest && hash(raw) == raw_hash => Ok(true),
        Some(_) => Err(invalid()),
        None => Ok(false),
    }
}
