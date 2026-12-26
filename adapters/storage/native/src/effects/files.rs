//! The before and intended after bytes commit before the atomic replacement.
use super::{Owner, authority, conflict, get};
use crate::{
    Call, Error, Result,
    artifacts::{PreparedOutput, attach},
    execution::Lease,
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::{collections::BTreeSet, path::PathBuf};

pub struct FileIntent {
    pub operation_id: String,
    pub path: String,
    pub fingerprint: [u8; 32],
    pub before: Option<PreparedOutput>,
    pub after: Option<PreparedOutput>,
    pub created_parents: Vec<String>,
    pub staging_path: Option<String>,
}

fn stale() -> Error {
    conflict("The file intent no longer matches its admitted operation.")
}

fn canonical(raw: &str) -> Result<PathBuf> {
    let path = if cfg!(windows) {
        let normalized = raw.replace('/', "\\");
        PathBuf::from(
            normalized
                .strip_prefix(r"\\?\")
                .unwrap_or(&normalized)
                .to_lowercase(),
        )
    } else {
        PathBuf::from(raw)
    };
    if !path.is_absolute()
        || path
            .components()
            .any(|item| matches!(item, std::path::Component::ParentDir))
    {
        return Err(stale());
    }
    Ok(path)
}

/// Project all other developments' claims into this workspace. A workspace
/// ID cannot narrow a real path: separately registered roots may nest, and
/// an external file may have become part of a newly registered project.
pub(super) fn foreign_claims(db: &Connection, lease: &Lease) -> Result<BTreeSet<String>> {
    let workspace = lease.workspace_id.as_deref().ok_or_else(stale)?;
    let development = lease.configuration["development_id"]
        .as_str()
        .ok_or_else(stale)?;
    let root: String = db
        .prepare_cached("SELECT canonical_root FROM zeek_workspaces WHERE id=?")?
        .query_row([workspace], |r| r.get(0))?;
    let root = canonical(&root)?;
    let mut owners=db.prepare_cached(
        "SELECT w.canonical_root,x.path_key FROM zeek_write_owners x
         JOIN zeek_workspaces w ON w.id=x.workspace_id WHERE x.development_id<>?1
         UNION ALL
         SELECT w.canonical_root,'*' FROM zeek_processes p
         JOIN zeek_working_copies c ON c.id=p.working_copy_id
         JOIN zeek_workspaces w ON w.id=c.workspace_id
         JOIN zeek_operations o ON o.id=p.operation_id JOIN zeek_runs r ON r.id=o.run_id
         WHERE (p.status IN ('running','starting','stopping','recovery_required') OR o.status='unknown')
           AND json_extract(o.snapshot_json,'$.normalized_action.kind')='host_command'
           AND json_extract(r.snapshot_json,'$.development_id') IS NOT ?1"
    )?;
    let mut claims = BTreeSet::new();
    for row in owners.query_map([development], |r| {
        Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
    })? {
        let (origin, key) = row?;
        let target = if let Some(external) = key.strip_prefix(":external:") {
            canonical(external)?
        } else {
            let mut location = canonical(&origin)?;
            if !matches!(key.as_str(), "*" | ".") {
                let relative = PathBuf::from(key);
                if relative
                    .components()
                    .any(|c| !matches!(c, std::path::Component::Normal(_)))
                {
                    return Err(stale());
                }
                location.push(relative);
            }
            location
        };
        if root.starts_with(&target) {
            return Ok(BTreeSet::from(["*".into()]));
        }
        if let Ok(path) = target.strip_prefix(&root) {
            claims.insert(path.to_str().ok_or_else(stale)?.replace('\\', "/"));
        }
    }
    Ok(claims)
}

pub(super) fn require_host_owner(db: &Connection, lease: &Lease) -> Result<()> {
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_write_owners WHERE workspace_id=? AND development_id=? AND path_key='*'"
    )?.exists(params![lease.workspace_id,lease.configuration["development_id"].as_str()])?
        || !foreign_claims(db,lease)?.is_empty()
    {
        return Err(stale());
    }
    Ok(())
}

pub(super) fn reserve(db: &Connection, lease: &Lease, path: &str, op: &str) -> Result<bool> {
    let workspace = lease.workspace_id.as_deref().ok_or_else(stale)?;
    let dev = lease.configuration["development_id"]
        .as_str()
        .ok_or_else(stale)?;
    let key = if cfg!(windows) {
        path.to_lowercase()
    } else {
        path.to_string()
    };
    if foreign_claims(db, lease)?.iter().any(|other| {
        key == "*"
            || other == "*"
            || key == *other
            || key
                .strip_prefix(other)
                .is_some_and(|tail| tail.starts_with('/'))
            || other
                .strip_prefix(&key)
                .is_some_and(|tail| tail.starts_with('/'))
    }) {
        return Ok(false);
    }
    // Keep the first actual write as owner through later attempts.
    db.execute(
        "INSERT INTO zeek_write_owners(workspace_id,path_key,development_id,operation_id)
        VALUES(?,?,?,?) ON CONFLICT(workspace_id,path_key) DO NOTHING",
        params![workspace, key, dev, op],
    )?;
    Ok(true)
}

pub fn save_file_intent(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    input: FileIntent,
) -> Result<()> {
    authority(db, req, lease, &input.operation_id)?;
    let op = get(db, &input.operation_id)?;
    let action = &op["normalized_action"];
    let before = input.before.as_ref().map(PreparedOutput::digest);
    let after = input.after.as_ref().map(PreparedOutput::digest);
    if op["target"]["command_publication_id"].is_string()
        && (op["target"]["before_digest"] != json!(before)
            || op["target"]["after_digest"] != json!(after))
    {
        return Err(stale());
    }
    crate::delegations::verify_publication(db, lease, &op, &input.path, before, after)?;
    let valid = match action["tool"].as_str() {
        Some("write_file") => after.is_some(),
        Some("edit_file") => before.is_some() && after.is_some(),
        Some("delete_file") => before.is_some() && after.is_none(),
        _ => false,
    };
    if !valid
        || op["target"]["path"] != input.path
        || action["arguments"]["path"] != input.path
        || action["arguments"]["expected_digest"] != json!(before)
        || action["request_digest"] != format!("sha256:{}", hex::encode(input.fingerprint))
    {
        return Err(stale());
    }
    for (side, part) in [
        ("before", input.before.as_ref()),
        ("after", input.after.as_ref()),
    ] {
        if let Some(bytes) = part {
            attach(
                db,
                req,
                Owner::Run(lease),
                bytes,
                json!({"operation_id":input.operation_id,"file_state":side,"path":input.path}),
            )?;
        }
    }
    db.execute("INSERT INTO zeek_file_intents(operation_id,path,before_digest,after_digest,before_artifact_id,
        after_artifact_id,recovery_json) VALUES(?,?,?,?,?,?,?)",
        params![input.operation_id,input.path,before,after,input.before.as_ref().map(PreparedOutput::id),
            input.after.as_ref().map(PreparedOutput::id),
            json!({"created_parents":input.created_parents,"staging_path":input.staging_path}).to_string()])?;
    Ok(())
}

pub fn file_result(db: &Connection, operation: &str) -> Result<Value> {
    let op = get(db, operation)?;
    let result=db.prepare_cached(
        "SELECT path,before_digest,after_digest,before_artifact_id,after_artifact_id
         FROM zeek_file_intents WHERE operation_id=?"
    )?.query_row([operation],|row|{
        let before=row.get::<_,Option<String>>(1)?;
        let after=row.get::<_,Option<String>>(2)?;
        let state=if before.is_none(){"created"}else if after.is_none(){"deleted"}else{"updated"};
        Ok(json!({"status":state,"operation_id":operation,"path":row.get::<_,String>(0)?,
            "before_digest":before,"digest":after,"before_artifact_id":row.get::<_,Option<String>>(3)?,
            "after_artifact_id":row.get::<_,Option<String>>(4)?}))
    })?;
    if result["path"] != op["target"]["path"] {
        return Err(stale());
    }
    if op["normalized_action"]["kind"] == "external_file" {
        return Ok(json!({
            "status":"succeeded","operation_id":operation,"path":result["path"],
            "root_path":op["target"]["root"],"digest":result["digest"],
            "before_file_artifact_id":result["before_artifact_id"],
            "after_file_artifact_id":result["after_artifact_id"],
        }));
    }
    Ok(result)
}
