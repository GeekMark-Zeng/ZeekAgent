//! An unfinished native backup stays read-only until every eligible run
//! has an authenticated boundary and the original writer is safely fenced.
use std::collections::BTreeSet;
use std::fs::File;
use std::path::{Path, PathBuf};

use crate::history::{
    cutover, hash, invalid, package::location, projection, review, stage, text, transfer,
};
use crate::{
    Call, Result, conversations::workspaces, execution, profile, profile::Profile, utc_now,
};
use rusqlite::{Connection, TransactionBehavior, params};
use serde_json::{Value, json};

use super::{DATABASE, Header};
mod lineage;

fn denied() -> crate::Error {
    stage("backup_ownership")(invalid())
}

fn identity(root: &Path, logical: &Path, file: &File) -> Result<String> {
    Ok(hash(serde_json::to_vec(&json!([
        "zeekagent.backup-owner.v1",
        logical,
        workspaces::identity(root).map_err(|_| denied())?,
        cutover::file_identity(file)?
    ]))?))
}

// This is an inexpensive startup change detector for the retired file.
// The transfer itself always recomputes the complete authenticated inventory.
fn retired_stamp(file: &File) -> Result<String> {
    let attributes = file.metadata().map_err(|_| denied())?;
    let modified = attributes
        .modified()
        .map_err(|_| denied())?
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|_| denied())?;
    Ok(hash(serde_json::to_vec(&json!([
        "zeekagent.retired-file.v1",
        attributes.len(),
        modified.as_secs(),
        modified.subsec_nanos()
    ]))?))
}

fn pin_source(root: &Path, origin: &Value) -> Result<File> {
    let file = cutover::pin_database(&root.join(DATABASE))?;
    if origin["source_identity"] != identity(root, root, &file)?
        || (origin.get("retired_stamp").is_some()
            && origin["retired_stamp"] != retired_stamp(&file)?)
    {
        return Err(denied());
    }
    Ok(file)
}

// Only a fully activated generation can participate. An in-progress
// cutover can still be backed up for inspection without signing a handoff.
pub(super) fn provenance(db: &Connection, root: &Path) -> Result<(Option<String>, Vec<File>)> {
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_runs WHERE status IN ('paused','waiting_input','waiting_approval')",
        )?
        .exists([])?
        || !cutover::transferable(db)?
    {
        return Ok((None, Vec::new()));
    }
    let pins = lineage::pin(db, root, true)?;
    let file = super::regular(&root.join(DATABASE))?;
    Ok((Some(identity(root, root, &file)?), pins))
}

pub(super) fn origin(
    db: &Connection,
    header: &Header,
    root: &Path,
    target: &Path,
) -> Result<Option<Value>> {
    let Some(source) = &header.source_identity else {
        return Ok(None);
    };
    let file = super::regular(&root.join("candidate.sqlite"))?;
    let mut origin = json!({
        "source_identity":source, "source_epoch":header.epoch,
        "source_contents":hash(serde_json::to_vec(&header.files)?),
        "target_identity":identity(root,target,&file)?, "prepared":[]
    });
    // The old review is still present in the authenticated database. Save
    // its retired owners before the new review replaces the old row.
    let inherited = lineage::predecessors(db)?;
    if !inherited.is_empty() {
        origin["ancestors"] = Value::Array(inherited);
    }
    Ok(Some(origin))
}

fn parent(target: &Path) -> Result<PathBuf> {
    let name = target
        .file_name()
        .and_then(|s| s.to_str())
        .and_then(|s| s.strip_suffix(".recovered"))
        .filter(|s| !s.is_empty())
        .ok_or_else(denied)?;
    location(&target.with_file_name(name), false).map_err(|_| denied())
}

fn bind(db: &Connection, root: &Path, report: &Value) -> Result<PathBuf> {
    let epoch: String = db.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
        r.get(0)
    })?;
    let origin = &report["origin"];
    let file = super::regular(&root.join(DATABASE))?;
    if origin["target_identity"] != identity(root, root, &file)?
        || report["epoch"] != epoch
        || text(origin, "source_epoch")? == epoch
    {
        return Err(denied());
    }
    parent(root)
}

fn guard(report: &Value) -> Result<String> {
    Ok(hash(serde_json::to_vec(&json!([
        "zeekagent.native-resume.v1",
        report["origin"],
        report["projection_sha256"],
        report["backup_sha256"],
        report["epoch"]
    ]))?))
}

pub(in crate::history) fn protected_roots(db: &Connection) -> Result<Vec<PathBuf>> {
    let Some(status) = super::marker(db)? else {
        return Ok(Vec::new());
    };
    let report = &status["review"];
    if report.get("owner_fence").is_none() {
        return Ok(Vec::new());
    }
    // Use SQLite's actual file location, never the name of a retained
    // resource or a location supplied in the backup.
    let directory = db
        .path()
        .and_then(|p| Path::new(p).parent())
        .ok_or_else(denied)?;
    let mut root = bind(db, &location(directory, false)?, report)?;
    let mut roots = vec![root.clone()];
    for _ in lineage::inherited(report)? {
        root = parent(&root)?;
        roots.push(root.clone());
    }
    Ok(roots)
}

pub(super) fn valid_fence(report: &Value, active: bool) -> Result<bool> {
    let prepared = report["origin"]["prepared"]
        .as_array()
        .is_some_and(|r| !r.is_empty());
    if active && prepared {
        return Ok(report["owner_fence"] == guard(report)?);
    }
    Ok(report.get("owner_fence").is_none())
}

/// Only the fixed sibling determined by this physical directory may be
/// opened, never a path supplied by a database field.
pub(crate) fn attach(profile: &mut Profile, db: &Connection) -> Result<()> {
    let Some(status) = super::marker(db)? else {
        return Ok(());
    };
    let report = &status["review"];
    if report.get("owner_fence").is_none() {
        return Ok(());
    }
    profile
        .switch_pins
        .extend(lineage::pin(db, &profile.root, false)?);
    Ok(())
}

struct Source {
    directory: PathBuf,
    _lock: File,
    file: File,
    _marker: Option<File>,
    _predecessors: Vec<File>,
    prepared: Vec<Value>,
}

fn source(
    db: &Connection,
    profile: &Profile,
    actual: &Path,
    report: &Value,
    activating: bool,
) -> Result<Source> {
    let root = bind(db, &profile.root, report)?;
    if location(actual, false)? != root || !profile::plain(&root.join("service.lock"), false)? {
        return Err(denied());
    }
    let origin = &report["origin"];
    let file = pin_source(&root, origin)?;
    let lock = profile::service_lock(&root)?;
    super::closed(&root)?;
    // A crash after installing the fence and before committing the
    // activation is repaired only by repeating this exact operation.
    let marker = if profile::plain(&root.join("restore.pending.json"), false)? {
        if !activating {
            return Err(denied());
        }
        Some(cutover::fence(&root, &guard(report)?, false)?)
    } else {
        None
    };
    let contents = super::inventory_of(&root, marker.is_some())?;
    if origin["source_contents"] != hash(serde_json::to_vec(&contents)?) {
        return Err(denied());
    }
    let original = Profile::reader(&root.join(DATABASE))?;
    crate::store::verify_layout(&original)?;
    crate::history::ready(&original)?;
    if !original
        .prepare_cached("SELECT 1 FROM native_profile WHERE id=1 AND epoch=?")?
        .exists([text(origin, "source_epoch")?])?
    {
        return Err(denied());
    }
    if lineage::predecessors(&original)? != lineage::inherited(report)? {
        return Err(denied());
    }
    let predecessors = lineage::pin(&original, &root, true)?;
    let prepared = match super::marker(&original)? {
        Some(saved) if saved["review"]["owner_fence"].is_string() => {
            saved["review"]["origin"]["prepared"]
                .as_array()
                .ok_or_else(denied)?
                .clone()
        }
        _ => vec![],
    };
    let mut protected = protected_roots(&original)?;
    protected.extend([profile.root.clone(), root.clone()]);
    projection::require_disjoint_roots(
        db,
        &protected.iter().map(PathBuf::as_path).collect::<Vec<_>>(),
    )?;
    Ok(Source {
        directory: root,
        _lock: lock,
        file,
        _marker: marker,
        _predecessors: predecessors,
        prepared,
    })
}

pub(super) fn remaining(db: &Connection, report: &Value) -> Result<BTreeSet<String>> {
    let mut issues = super::blockers(db)?;
    let Some(origin) = report.get("origin") else {
        return Ok(issues);
    };
    let prepared = origin["prepared"].as_array().ok_or_else(denied)?;
    if prepared.is_empty() {
        return Ok(issues);
    }
    let mut runs = BTreeSet::new();
    let mut approvals = BTreeSet::new();
    for item in prepared {
        if !runs.insert(text(item, "run_id")?) {
            return Err(denied());
        }
        if !item["approval_id"].is_null() && !approvals.insert(text(item, "approval_id")?) {
            return Err(denied());
        }
        execution::restore::verify(
            db,
            item,
            text(origin, "source_epoch")?,
            text(report, "epoch")?,
        )?;
    }
    if runs.len()
        == db.query_row(
            "SELECT count(*) FROM zeek_runs WHERE status NOT IN ('succeeded','failed','cancelled')",
            [],
            |r| r.get::<_, usize>(0),
        )?
    {
        issues.remove("unfinished_execution");
    }
    if approvals.len()
        == db.query_row(
            "SELECT count(*) FROM zeek_approvals WHERE status='pending'",
            [],
            |r| r.get::<_, usize>(0),
        )?
    {
        issues.remove("pending_approvals");
    }
    issues.insert("source_ownership".to_owned());
    Ok(issues)
}

fn profile_at(target: &Path) -> Result<Profile> {
    let root = location(target, false)?;
    if !profile::plain(&root.join(DATABASE), false)? {
        return Err(denied());
    }
    Profile::claim(root)
}

fn replace(db: &Connection, expected: &str, report: &Value, active: bool) -> Result<()> {
    let body = report.to_string();
    let activated = active.then(utc_now);
    if db.execute(
        "UPDATE zeek_backup_review SET review_json=?,review_digest=?,activated_at=?
        WHERE id=1 AND review_digest=? AND activated_at IS NULL",
        params![body, hash(&body), activated, expected],
    )? != 1
    {
        return Err(denied());
    }
    Ok(())
}

pub fn prepare_backup_resume(
    original: &Path,
    target: &Path,
    expected: &str,
    session: &str,
    run: &str,
    operator: &str,
) -> Result<Value> {
    let operator = operator.trim();
    if operator.is_empty() || operator.len() > 128 || operator.chars().any(char::is_control) {
        return Err(denied());
    }
    let profile = profile_at(target)?;
    let mut db = transfer::open(&profile)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    cutover::independent(&tx)?;
    let mut report = super::verify(&tx, &profile.root, expected)?;
    let issues: BTreeSet<String> = serde_json::from_value(report["blockers"].clone())?;
    if !issues.contains("unfinished_execution")
        || issues.iter().any(|s| {
            !matches!(
                s.as_str(),
                "unfinished_execution" | "pending_approvals" | "source_ownership"
            )
        })
    {
        return Err(denied());
    }
    let owner = source(&tx, &profile, original, &report, false)?;
    report["origin"]["retired_stamp"] = json!(retired_stamp(&owner.file)?);
    let mut req = Call::new("prepareNativeResume");
    req.epoch = text(&report, "epoch")?.to_owned();
    let prior = text(&report["origin"], "source_epoch")?;
    let mut item = execution::restore::prepare(&tx, &req, prior, session, run, &owner.prepared)
        .map_err(stage("backup_boundary"))?;
    item["operator_sha256"] = json!(hash(operator));
    item["prior_review_sha256"] = json!(expected);
    item["prepared_at"] = json!(req.now);
    report["origin"]["prepared"]
        .as_array_mut()
        .ok_or_else(denied)?
        .push(item);
    report["blockers"] = json!(remaining(&tx, &report)?);
    review::integrity(&tx)?;
    report["projection_sha256"] = json!(review::backup_digest(&tx)?);
    replace(&tx, expected, &report, false)?;
    tx.commit()?;
    super::marker(&db)?.ok_or_else(denied)
}

pub fn activate_backup(original: &Path, target: &Path, expected: &str) -> Result<Value> {
    let profile = profile_at(target)?;
    let mut db = transfer::open(&profile)?;
    cutover::independent(&db)?;
    let summary = super::marker(&db)?.ok_or_else(denied)?;
    if summary["stage"] != "review"
        || summary["review_sha256"] != expected
        || summary["review"]["blockers"] != json!(["source_ownership"])
        || summary["review"]["origin"]["prepared"]
            .as_array()
            .is_none_or(Vec::is_empty)
    {
        return Err(denied());
    }
    crate::providers::verify_history_credentials(&db).map_err(stage("credentials"))?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let mut report = super::verify(&tx, &profile.root, expected)?;
    if report["blockers"] != json!(["source_ownership"]) {
        return Err(denied());
    }
    let owner = source(&tx, &profile, original, &report, true)?;
    let stamp = guard(&report)?;
    report["owner_fence"] = json!(stamp);
    report["blockers"] = json!([]);
    replace(&tx, expected, &report, true)?;
    crate::history::ready(&tx)?;
    // Installing the fence is the last step before local commit. Either
    // both sides stay offline or exactly the independently reviewed one starts.
    let _marker = cutover::fence(&owner.directory, &stamp, true)?;
    tx.commit()?;
    super::marker(&db)?.ok_or_else(denied)
}
