//! Only a stopped service can own this directory. No current profile can be
//! overwritten and each stage resumes only against the same sealed package.
use super::{
    hash, invalid,
    package::{Package, location, verify_files},
    parse, projection, review, stream, text,
};
use crate::{Error, Result, profile::Profile, utc_now};
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior, params};
use serde_json::{Value, json};
use std::{io::BufReader, path::Path};
use zeekagent_history::History;

fn open(profile: &Profile) -> Result<Connection> {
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

pub(super) fn verify_graph(
    package: &Package,
    target: &Path,
) -> Result<(History, tempfile::TempDir)> {
    let scratch = tempfile::tempdir_in(target.parent().ok_or_else(invalid)?)
        .map_err(|_| Error::unavailable())?;
    let manifest = serde_json::from_value(package.manifest.graph.clone())?;
    let db = Connection::open(scratch.path().join("verify.sqlite3"))?;
    let history = History::import(
        db,
        manifest,
        BufReader::new(package.stream("checkpoints.ndjson")?),
    )
    .map_err(|_| invalid().details(json!({"check":"legacy_graph"})))?;
    Ok((history, scratch))
}

pub fn import(directory: &Path, target: &Path, expected: &str) -> Result<Value> {
    let package = Package::open(directory, expected)?;
    let target = location(target, true)?;
    admit(&package, &target)?;
    space(&package, &target)?;
    let profile = Profile::claim(target)?;
    let mut db = open(&profile)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if profile.fresh {
        crate::store::initialize(&tx, true, vec![])?;
        tx.execute(
            "INSERT INTO zeek_history_transfer(id,manifest_digest,manifest_json,stage,created_at)
             VALUES(1,?,?,'loading',?)",
            params![package.digest, package.original, utc_now()],
        )?;
    } else {
        let (state,digest):(String,Option<String>)=tx.query_row(
            "SELECT stage,review_digest FROM zeek_history_transfer WHERE id=1 AND manifest_digest=? AND manifest_json=?",
            params![package.digest,package.original],|r|Ok((r.get(0)?,r.get(1)?))
        ).optional()?.ok_or_else(invalid)?;
        match state.as_str() {
            "review" => {
                review::validate(&tx, &profile.root, &digest.ok_or_else(invalid)?)?;
                return summary(&tx);
            }
            "loading" => (),
            _ => return Err(invalid()),
        }
    }
    tx.commit()?;
    drop(verify_graph(&package, &profile.root)?);
    stream::ingest(&mut db, &package, false)?;
    stream::ingest(&mut db, &package, true)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    tx.pragma_update(None, "defer_foreign_keys", true)?;
    stream::verify(&tx, &package.manifest)?;
    package.copy_objects(&tx, &profile.root)?;
    verify_files(&tx, &profile.root, &package.manifest)?;
    let blockers = projection::materialize(&tx, &package.manifest, &profile.root)?;
    let checkpoints = crate::execution::legacy::project(&tx, &profile.root)?;
    review::integrity(&tx)?;
    let report = json!({"format":"zeekagent.transfer-review.v1","source_revision":package.manifest.source_revision,
        "source_sha256":package.manifest.source_sha256,"manifest_sha256":expected,"checkpoints":checkpoints,
        "records":package.manifest.entities.counts,"graph":package.manifest.graph["counts"],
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

fn summary(db: &Connection) -> Result<Value> {
    let (stage,manifest,digest,report):(String,String,Option<String>,Option<String>)=db.query_row(
        "SELECT stage,manifest_digest,review_digest,review_json FROM zeek_history_transfer WHERE id=1",
        [],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))
    ).optional()?.ok_or_else(invalid)?;
    if stage != "loading" {
        review::check_marker(db, digest.as_deref())?;
    }
    Ok(
        json!({"stage":stage,"manifest_sha256":manifest,"review_sha256":digest,
        "review":report.as_deref().map(parse).transpose()?}),
    )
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
    crate::providers::verify_history_credentials(&db)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if restored.is_some() {
        let result = super::backup::activate(&tx, &profile.root, expected)?;
        tx.commit()?;
        return Ok(result);
    }
    let report = review::validate(&tx, &profile.root, expected)?;
    if report["blockers"] != json!([]) {
        return Err(invalid().details(json!({"check":"unresolved_review"})));
    }
    projection::require_current_roots(&tx, &profile.root)?;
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

/// Reconstruct the original signed graph in a private scratch database.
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
    let (mut graph, scratch) = verify_graph(&package, &profile.root)?;
    let bound = graph.boundary(session, run).map_err(|_| invalid())?;
    let step = graph
        .apply_answer(&bound)
        .map_err(|_| invalid().details(json!({"check":"unsupported_boundary"})))?;
    drop(graph);
    drop(scratch);
    let mut req = crate::Call::new("applyLegacyAnswer");
    req.epoch = tx.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
        r.get(0)
    })?;
    crate::execution::legacy::settle_answer(&tx, &req, &step)?;
    review::integrity(&tx)?;
    report["applied_answers"] = json!(tx.query_row(
        "SELECT count(*) FROM zeek_history_answers",
        [],
        |r| r.get::<_, u64>(0)
    )?);
    report["projection_sha256"] = json!(review::digest(&tx)?);
    let raw = report.to_string();
    if tx.execute(
        "UPDATE zeek_history_transfer SET review_digest=?,review_json=?
        WHERE id=1 AND stage='review' AND review_digest=?",
        params![hash(&raw), raw, expected],
    )? != 1
    {
        return Err(invalid());
    }
    tx.commit()?;
    summary(&db)
}
