//! Only a stopped service can own this directory. No current profile can be
//! overwritten and each stage resumes only against the same sealed package.
use super::{
    hash, invalid,
    package::{Package, location, verify_files},
    parse, projection, review, stage, stream, text,
};
use crate::{Error, Result, profile::Profile, utc_now};
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior, params};
use serde_json::{Value, json};
use std::path::Path;
use zeekagent_history::Reviewed;

pub(super) fn open(profile: &Profile) -> Result<Connection> {
    let mut flags = OpenFlags::SQLITE_OPEN_READ_WRITE
        | OpenFlags::SQLITE_OPEN_NO_MUTEX
        | OpenFlags::SQLITE_OPEN_NOFOLLOW;
    if profile.fresh {
        flags |= OpenFlags::SQLITE_OPEN_CREATE;
    }
    let db = Connection::open_with_flags(&profile.file, flags)?;
    db.execute_batch("PRAGMA foreign_keys=ON; PRAGMA trusted_schema=OFF; PRAGMA synchronous=FULL; PRAGMA temp_store=FILE;")?;
    Ok(db)
}

fn space(package: &Package, target: &Path) -> Result<()> {
    let parent = target.parent().ok_or_else(invalid)?;
    let tree = package
        .manifest
        .files
        .values()
        .try_fold(0u64, |n, v| n.checked_add(v.size))
        .ok_or_else(invalid)?;
    let mut reserve = tree.checked_add(32 * 1024 * 1024).ok_or_else(invalid)?;
    for source in ["entities.ndjson", "checkpoints.ndjson"] {
        let len = package
            .stream(source)?
            .metadata()
            .map_err(|_| invalid())?
            .len();
        reserve = reserve
            .checked_add(len.checked_mul(5).ok_or_else(invalid)?)
            .ok_or_else(invalid)?;
    }
    if let Some(layout) = &package.manifest.graph_storage {
        reserve = reserve
            .checked_add(layout.bytes.checked_mul(2).ok_or_else(invalid)?)
            .ok_or_else(invalid)?;
    }
    if fs2::available_space(parent).map_err(|_| Error::unavailable())? < reserve {
        return Err(Error::new(
            409,
            "dependency_conflict",
            "Insufficient space for an independent profile.",
        )
        .details(json!({"check":"available_space","required":reserve})));
    }
    Ok(())
}

fn admit(package: &Package, target: &Path) -> Result<()> {
    if target.starts_with(&package.directory) || package.directory.starts_with(target) {
        return Err(invalid());
    }
    for identity in &package.manifest.entities.identities {
        let name = text(identity, "canonical_root")?;
        if let Ok(path) = location(Path::new(name), false)
            && (target.starts_with(&path) || path.starts_with(target))
        {
            return Err(invalid().details(json!({"check":"workspace_overlap"})));
        }
    }
    Ok(())
}

// During loading the report slot holds only a private baseline. There is
// no review digest or public report until projection commits atomically.
fn loading_marker(db: &Connection, manifest: &str) -> Result<String> {
    Ok(json!({
        "format":"zeekagent.transfer-loading.v1",
        "manifest_sha256":manifest,
        "baseline_sha256":review::baseline(db)?
    })
    .to_string())
}

fn verify_loading(db: &Connection, package: &Package) -> Result<()> {
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_history_transfer WHERE id=1 AND stage='loading'
         AND manifest_digest=? AND manifest_json=? AND review_digest IS NULL
         AND review_json=? AND activated_at IS NULL",
        )?
        .exists(params![
            package.digest,
            package.original,
            loading_marker(db, &package.digest)?
        ])?
    {
        return Err(stage("loading_baseline")(invalid()));
    }
    Ok(())
}

pub fn import(directory: &Path, target: &Path, expected: &str) -> Result<Value> {
    let package = Package::open(directory, expected).map_err(stage("manifest"))?;
    let target = location(target, true).map_err(stage("destination"))?;
    admit(&package, &target)?;
    let fresh = !crate::profile::plain(&target.join("native.sqlite3"), false)?;
    if fresh {
        space(&package, &target)?;
    }
    let profile = Profile::claim(target).map_err(stage("profile_owner"))?;
    if profile.fresh != fresh {
        return Err(invalid());
    }
    let mut db = open(&profile)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if profile.fresh {
        crate::store::initialize(&tx, true, vec![])?;
        tx.execute(
            "INSERT INTO zeek_history_transfer(id,manifest_digest,manifest_json,stage,created_at,review_json)
             VALUES(1,?,?,'loading',?,?)",
            params![package.digest, package.original, utc_now(), loading_marker(&tx, &package.digest)?],
        )?;
    } else {
        let (state,digest):(String,Option<String>)=tx.query_row(
            "SELECT stage,review_digest FROM zeek_history_transfer WHERE id=1 AND manifest_digest=? AND manifest_json=?",
            params![package.digest,package.original],|r|Ok((r.get(0)?,r.get(1)?))
        ).optional()?.ok_or_else(invalid)?;
        match state.as_str() {
            "review" => {
                package.confirm_sources().map_err(stage("manifest"))?;
                review::validate(&tx, &profile.root, &digest.ok_or_else(invalid)?)?;
                return summary(&tx);
            }
            "loading" => {
                verify_loading(&tx, &package)?;
                // No missing owners may be filled in by the next chunk.
                if tx.prepare("PRAGMA foreign_key_check")?.exists([])? {
                    return Err(stage("loading_ownership")(invalid()));
                }
                space(&package, &profile.root)?;
            }
            _ => return Err(invalid()),
        }
    }
    tx.commit()?;
    stream::ingest(&mut db, &package).map_err(stage("entities"))?;
    super::graph::ingest(&mut db, &package).map_err(stage("checkpoints"))?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    verify_loading(&tx, &package)?;
    tx.pragma_update(None, "defer_foreign_keys", true)?;
    let boundaries = super::retention::authorize(&tx).map_err(stage("retention_proof"))?;
    stream::verify(&tx, &package.manifest).map_err(stage("row_integrity"))?;
    package
        .copy_objects(&tx, &profile.root)
        .map_err(stage("copy_objects"))?;
    verify_files(&tx, &profile.root, &package.manifest).map_err(stage("verify_objects"))?;
    let blockers = projection::materialize(&tx, &package.manifest, &profile.root)
        .map_err(stage("projection"))?;
    let checkpoints =
        crate::execution::legacy::project(&tx).map_err(stage("checkpoint_projection"))?;
    review::integrity(&tx)?;
    let report = json!({"format":"zeekagent.transfer-review.v1","source_revision":package.manifest.source_revision,
        "source_sha256":package.manifest.source_sha256,"manifest_sha256":expected,"checkpoints":checkpoints,
        "retention_boundaries":boundaries,"records":package.manifest.entities.counts,"graph":package.manifest.graph["counts"],
        "objects":package.manifest.files.len(),"blockers":blockers,"projection_sha256":review::digest(&tx)?});
    let raw = report.to_string();
    if tx.execute(
        "UPDATE zeek_history_transfer SET stage='review',review_digest=?,review_json=?
        WHERE id=1 AND stage='loading'",
        params![hash(&raw), raw],
    )? != 1
    {
        return Err(invalid());
    }
    tx.commit()?;
    summary(&db)
}

/// Prepare a single suspended execution for the next explicit user action.
/// Reducing an already received answer is local. No worker is queued, no
/// approval is recorded, and review remains mandatory before activation.
pub fn prepare_resume(
    directory: &Path,
    target: &Path,
    expected: &str,
    session: &str,
    run: &str,
) -> Result<Value> {
    let target = location(target, false)?;
    if !crate::profile::plain(&target.join("native.sqlite3"), false)? {
        return Err(invalid());
    }
    let profile = Profile::claim(target)?;
    let mut db = open(&profile)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let mut report = review::validate(&tx, &profile.root, expected)?;
    if !tx
        .prepare_cached(
            "SELECT 1 FROM zeek_history_runs WHERE run_id=? AND session_id=? AND held=1
        AND held_reason IN ('legacy_boundary','answered')",
        )?
        .exists([run, session])?
    {
        return Err(invalid().details(json!({"check":"held_owner"})));
    }
    let package = Package::open(directory, text(&report, "manifest_sha256")?)?;
    admit(&package, &profile.root)?;
    super::graph::confirm_files(&package)?;
    let graph = Reviewed::open(&tx, expected).map_err(|_| invalid())?;
    let suspended = graph
        .recoverable(session, run)
        .map_err(|_| invalid().details(json!({"check":"suspended_graph"})))?;
    let mut request = crate::Call::new("prepareHistoricalResume");
    request.epoch = tx.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
        r.get(0)
    })?;
    let result = crate::execution::legacy::prepare(&tx, &request, suspended)?;
    if !tx
        .prepare_cached("SELECT 1 FROM zeek_history_runs WHERE held=1")?
        .exists([])?
    {
        report["blockers"]
            .as_array_mut()
            .ok_or_else(invalid)?
            .retain(|v| v != "legacy_execution_requires_review");
    }
    if !tx
        .prepare_cached(
            "SELECT 1 FROM zeek_approvals a LEFT JOIN zeek_history_handoffs h
        ON a.run_id=h.run_id AND a.id=h.approval_id WHERE a.status='pending' AND h.run_id IS NULL",
        )?
        .exists([])?
    {
        report["blockers"]
            .as_array_mut()
            .ok_or_else(invalid)?
            .retain(|v| v != "pending_approvals");
    }
    if report.get("prepared").is_none() {
        report["prepared"] = json!([]);
    }
    report["prepared"]
        .as_array_mut()
        .ok_or_else(invalid)?
        .push(result);
    report["applied_answers"] = json!(tx.query_row(
        "SELECT count(*) FROM zeek_history_answers",
        [],
        |r| r.get::<_, u64>(0)
    )?);
    finish_review(&tx, &mut report, expected)?;
    tx.commit()?;
    summary(&db)
}

/// A separate offline operator decision. No operation status, provider
/// outcome, cost, or permission is inferred from an interrupted request.
pub fn archive_probe(
    target: &Path,
    expected: &str,
    job_sha256: &str,
    operator: &str,
) -> Result<Value> {
    let target = location(target, false)?;
    if !crate::profile::plain(&target.join("native.sqlite3"), false)? {
        return Err(invalid());
    }
    let profile = Profile::claim(target)?;
    let mut db = open(&profile)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    super::cutover::independent(&tx)?;
    if super::backup::marker(&tx)?.is_some() {
        return Err(invalid());
    }
    let mut report =
        review::validate(&tx, &profile.root, expected).map_err(stage("verify_review"))?;
    super::probes::archive(&tx, &mut report, expected, job_sha256, operator)?;
    finish_review(&tx, &mut report, expected)?;
    tx.commit()?;
    summary(&db)
}

fn finish_review(tx: &Connection, report: &mut Value, expected: &str) -> Result<()> {
    review::integrity(tx)?;
    report["projection_sha256"] = json!(review::digest(tx)?);
    let raw = report.to_string();
    if tx.execute(
        "UPDATE zeek_history_transfer SET review_digest=?,review_json=?
        WHERE id=1 AND stage='review' AND review_digest=?",
        params![hash(&raw), raw, expected],
    )? != 1
    {
        return Err(invalid());
    }
    Ok(())
}

fn summary(db: &Connection) -> Result<Value> {
    let (stage,manifest,digest,report):(String,String,Option<String>,Option<String>)=db.query_row(
        "SELECT stage,manifest_digest,review_digest,CASE WHEN stage<>'loading' THEN review_json END
         FROM zeek_history_transfer WHERE id=1",
        [],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))
    ).optional()?.ok_or_else(invalid)?;
    if stage != "loading" {
        review::check_marker(db, digest.as_deref())?;
    }
    let mut result = json!({"stage":stage,"manifest_sha256":manifest,"review_sha256":digest,
        "review":report.as_deref().map(parse).transpose()?});
    if stage == "review" {
        let candidates = super::probes::candidates(db, &result["review"])?;
        if !candidates.is_empty() {
            result["interrupted_provider_probes"] = json!(candidates);
        }
    }
    Ok(result)
}

pub fn status(target: &Path) -> Result<Value> {
    let target = location(target, false)?;
    if !crate::profile::plain(&target.join("native.sqlite3"), false)? {
        return Err(invalid());
    }
    let profile = Profile::claim(target)?;
    let db = Profile::reader(&profile.file)?;
    match super::backup::marker(&db)? {
        Some(report) => Ok(report),
        None => summary(&db),
    }
}

pub fn activate(target: &Path, expected: &str) -> Result<Value> {
    let target = location(target, false)?;
    if !crate::profile::plain(&target.join("native.sqlite3"), false)? {
        return Err(invalid());
    }
    let profile = Profile::claim(target)?;
    let mut db = open(&profile)?;
    let restored = super::backup::marker(&db)?;
    super::cutover::independent(&db)?;
    let current = match &restored {
        Some(v) => v.clone(),
        None => summary(&db)?,
    };
    if current["stage"] != "review"
        || current["review_sha256"] != expected
        || current["review"]["blockers"] != json!([])
    {
        return Err(invalid().details(json!({"check":"unresolved_review"})));
    }
    crate::providers::verify_history_credentials(&db).map_err(stage("credentials"))?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if restored.is_some() {
        let result = super::backup::activate(&tx, &profile.root, expected)?;
        tx.commit()?;
        return Ok(result);
    }
    let report = review::validate(&tx, &profile.root, expected).map_err(stage("verify_review"))?;
    if report["blockers"] != json!([]) {
        return Err(invalid().details(json!({"check":"unresolved_review"})));
    }
    projection::require_current_roots(&tx, &profile.root).map_err(stage("workspace_authority"))?;
    if tx.execute(
        "UPDATE zeek_history_transfer SET stage='activated',activated_at=?
         WHERE id=1 AND stage='review' AND review_digest=?",
        params![utc_now(), expected],
    )? != 1
    {
        return Err(invalid());
    }
    super::ready(&tx)?;
    tx.commit()?;
    summary(&db)
}

/// Reduce one answer from the fully authenticated graph in this inactive profile.
/// Never read or update the original profile to settle this answer.
pub fn apply_answer(
    directory: &Path,
    target: &Path,
    expected: &str,
    session: &str,
    run: &str,
) -> Result<Value> {
    let target = location(target, false)?;
    if !crate::profile::plain(&target.join("native.sqlite3"), false)? {
        return Err(invalid());
    }
    let profile = Profile::claim(target)?;
    let mut db = open(&profile)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let mut report = review::validate(&tx, &profile.root, expected)?;
    let package = Package::open(directory, text(&report, "manifest_sha256")?)?;
    admit(&package, &profile.root)?;
    if tx
        .prepare_cached("SELECT 1 FROM zeek_history_answers WHERE run_id=?")?
        .exists([run])?
    {
        return Err(invalid().details(json!({"check":"already_applied"})));
    }
    super::graph::confirm_files(&package)?;
    let step = Reviewed::open(&tx, expected)
        .map_err(|_| invalid())?
        .answer(session, run)
        .map_err(|_| invalid().details(json!({"check":"unsupported_boundary"})))?;
    let mut req = crate::Call::new("applyLegacyAnswer");
    req.epoch = tx.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
        r.get(0)
    })?;
    crate::execution::legacy::settle_answer(&tx, &req, &step)?;
    report["applied_answers"] = json!(tx.query_row(
        "SELECT count(*) FROM zeek_history_answers",
        [],
        |r| r.get::<_, u64>(0)
    )?);
    finish_review(&tx, &mut report, expected)?;
    tx.commit()?;
    summary(&db)
}
