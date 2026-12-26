//! Explicitly preserve a retired Studio candidate before a new offline import.
//! There is no copy, delete, replacement or change of database ownership.
use super::*;
use rusqlite::OpenFlags;
use std::collections::BTreeSet;
use std::fs::{self, File};

pub struct Archive<'a> {
    pub target: &'a Path,
    pub binding_sha256: &'a str,
    pub backup_copy: &'a Path,
    pub package: &'a Path,
    pub manifest_sha256: &'a str,
}

fn unshared(file: &Path) -> Result<()> {
    for suffix in ["-wal", "-shm", "-journal"] {
        let mut name = file.as_os_str().to_owned();
        name.push(suffix);
        if profile::plain(Path::new(&name), false)? {
            return Err(changed());
        }
    }
    Ok(())
}

// A retained copy must not acquire a WAL or SHM file during verification.
// Callers keep a deny-write handle alive and reject all SQLite side files.
fn immutable(path: &Path) -> Result<Connection> {
    unshared(path)?;
    let mut uri = url::Url::from_file_path(path).map_err(|_| changed())?;
    uri.set_query(Some("mode=ro&immutable=1"));
    let flags = OpenFlags::SQLITE_OPEN_READ_ONLY
        | OpenFlags::SQLITE_OPEN_URI
        | OpenFlags::SQLITE_OPEN_NOFOLLOW
        | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let db = Connection::open_with_flags(uri.as_str(), flags)?;
    db.execute_batch("PRAGMA query_only=ON; PRAGMA trusted_schema=OFF;")?;
    Ok(db)
}

fn retired(db: &Connection, directory: &Directory, slot: &Path, digest: &str) -> Result<State> {
    let version: (i64, i64) = db.query_row(
        "SELECT application_id,user_version FROM pragma_application_id,pragma_user_version",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?;
    if version != (profile::APP_ID, profile::REVISION) {
        return Err(changed());
    }
    crate::store::verify_layout(db)?;
    let state = registered(db)?.ok_or_else(changed)?;
    if state.digest != digest
        || state.phase != "retired"
        || !state.closed
        || state.write.is_some()
        || state.effect.is_some()
        || state.programs.repaired()
        || state.pair.native.path != slot
        || state.pair.native.identity != directory.identity
        || state.pair.legacy.path != studio::legacy(slot).ok_or_else(changed)?
        || state.pair.target_epoch != epoch(db)?
        || db.prepare("SELECT 1 FROM zeek_backup_review")?.exists([])?
    {
        return Err(changed());
    }
    Ok(state)
}

fn verify_review(db: &Connection, state: &State, folder: &Path) -> Result<()> {
    let pair = &state.pair;
    if metadata(db)? != (pair.source_epoch.clone(), pair.source_event) {
        return Err(changed());
    }
    let (original, digest) = manifest(db, &pair.review_sha256)?;
    if digest != pair.manifest_sha256
        || original.source_sha256 != pair.original.sha256
        || original.source_revision != pair.source_revision
    {
        return Err(changed());
    }
    projection::require_disjoint_roots(db, &[folder])?;
    check_empty(db)
}

fn released(state: &State) -> Result<()> {
    // A crash after removing the legacy fence may still leave the runtime
    // held. The original rollback command is the only operation that can
    // finish that release. Do not strand its registration in the archive.
    let programs = std::iter::once(&state.pair.previous).chain(state.programs.approved());
    for program in programs.filter(|p| p.bundle.is_some()) {
        let directory = program.path.parent().ok_or_else(changed)?;
        let parent = package::location(directory.parent().ok_or_else(changed)?, false)?;
        let hold = zeekagent_sandbox::RuntimeReservation::new(directory, state.programs.owner())
            .map_err(|_| changed())?;
        if profile::plain(&parent.join(hold.name()), false)? {
            return Err(busy());
        }
    }
    Ok(())
}

fn pin_projects(
    db: &Connection,
    current: &Manifest,
    private: &[&Path],
    pins: &mut Vec<File>,
) -> Result<()> {
    let mut seen = BTreeSet::new();
    let count: usize = db.query_row("SELECT count(*) FROM zeek_workspaces", [], |r| r.get(0))?;
    if current.entities.identities.len() != count {
        return Err(changed());
    }
    let mut query = db.prepare(
        "SELECT canonical_root,root_identity,deleted_at IS NOT NULL FROM zeek_workspaces WHERE id=?",
    )?;
    for saved in &current.entities.identities {
        let key = saved["workspace_id"].as_str().ok_or_else(changed)?;
        let (name, raw, deleted): (String, String, bool) =
            query.query_row([key], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?;
        if !seen.insert(key)
            || saved["canonical_root"] != name
            || deleted != (saved["status"] == "deleted")
        {
            return Err(changed());
        }
        if deleted {
            continue;
        }
        let expected = super::super::parse(&raw)?;
        let device = expected["device"].as_u64().ok_or_else(changed)? & u32::MAX as u64;
        if saved["status"] != "available"
            || saved["device"] != device
            || saved["inode"] != expected["inode"]
        {
            return Err(changed());
        }
        let actual = Directory::inspect(Path::new(&name))?;
        if actual.identity != json!({"device":device,"inode":expected["inode"]})
            || private
                .iter()
                .any(|root| actual.path.starts_with(root) || root.starts_with(&actual.path))
        {
            return Err(changed());
        }
        pins.push(profile::pin_directory(&actual.path)?);
        actual.verify()?;
    }
    Ok(())
}

fn legacy_position(db: &Connection) -> Result<u64> {
    Ok(db.query_row(
        "SELECT coalesce(max(sequence),0) FROM zeek_events",
        [],
        |r| r.get(0),
    )?)
}

/// The old writer may have accepted work after rollback. It must still own
/// this exact database, and its *current* bytes must match a separately
/// approved, complete transfer. Never validate it against stale asset bytes.
fn renewed(
    db: &Connection,
    pair: &Pair,
    package: &package::Package,
    backup: &Path,
    folder: &Path,
) -> Result<Vec<File>> {
    let (source, a) = Resource::inspect(&pair.original.path)?;
    let (copy, b) = Resource::inspect(backup)?;
    let c = pair.backup.verify()?;
    let current = &package.manifest;
    if source.identity != pair.original.identity
        || source.identity == copy.identity
        || source.sha256 != copy.sha256
        || source.sha256 != current.source_sha256
        || current.source_revision != pair.source_revision
    {
        return Err(changed());
    }
    for input in [&copy.path, &pair.backup.path, &package.directory] {
        if [folder, &pair.native.path, &pair.legacy.path]
            .iter()
            .any(|root| input.starts_with(root) || root.starts_with(input))
        {
            return Err(changed());
        }
    }
    projection::require_disjoint_roots(db, &[&copy.path, &package.directory])?;
    let latest = immutable(&copy.path)?;
    let epoch: String = latest.query_row(
        "SELECT value_json FROM zeek_service_meta WHERE key='event_epoch'",
        [],
        |r| r.get(0),
    )?;
    // A native projection can contain an additional import event. Only
    // compare the two authenticated legacy histories with one another.
    let previous = immutable(&pair.backup.path)?;
    if super::super::parse(&epoch)? != pair.source_epoch
        || legacy_position(&latest)? < legacy_position(&previous)?
        || latest
            .prepare(
                "SELECT 1 FROM zeek_service_meta
            WHERE (key='database_restore' AND json_extract(value_json,'$.state') IS NOT 'activated')
            OR (key='restore_pending_run_ids' AND (json_type(value_json) IS NOT 'array'
            OR json_array_length(value_json) IS NOT 0))",
            )?
            .exists([])?
    {
        return Err(changed());
    }
    review::integrity(&latest)?;
    package.confirm_sources()?;
    files::assets(&pair.legacy.path, current)?;
    let mut pins = vec![a, b, c];
    pin_projects(
        &latest,
        current,
        &[
            folder,
            &pair.legacy.path,
            &pair.native.path,
            &copy.path,
            &pair.backup.path,
            &package.directory,
        ],
        &mut pins,
    )?;
    Ok(pins)
}

fn available(folder: &Path, slot: &Path) -> Result<()> {
    if !profile::plain(folder, true)? {
        return Ok(());
    }
    for entry in fs::read_dir(folder).map_err(|_| changed())? {
        let path = entry.map_err(|_| changed())?.path();
        let digest = path
            .file_name()
            .and_then(|s| s.to_str())
            .ok_or_else(changed)?;
        if !valid_digest(digest) {
            return Err(changed());
        }
        let item = Directory::inspect(&path)?;
        files::ensure_clear(&item.path)?;
        let file = item.path.join("native.sqlite3");
        let _pin = files::pinned(&file)?;
        let reader = immutable(&file)?;
        retired(&reader, &item, slot, digest)?;
    }
    Ok(())
}

fn no_recovery(source: &Path, slot: &Path) -> Result<()> {
    files::ensure_clear(source)?;
    for path in [source, slot] {
        let mut name = path.as_os_str().to_owned();
        name.push(".recovered");
        if profile::plain(Path::new(&name), true)? {
            return Err(changed());
        }
    }
    Ok(())
}

fn valid_digest(binding: &str) -> bool {
    binding.len() == 64
        && binding
            .bytes()
            .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
}

pub fn archive(request: Archive<'_>) -> Result<Value> {
    let binding = request.binding_sha256;
    if !valid_digest(binding) {
        return Err(invalid());
    }
    let slot = package::location(request.target, true)?;
    let source = studio::legacy(&slot).ok_or_else(changed)?;
    let folder = slot.with_extension("retired");
    let saved = folder.join(binding);
    let _parents = pin_parents(&slot)?;
    let _source = profile::pin_directory(&source)?;
    let present = profile::plain(&slot, true)?;
    let occupied = profile::plain(&folder, true)? && profile::plain(&saved, true)?;
    if present == occupied {
        return Err(changed());
    }
    no_recovery(&source, &slot)?;
    let current = Directory::inspect(if present { &slot } else { &saved })?;
    let path = &current.path;
    if !profile::plain(&path.join("service.lock"), false)? {
        return Err(changed());
    }
    let lock = profile::service_lock(path)?;
    let file = path.join("native.sqlite3");
    let database = files::pinned(&file)?;
    let id = files::identity(&database)?;
    let reader = immutable(&file)?;
    let state = retired(&reader, &current, &slot, binding)?;
    released(&state)?;
    let pair = &state.pair;
    pair.legacy.verify()?;
    // The legacy lock implementation removes its file on a clean stop.
    // Only a verified retired pair may recreate it to acquire exclusivity.
    let _owner = files::locked(&source)?;
    no_recovery(&source, &slot)?;
    files::ensure_clear(path)?;
    verify_review(&reader, &state, &folder)?;
    let report = review::validate_stage(&reader, path, &pair.review_sha256, state.transfer_stage)?;
    if report["blockers"] != json!([]) {
        return Err(changed());
    }
    let package = package::Package::open(request.package, request.manifest_sha256)?;
    let _inputs = renewed(&reader, pair, &package, request.backup_copy, &folder)?;
    available(&folder, &slot)?;
    if present {
        if !profile::plain(&folder, true)? {
            fs::create_dir(&folder).map_err(|_| changed())?;
        }
        let storage = Directory::inspect(&folder)?;
        let transfer = zeekagent_sandbox::RetiredCandidate::pin(
            &slot,
            serde_json::from_value(current.identity.clone())?,
            serde_json::from_value(storage.identity.clone())?,
            binding,
        )
        .map_err(|_| changed())?;
        no_recovery(&source, &slot)?;
        unshared(&file)?;
        drop((reader, database, lock));
        transfer.archive().map_err(|_| changed())?;
        storage.verify()?;
    }
    let after = Directory::inspect(&saved)?;
    if after.identity != current.identity
        || files::identity(&files::pinned(&saved.join("native.sqlite3"))?)? != id
        || profile::plain(&slot, true)?
    {
        return Err(changed());
    }
    Ok(json!({"stage":"archived","binding_sha256":binding,
        "review_sha256":pair.review_sha256,"manifest_sha256":request.manifest_sha256}))
}

fn pin_parents(slot: &Path) -> Result<Vec<File>> {
    let ancestors: Vec<&Path> = slot
        .ancestors()
        .skip(1)
        .filter(|p| p.parent().is_some())
        .collect();
    ancestors
        .into_iter()
        .rev()
        .map(profile::pin_directory)
        .collect()
}
