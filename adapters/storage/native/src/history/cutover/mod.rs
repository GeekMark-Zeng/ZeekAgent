//! Explicit one-writer cutover. Neither conversion nor application startup
//! changes the owner of an existing service directory. Both binaries, the
//! independent backup, local directory identities and the old event head
//! are bound before activation. This module never launches another process.
#[cfg(windows)]
mod archive;
#[cfg(windows)]
pub use archive::{Archive, archive};
mod events;
mod files;
mod monitor;
mod repair;
mod reservations;
mod runtime;
mod studio;
mod workspaces;
pub(super) use files::{identity as file_identity, marker as fence, pinned as pin_database};
pub(crate) use monitor::{attach, install};
pub use repair::{Rebind, rebind};
pub(crate) use studio::claim_service;
pub use studio::{check_runtime_update, check_studio_install};
pub(crate) use workspaces::{
    PrivatePaths, check_registered_root, check_workspace, check_workspace_creation,
};

use super::{
    hash, invalid,
    package::{self, Manifest},
    projection, review, transfer,
};
use crate::{
    Error, Result,
    profile::{self, Profile},
    utc_now,
};
use files::{Directory, Resource};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::path::Path;

fn changed() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The offline cutover binding or maintenance state changed.",
    )
    .details(json!({"check":"cutover_binding"}))
}

fn busy() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The two histories cannot be rolled back automatically.",
    )
    .details(json!({"check":"manual_recovery_required"}))
}

pub struct Request<'a> {
    pub source: &'a Path,
    pub target: &'a Path,
    pub backup_copy: &'a Path,
    pub legacy_program: &'a Path,
    pub service_program: &'a Path,
    pub review_sha256: &'a str,
    pub operator: &'a str,
}

#[derive(Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Pair {
    format: String,
    legacy: Directory,
    native: Directory,
    original: Resource,
    backup: Resource,
    previous: Resource,
    service: Resource,
    operator_sha256: String,
    source_revision: String,
    target_revision: i64,
    source_epoch: String,
    // Retain the original projection field for exact v1 registration replay.
    source_event: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    legacy_window: Option<events::Window>,
    target_epoch: String,
    review_sha256: String,
    manifest_sha256: String,
}

struct State {
    pair: Pair,
    digest: String,
    programs: repair::Programs,
    phase: String,
    write: Option<String>,
    effect: Option<String>,
    closed: bool,
    transfer_stage: &'static str,
}

fn epoch(db: &Connection) -> Result<String> {
    Ok(
        db.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
            r.get(0)
        })?,
    )
}

fn metadata(db: &Connection) -> Result<(String, u64)> {
    let raw: String = db
        .prepare_cached(
            "SELECT json_extract(entity_json,'$.value_json') FROM zeek_history_rows
         WHERE table_name='zeek_service_meta' AND json_extract(entity_json,'$.key')='event_epoch'",
        )?
        .query_row([], |r| r.get(0))
        .optional()?
        .ok_or_else(changed)?;
    let old: String = serde_json::from_str(&raw)?;
    if old.trim().is_empty() || old == epoch(db)? {
        return Err(changed());
    }
    let position = db.query_row(
        "SELECT coalesce(max(sequence),0) FROM zeek_events",
        [],
        |r| r.get(0),
    )?;
    Ok((old, position))
}

fn registered(db: &Connection) -> Result<Option<State>> {
    let mut q=db.prepare_cached(
        "SELECT binding,digest,phase,first_write,first_effect,closed_at IS NOT NULL FROM zeek_cutover WHERE id=1"
    )?;
    let mut rows = q.query([])?;
    let Some(row) = rows.next()? else {
        if db
            .prepare_cached("SELECT 1 FROM zeek_cutover_history LIMIT 1")?
            .exists([])?
        {
            return Err(changed());
        }
        return Ok(None);
    };
    let encoded: String = row.get(0)?;
    let digest: String = row.get(1)?;
    let (pair, programs) = repair::Programs::decode(encoded, &digest)?;
    if pair.format != "zeekagent.cutover.v1"
        || pair.target_revision != profile::REVISION
        || pair.legacy.path == pair.native.path
        || pair.original.path != pair.legacy.path.join("zeek.db")
        || pair.original.sha256 != pair.backup.sha256
    {
        return Err(changed());
    }
    let mut state = State {
        pair,
        digest,
        programs,
        phase: row.get(2)?,
        write: row.get(3)?,
        effect: row.get(4)?,
        closed: row.get(5)?,
        transfer_stage: "review",
    };
    state.transfer_stage = validate_log(db, &state)?;
    Ok(Some(state))
}

/// A lost registration, a truncated log, or a stale active flag must not
/// silently turn a paired transfer into an independently activatable copy.
/// A hold or retirement preserves the last admitted transfer stage. Derive it
/// from the checked log so retries cannot choose the evidence to validate.
fn validate_log(db: &Connection, state: &State) -> Result<&'static str> {
    let mut query = db.prepare_cached(
        "SELECT sequence,phase,binding_digest,reason FROM zeek_cutover_history ORDER BY sequence",
    )?;
    let mut rows = query.query([])?;
    let mut previous = String::new();
    let mut closed = false;
    let mut transfer_stage = "review";
    let mut n = 0i64;
    let mut generation = 0;
    while let Some(event) = rows.next()? {
        n += 1;
        if event.get::<_, i64>(0)? != n {
            return Err(changed());
        }
        let next: String = event.get(1)?;
        let reason: String = event.get(3)?;
        match (previous.as_str(), next.as_str(), reason.as_str()) {
            ("active" | "restored", "restored", "independent_native_copy") => closed = true,
            _ if closed => return Err(changed()),
            ("", "prepared", "offline_pair_verified")
            | ("prepared", "verified", "read_only_review_passed") => {}
            ("verified", "active", "generation_admitted") => transfer_stage = "activated",
            ("active" | "held", "held", repair::REBIND) if state.write.is_some() => {
                state.programs.check_barriers(generation, state)?;
                generation += 1;
            }
            ("held", "active", "operator_resumed_native_recovery")
            | ("active", "held", "new_write_or_effect")
                if state.write.is_some() => {}
            (
                "prepared" | "verified" | "active",
                "held",
                "candidate_changed" | "source_or_program_changed",
            ) if state.write.is_none() => {}
            ("prepared" | "verified" | "active" | "held", "retired", "verified_no_new_work")
            | ("active", "active", "observation_complete") => closed = true,
            _ => return Err(changed()),
        }
        if event.get::<_, String>(2)? != state.programs.digest(generation)? {
            return Err(changed());
        }
        previous = next;
    }
    if previous != state.phase
        || state.programs.digest(generation)? != state.digest
        || closed != state.closed
        || state.effect.is_some() && state.write.is_none()
        || state.write.is_some()
            && matches!(state.phase.as_str(), "prepared" | "verified" | "retired")
    {
        return Err(changed());
    }
    Ok(transfer_stage)
}

pub(super) fn independent(db: &Connection) -> Result<()> {
    if registered(db)?.is_some_and(|state| state.phase != "restored") {
        return Err(changed());
    }
    Ok(())
}

/// Only an explicitly completed observation can be followed by a transfer
/// of unfinished native work. A restored copy alone is not that decision.
pub(super) fn transferable(db: &Connection) -> Result<bool> {
    let Some(state) = registered(db)? else {
        return Ok(!db
            .prepare_cached("SELECT 1 FROM zeek_history_transfer")?
            .exists([])?);
    };
    Ok(matches!(state.phase.as_str(), "active" | "restored")
        && state.closed
        && state.transfer_stage == "activated"
        && db
            .prepare_cached(
                "SELECT 1 FROM zeek_cutover_history WHERE reason='observation_complete'",
            )?
            .exists([])?)
}

/// A descendant cannot use a path stored in a transferred database as an
/// instruction to open an arbitrary directory. Only its fixed Studio sibling
/// can identify the original Python writer.
pub(super) fn pin_previous(
    db: &Connection,
    root: &Path,
    original_epoch: &str,
    offline: bool,
) -> Result<Vec<std::fs::File>> {
    if !transferable(db)? {
        return Err(changed());
    }
    let Some(state) = registered(db)? else {
        return Ok(Vec::new());
    };
    let previous = studio::legacy(root).ok_or_else(changed)?;
    let pair = &state.pair;
    if pair.native.path != root
        || pair.legacy.path != previous
        || pair.target_epoch != original_epoch
        || profile::plain(&previous.join("native.sqlite3"), false)?
    {
        return Err(changed());
    }
    pair.native.verify()?;
    pair.legacy.verify()?;
    let mut pins = vec![files::marker(&previous, state.programs.owner(), false)?];
    if offline {
        pins.push(files::locked(&previous)?);
        pins.push(pair.original.verify()?);
    }
    Ok(pins)
}

pub(super) fn ready(db: &Connection) -> Result<()> {
    if let Some(state) = registered(db)? {
        if !matches!(state.phase.as_str(), "active" | "restored") {
            return Err(changed());
        }
        // An earlier binary may have activated a candidate without starting
        // the writer yet. Retain the option to roll back that exact pair.
        if state.phase == "active" && !state.closed && state.write.is_none() {
            crate::hyper::verify_settings(db)?;
            let root = db
                .path()
                .and_then(|p| Path::new(p).parent())
                .ok_or_else(changed)?;
            crate::configuration::verify_user_catalog(db, root)?;
        }
    } else if db
        .prepare_cached("SELECT 1 FROM zeek_history_transfer WHERE stage='activated'")?
        .exists([])?
    {
        // Earlier candidates could activate a reviewed transfer without
        // retiring the old owner. An activation flag is not a binding.
        return Err(super::cutover_required());
    }
    Ok(())
}

fn record(db: &Connection, digest: &str, phase: &str, reason: &str) -> Result<()> {
    db.execute(
        "INSERT INTO zeek_cutover_history(phase,binding_digest,occurred_at,reason) VALUES(?,?,?,?)",
        params![phase, digest, utc_now(), reason],
    )?;
    Ok(())
}

fn summary(db: &Connection) -> Result<Value> {
    let state = registered(db)?.ok_or_else(changed)?;
    let pair = &state.pair;
    let mut events = db.prepare_cached(
        "SELECT phase,occurred_at,reason FROM zeek_cutover_history ORDER BY sequence",
    )?;
    let actions=events.query_map([],|r|Ok(json!({
        "stage":r.get::<_,String>(0)?,"at":r.get::<_,String>(1)?,"reason":r.get::<_,String>(2)?
    })))?.collect::<rusqlite::Result<Vec<_>>>()?;
    let mut report = json!({
        "stage":state.phase,"binding_sha256":state.digest,
        "source_revision":pair.source_revision,"target_revision":pair.target_revision,
        "legacy_sha256":pair.previous.sha256,"server_sha256":pair.service.sha256,
        "manifest_sha256":pair.manifest_sha256,"review_sha256":pair.review_sha256,
        "source_position":pair.legacy_window.map(|w| w.head),
        "source_retention_floor":pair.legacy_window.map(|w| w.floor),
        "projection_position":pair.source_event,"source_epoch_sha256":hash(&pair.source_epoch),
        "target_epoch_sha256":hash(&pair.target_epoch),
        "first_write":state.write.as_deref().map(super::parse).transpose()?,
        "first_effect":state.effect.as_deref().map(super::parse).transpose()?,
        "rollback_barrier":state.write.is_some()||state.effect.is_some()||state.closed||state.phase=="held",
        "log":actions,
    });
    state.programs.describe(&mut report);
    if let Some(bundle) = &pair.previous.bundle {
        report["legacy_runtime_sha256"] = json!(bundle.digest()?);
    }
    if let Some(bundle) = &pair.service.bundle {
        report["server_runtime_sha256"] = json!(bundle.digest()?);
    }
    Ok(report)
}

fn current(db: &Connection, root: &Path, digest: &str) -> Result<State> {
    let state = registered(db)?.ok_or_else(changed)?;
    if state.digest != digest
        || state.pair.native.path != root
        || state.pair.target_epoch != epoch(db)?
    {
        return Err(changed());
    }
    state.pair.native.verify()?;
    Ok(state)
}

pub fn status(target: &Path) -> Result<Value> {
    let root = package::location(target, false)?;
    let path = root.join("native.sqlite3");
    if !profile::plain(&path, false)? {
        return Err(changed());
    }
    profile::require_single_link(&path)?;
    let mut db = Profile::reader(&path)?;
    let tx = db.transaction()?;
    let state = registered(&tx)?.ok_or_else(changed)?;
    if state.pair.native.path != root && state.phase != "restored" {
        return Err(changed());
    }
    summary(&tx)
}

fn profile(target: &Path) -> Result<Profile> {
    let target = package::location(target, false)?;
    if !profile::plain(&target.join("native.sqlite3"), false)? {
        return Err(changed());
    }
    Profile::claim(target)
}

fn manifest(db: &Connection, review: &str) -> Result<(Manifest, String)> {
    let (raw,digest):(String,String)=db.prepare_cached(
        "SELECT manifest_json,manifest_digest FROM zeek_history_transfer WHERE id=1 AND review_digest=?"
    )?.query_row([review],|r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(changed)?;
    if hash(&raw) != digest {
        return Err(changed());
    }
    let value: Manifest = serde_json::from_value(super::parse(&raw)?)?;
    value.validate()?;
    Ok((value, digest))
}

fn check_empty(db: &Connection) -> Result<()> {
    // A terminal job retains its original token solely for idempotent
    // receipt lookup. It cannot start work or reclaim a slot.
    if db.prepare_cached(
        "SELECT 1 FROM zeek_operations WHERE status IN('unknown','running')
         UNION ALL SELECT 1 FROM zeek_processes WHERE status NOT IN('exited','failed')
         UNION ALL SELECT 1 FROM zeek_runs WHERE worker_owner IS NOT NULL OR status IN ('running','cancelling')
         UNION ALL SELECT 1 FROM zeek_configuration_pending LIMIT 1"
    )?.exists([])? || super::probes::has_pending(db)?{return Err(busy())}
    Ok(())
}

fn check_profile(db: &Connection, root: &Path, pair: &Pair, retiring: Option<&str>) -> Result<()> {
    if let Some(expected) = pair.legacy_window
        && events::capture(&pair.backup, &pair.source_epoch)? != expected
    {
        return Err(changed());
    }
    if pair.target_epoch != epoch(db)?
        || metadata(db)? != (pair.source_epoch.clone(), pair.source_event)
    {
        return Err(changed());
    }
    let (saved, digest) = manifest(db, &pair.review_sha256)?;
    if digest != pair.manifest_sha256
        || saved.source_sha256 != pair.original.sha256
        || saved.source_revision != pair.source_revision
    {
        return Err(changed());
    }
    let review = match retiring {
        None => review::validate(db, root, &pair.review_sha256)?,
        Some(stage) => review::validate_stage(db, root, &pair.review_sha256, stage)?,
    };
    if review["blockers"] != json!([]) {
        return Err(changed());
    }
    files::assets(&pair.legacy.path, &saved)?;
    projection::require_disjoint_roots(db, &[root, &pair.legacy.path, &pair.backup.path])?;
    check_empty(db)
}

/// A failed or interrupted prepare never enables the candidate. Only a
/// byte-identical repeat of the same registration can repair a missing guard.
pub fn prepare(request: Request<'_>) -> Result<Value> {
    #[cfg(windows)]
    let _register = zeekagent_sandbox::register_runtime().map_err(|_| busy())?;
    let operator = request.operator.trim();
    if operator.is_empty() || operator.len() > 128 || operator.chars().any(char::is_control) {
        return Err(invalid());
    }
    let profile = profile(request.target)?;
    let native = Directory::inspect(&profile.root)?;
    let legacy = Directory::inspect(request.source)?;
    studio::check_layout(&legacy.path, &native.path)?;
    if native.path.starts_with(&legacy.path)
        || legacy.path.starts_with(&native.path)
        || native.identity == legacy.identity
    {
        return Err(changed());
    }
    let ([original, backup, mut previous, mut service], mut guards) = files::sources(
        &legacy.path,
        request.backup_copy,
        request.legacy_program,
        request.service_program,
    )?;
    studio::stable_program(&previous.path)?;
    studio::stable_program(&service.path)?;
    if [&backup, &previous, &service]
        .iter()
        .any(|p| p.path.starts_with(&legacy.path) || p.path.starts_with(&native.path))
    {
        return Err(changed());
    }
    let mut db = transfer::open(&profile)?;
    review::check_marker(&db, Some(request.review_sha256))?;
    crate::providers::verify_history_credentials(&db).map_err(super::stage("credentials"))?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let (saved, manifest_sha256) = manifest(&tx, request.review_sha256)?;
    let (source_epoch, source_event) = metadata(&tx)?;
    let prior = registered(&tx)?;
    if let Some(state) = &prior {
        if state.phase != "prepared" {
            return Err(changed());
        }
        previous.bundle.clone_from(&state.pair.previous.bundle);
        service.bundle.clone_from(&state.pair.service.bundle);
        guards
            .files
            .extend(runtime::verify(&previous, runtime::Role::Legacy, true)?);
        guards
            .files
            .extend(runtime::verify(&service, runtime::Role::Native, true)?);
    } else {
        let private = [
            legacy.path.clone(),
            native.path.clone(),
            backup.path.clone(),
        ];
        runtime::bind(
            &tx,
            &mut previous,
            runtime::Role::Legacy,
            &private,
            &mut guards.files,
        )?;
        runtime::bind(
            &tx,
            &mut service,
            runtime::Role::Native,
            &private,
            &mut guards.files,
        )?;
    }
    // An exact retry cannot add evidence to a previously signed registration.
    let legacy_window = match &prior {
        Some(state) => state.pair.legacy_window,
        None => Some(events::capture(&backup, &source_epoch)?),
    };
    let pair = Pair {
        format: "zeekagent.cutover.v1".to_owned(),
        legacy,
        native,
        original,
        backup,
        previous,
        service,
        source_revision: saved.source_revision,
        target_revision: profile::REVISION,
        source_epoch,
        source_event,
        legacy_window,
        target_epoch: epoch(&tx)?,
        review_sha256: request.review_sha256.into(),
        manifest_sha256,
        operator_sha256: hash(operator),
    };
    let body = serde_json::to_string(&pair)?;
    let digest = hash(&body);
    let fresh = match prior {
        None => true,
        Some(state)
            if state.phase == "prepared" && state.digest == digest && state.pair == pair =>
        {
            false
        }
        _ => return Err(changed()),
    };
    if fresh {
        files::ensure_clear(&pair.legacy.path)?;
    }
    check_profile(&tx, &profile.root, &pair, None)?;
    if fresh {
        tx.execute(
            "INSERT INTO zeek_cutover(id,binding,digest,phase,created_at)
             VALUES(1,?,?,'prepared',?)",
            params![body, digest, utc_now()],
        )?;
        record(&tx, &digest, "prepared", "offline_pair_verified")?;
    }
    let previous_hold = reservations::stage(&pair.previous, &digest)?;
    let service_hold = reservations::stage(&pair.service, &digest)?;
    tx.commit()?;
    reservations::publish(previous_hold)?;
    reservations::publish(service_hold)?;
    let marker = files::marker(&pair.legacy.path, &digest, true)?;
    let result = summary(&db);
    drop((marker, guards));
    result
}

fn paired(target: &Path, digest: &str) -> Result<(Profile, Connection, State)> {
    let profile = profile(target)?;
    let db = transfer::open(&profile)?;
    let state = current(&db, &profile.root, digest)?;
    if state.phase == "restored" {
        return Err(changed());
    }
    Ok((profile, db, state))
}

fn approve(target: &Path, digest: &str, activate: bool) -> Result<Value> {
    let (profile, mut db, state) = paired(target, digest)?;
    if state.closed
        || !matches!(state.phase.as_str(), "prepared" | "verified")
        || activate && state.phase != "verified"
    {
        return Err(changed());
    }
    let _guards = files::check(&state.pair, state.programs.owner(), true)?;
    crate::providers::verify_history_credentials(&db)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    check_profile(&tx, &profile.root, &state.pair, None)?;
    let now = utc_now();
    if activate {
        if tx.execute("UPDATE zeek_history_transfer SET stage='activated',activated_at=?
            WHERE id=1 AND stage='review' AND review_digest=?",params![now,state.pair.review_sha256])?!=1
            ||tx.execute("UPDATE zeek_cutover SET phase='active',activated_at=? WHERE id=1 AND phase='verified'
                AND digest=? AND first_write IS NULL AND first_effect IS NULL",params![now,digest])?!=1{return Err(changed())}
        record(&tx, digest, "active", "generation_admitted")?;
        super::ready(&tx)?;
    } else if state.phase == "prepared" {
        if tx.execute(
            "UPDATE zeek_cutover SET phase='verified',verified_at=? WHERE id=1 AND phase='prepared'
             AND digest=? AND first_write IS NULL AND first_effect IS NULL",
            params![now, digest],
        )? != 1
        {
            return Err(changed());
        }
        record(&tx, digest, "verified", "read_only_review_passed")?;
    }
    tx.commit()?;
    summary(&db)
}

pub fn verify(target: &Path, digest: &str) -> Result<Value> {
    approve(target, digest, false)
}
pub fn activate(target: &Path, digest: &str) -> Result<Value> {
    approve(target, digest, true)
}

fn hold(db: &mut Connection, digest: &str, reason: &str) -> Result<()> {
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if tx.execute("UPDATE zeek_cutover SET phase='held' WHERE digest=? AND phase IN ('active','verified','prepared')",
        [digest])?!=1{return Err(changed())}
    record(&tx, digest, "held", reason)?;
    tx.commit()?;
    Ok(())
}

/// A candidate is durably retired before releasing the legacy guard.
/// If a write, possible effect, or unverifiable change exists, the guard
/// remains installed and the candidate becomes maintenance-only.
pub fn rollback(target: &Path, digest: &str) -> Result<Value> {
    let (profile, mut db, state) = paired(target, digest)?;
    let pair = &state.pair;
    if state.phase == "retired" {
        let _owner = files::locked(&pair.legacy.path)?;
        pair.legacy.verify()?;
        let _old = pair.original.verify()?;
        let _previous = runtime::verify(&pair.previous, runtime::Role::Legacy, true)?;
        let _backup = pair.backup.verify()?;
        if files::guard_present(&pair.legacy.path)? {
            // A crash can leave a committed retirement and a live guard.
            // Never release it on the strength of the earlier check alone.
            let _service = runtime::verify(&pair.service, runtime::Role::Native, true)?;
            crate::providers::verify_history_credentials(&db)
                .map_err(super::stage("credentials"))?;
            let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
            check_profile(&tx, &profile.root, pair, Some(state.transfer_stage))?;
            tx.commit()?;
            files::release(pair, digest)?;
        }
        reservations::release(&state)?;
        return summary(&db);
    }
    if state.closed || (state.phase == "held" && state.write.is_some()) {
        return Err(busy());
    }
    if state.write.is_some() || state.effect.is_some() {
        hold(&mut db, digest, "new_write_or_effect")?;
        return Err(busy());
    }
    // Preparation commits the candidate record before placing the legacy
    // guard. A crash in that gap requires an identical prepare, not release.
    if state.phase == "prepared" && !files::guard_present(&pair.legacy.path)? {
        return Err(changed());
    }
    let mut guards = match files::check(pair, digest, true) {
        Ok(pins) => pins,
        Err(_) => {
            if state.phase != "held" {
                hold(&mut db, digest, "source_or_program_changed")?;
            }
            return Err(busy());
        }
    };
    let retire = |db: &mut Connection| -> Result<()> {
        crate::providers::verify_history_credentials(db)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        check_profile(&tx, &profile.root, pair, Some(state.transfer_stage))?;
        if tx.execute(
            "UPDATE zeek_cutover SET phase='retired',closed_at=?
            WHERE id=1 AND digest=? AND first_write IS NULL AND first_effect IS NULL AND phase=?",
            params![utc_now(), digest, state.phase],
        )? != 1
        {
            return Err(changed());
        }
        record(&tx, digest, "retired", "verified_no_new_work")?;
        tx.commit()?;
        Ok(())
    };
    if retire(&mut db).is_err() {
        if state.phase != "held" {
            hold(&mut db, digest, "candidate_changed")?;
        }
        return Err(busy());
    }
    drop(guards.marker.take());
    files::release(pair, digest)?;
    reservations::release(&state)?;
    summary(&db)
}

/// No reverse migration is attempted after a write. Only the original
/// paired native binary may resume, and only after a separate offline
/// recovery decision. Unconfirmed effects remain subject to the normal
/// reconciliation rules; this transition does not settle any operation.
pub fn resume(target: &Path, digest: &str) -> Result<Value> {
    #[cfg(windows)]
    let _register = zeekagent_sandbox::register_runtime().map_err(|_| busy())?;
    let (_profile, mut db, state) = paired(target, digest)?;
    if state.phase != "held" || state.closed || state.write.is_none() && state.effect.is_none() {
        return Err(changed());
    }
    let _guards = files::check(&state.pair, state.programs.owner(), true)?;
    crate::providers::verify_history_credentials(&db)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    review::integrity(&tx)?;
    if state.programs.repaired() {
        repair::verify_source(&tx, &state.pair)?;
        // A crash could have committed the replacement while its reservation
        // was still staged. Do not activate until publication is confirmed.
        reservations::publish(reservations::stage(
            &state.pair.service,
            state.programs.owner(),
        )?)?;
    }
    if tx.execute(
        "UPDATE zeek_cutover SET phase='active' WHERE id=1 AND phase='held' AND digest=?",
        [digest],
    )? != 1
    {
        return Err(changed());
    }
    record(&tx, digest, "active", "operator_resumed_native_recovery")?;
    super::ready(&tx)?;
    tx.commit()?;
    summary(&db)
}

/// Ending the observation window permits regular native updates. The
/// retired writer's guard remains in place and rollback can never reopen it.
pub fn complete(target: &Path, digest: &str) -> Result<Value> {
    let (_profile, mut db, state) = paired(target, digest)?;
    if state.phase != "active" {
        return Err(changed());
    }
    if state.closed {
        // Allow an identical retry solely to finish interrupted cleanup.
        return if reservations::release(&state)? {
            summary(&db)
        } else {
            Err(changed())
        };
    }
    let _guards = files::check(&state.pair, state.programs.owner(), true)?;
    crate::providers::verify_history_credentials(&db)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    review::integrity(&tx)?;
    super::ready(&tx)?;
    check_empty(&tx)?;
    if tx.execute(
        "UPDATE zeek_cutover SET closed_at=? WHERE id=1 AND digest=? AND phase='active'
        AND closed_at IS NULL",
        params![utc_now(), digest],
    )? != 1
    {
        return Err(changed());
    }
    record(&tx, digest, "active", "observation_complete")?;
    tx.commit()?;
    reservations::release(&state)?;
    summary(&db)
}

pub(super) fn after_restore(db: &Connection) -> Result<()> {
    if let Some(state) = registered(db)? {
        if !matches!(state.phase.as_str(), "active" | "restored") {
            return Err(changed());
        }
        db.execute(
            "UPDATE zeek_cutover SET phase='restored',closed_at=? WHERE id=1",
            [utc_now()],
        )?;
        record(db, &state.digest, "restored", "independent_native_copy")?;
    }
    Ok(())
}
