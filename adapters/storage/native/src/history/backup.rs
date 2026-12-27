//! Cold, authenticated, independently restorable native backups. A credential
//! master protects a fresh per-backup key. No key, credential or SQLite page is
//! written in plaintext to a backup. The caller keeps the manifest digest.
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File},
    io::{Read, Write},
    path::Path,
};

use base64::{Engine as _, engine::general_purpose::STANDARD};
use ring::aead::{AES_256_GCM, Aad, LessSafeKey, NONCE_LEN, Nonce, UnboundKey};
use rusqlite::{Connection, OptionalExtension, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use zeekagent_credentials::{Master, SystemVault};
use zeroize::Zeroizing;

use super::{
    file_digest, hash, invalid,
    package::{Object, check_file, location},
    parse, projection, regular, review,
};
use crate::{
    Error, Result,
    profile::{self, Profile},
    utc_now,
};

pub(super) mod resume;

const FORMAT: &str = "zeekagent.native-backup.v1";
const DATABASE: &str = "native.sqlite3";
const BLOCK: usize = 1024 * 1024;

/// Optional external master for operator-managed offline backups. The desktop
/// default requires no environment variable or command-line secret.
pub enum BackupKey {
    System,
    External(Master),
}
impl BackupKey {
    pub fn environment(name: &str) -> Result<Self> {
        if !name.starts_with("ZEEK_BACKUP_") || !zeekagent_credentials::valid_variable(name) {
            return Err(invalid());
        }
        let raw = Zeroizing::new(std::env::var(name).map_err(|_| missing())?);
        Ok(Self::External(
            Master::from_encoded(&raw).map_err(|_| missing())?,
        ))
    }

    fn create(&self, id: &str, key: &[u8; 32]) -> Result<(Option<String>, String)> {
        let (name, wrapped) = match self {
            Self::System => {
                let name = SystemVault::new_key_id();
                let vault = SystemVault::initialize(&name).map_err(|_| missing())?;
                (Some(name), vault.wrap_backup(id, key))
            }
            Self::External(master) => (None, master.wrap_backup(id, key)),
        };
        Ok((name, STANDARD.encode(wrapped.map_err(|_| missing())?)))
    }
    fn load(&self, header: &Header) -> Result<LessSafeKey> {
        let wrapped = STANDARD.decode(&header.wrapped).map_err(|_| invalid())?;
        let value = match (self, &header.key_id) {
            (Self::System, Some(id)) => SystemVault::load(id)
                .map_err(|_| missing())?
                .unwrap_backup(&header.id, &wrapped),
            (Self::External(master), None) => master.unwrap_backup(&header.id, &wrapped),
            _ => return Err(missing()),
        }
        .map_err(|_| missing())?;
        cipher(&value)
    }
}

fn cipher(value: &[u8; 32]) -> Result<LessSafeKey> {
    Ok(LessSafeKey::new(
        UnboundKey::new(&AES_256_GCM, value).map_err(|_| invalid())?,
    ))
}
fn missing() -> Error {
    Error::new(
        503,
        "credential_unavailable",
        "The original backup protection key is unavailable.",
    )
}
fn io(_: std::io::Error) -> Error {
    Error::unavailable()
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Header {
    format: String,
    id: String,
    key_id: Option<String>,
    wrapped: String,
    epoch: String,
    created_at: String,
    files: BTreeMap<String, Object>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    source_identity: Option<String>,
}

fn sibling(root: &Path, target: &Path) -> Result<()> {
    if root.starts_with(target) || target.starts_with(root) || target.exists() {
        return Err(invalid());
    }
    Ok(())
}

fn free(directory: &Path, files: &BTreeMap<String, Object>) -> Result<()> {
    let mut need = 64u64 * 1024 * 1024;
    for entry in files.values() {
        need = need
            .checked_add(entry.size)
            .and_then(|v| v.checked_add(entry.size.div_ceil(BLOCK as u64) * 64 + 8192))
            .ok_or_else(invalid)?;
    }
    if fs2::available_space(directory).map_err(io)? < need {
        return Err(invalid().details(json!({"check":"available_space","required":need})));
    }
    Ok(())
}

fn object(path: &Path) -> Result<Object> {
    let (size, sha256) = file_digest(regular(path)?)?;
    Ok(Object { size, sha256 })
}

fn closed(root: &Path) -> Result<()> {
    for ext in ["-wal", "-journal"] {
        let file = root.join(format!("{DATABASE}{ext}"));
        if profile::plain(&file, false)? && regular(&file)?.metadata().map_err(io)?.len() != 0 {
            return Err(invalid().details(json!({"check":"unsettled_journal"})));
        }
    }
    Ok(())
}

fn inventory(root: &Path) -> Result<BTreeMap<String, Object>> {
    inventory_of(root, false)
}

fn inventory_of(root: &Path, pinned_guard: bool) -> Result<BTreeMap<String, Object>> {
    let mut found = BTreeMap::new();
    let mut dirs = vec![root.to_owned()];
    while let Some(dir) = dirs.pop() {
        for item in fs::read_dir(dir).map_err(io)? {
            let item = item.map_err(io)?;
            let path = item.path();
            let name = path
                .strip_prefix(root)
                .map_err(|_| invalid())?
                .to_str()
                .ok_or_else(invalid)?
                .replace('\\', "/");
            if pinned_guard && name == "restore.pending.json" {
                continue;
            }
            if matches!(
                name.as_str(),
                "service.lock"
                    | "native.sqlite3-wal"
                    | "native.sqlite3-shm"
                    | "native.sqlite3-journal"
            ) {
                continue;
            }
            if item.file_type().map_err(io)?.is_dir() {
                if !profile::plain(&path, true)?
                    || !matches!(
                        name.split('/').next(),
                        Some(
                            "blobs"
                                | "agents"
                                | "skills"
                                | "commands"
                                | "mcp"
                                | "home"
                                | "plugins"
                                | "workflows"
                        )
                    )
                {
                    return Err(invalid());
                }
                dirs.push(path);
                continue;
            }
            let data = object(&path)?;
            if name != DATABASE {
                check_file(&name, &data)?;
            }
            if found.insert(name, data).is_some() {
                return Err(invalid());
            }
        }
    }
    Ok(found)
}

fn contents(db: &Connection, files: &BTreeMap<String, Object>) -> Result<()> {
    let mut q=db.prepare(
        "SELECT json_extract(snapshot_json,'$.digest'),json_extract(snapshot_json,'$.byte_length')
           FROM zeek_artifacts WHERE json_extract(snapshot_json,'$.status')='ready' UNION
         SELECT json_extract(snapshot_json,'$.manifest.digest'),json_extract(snapshot_json,'$.manifest.byte_length')
           FROM zeek_snapshots"
    )?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let digest: String = row.get(0)?;
        let name = digest.strip_prefix("sha256:").ok_or_else(invalid)?;
        let file = files.get(&format!("blobs/{name}")).ok_or_else(invalid)?;
        if file.size != row.get::<_, u64>(1)? || file.sha256 != name {
            return Err(invalid());
        }
    }
    Ok(())
}

fn allowed(db: &Connection, target: &Path) -> Result<()> {
    if db
        .prepare_cached("SELECT 1 FROM zeek_configuration_pending LIMIT 1")?
        .exists([])?
    {
        return Err(invalid().details(json!({"check":"pending_configuration"})));
    }
    let mut q =
        db.prepare("SELECT canonical_root FROM zeek_workspaces WHERE deleted_at IS NULL")?;
    for name in q.query_map([], |row| row.get::<_, String>(0))? {
        if let Ok(path) = location(Path::new(&name?), false)
            && (target.starts_with(&path) || path.starts_with(target))
        {
            return Err(invalid().details(json!({"check":"workspace_overlap"})));
        }
    }
    Ok(())
}

fn block_name(index: usize) -> String {
    format!("{index:08}.bin")
}

fn context(digest: &str, index: usize, offset: u64) -> Aad<Vec<u8>> {
    Aad::from(format!("{FORMAT}/{digest}/{index}/{offset}").into_bytes())
}

fn seal(
    source: &Path,
    dest: &Path,
    object: &Object,
    key: &LessSafeKey,
    digest: &str,
    index: usize,
) -> Result<()> {
    let mut input = regular(source)?;
    let mut output = File::create_new(dest).map_err(io)?;
    let mut buffer = Zeroizing::new(Vec::with_capacity(BLOCK + AES_256_GCM.tag_len()));
    let mut hash = Sha256::new();
    let mut cursor = 0;
    loop {
        let n = (object.size - cursor).min(BLOCK as u64) as usize;
        buffer.resize(n, 0);
        input.read_exact(&mut buffer).map_err(io)?;
        hash.update(&*buffer);
        let mut nonce = [0u8; NONCE_LEN];
        getrandom::fill(&mut nonce).map_err(|_| invalid())?;
        key.seal_in_place_append_tag(
            Nonce::assume_unique_for_key(nonce),
            context(digest, index, cursor),
            &mut *buffer,
        )
        .map_err(|_| invalid())?;
        output.write_all(&nonce).map_err(io)?;
        output.write_all(&buffer).map_err(io)?;
        cursor += n as u64;
        if cursor == object.size {
            break;
        }
    }
    if input.read(&mut [0]).map_err(io)? != 0 || hex::encode(hash.finalize()) != object.sha256 {
        return Err(invalid());
    }
    output.sync_all().map_err(io)
}

fn unseal(
    source: &Path,
    dest: &Path,
    object: &Object,
    key: &LessSafeKey,
    digest: &str,
    index: usize,
) -> Result<()> {
    let mut input = regular(source)?;
    let mut output = File::create_new(dest).map_err(io)?;
    let mut buffer = Zeroizing::new(Vec::with_capacity(BLOCK + AES_256_GCM.tag_len()));
    let mut hash = Sha256::new();
    let mut cursor = 0;
    loop {
        let n = (object.size - cursor).min(BLOCK as u64) as usize;
        let mut nonce = [0; NONCE_LEN];
        input.read_exact(&mut nonce).map_err(io)?;
        buffer.resize(n + AES_256_GCM.tag_len(), 0);
        input.read_exact(&mut buffer).map_err(io)?;
        let bytes = key
            .open_in_place(
                Nonce::assume_unique_for_key(nonce),
                context(digest, index, cursor),
                &mut buffer,
            )
            .map_err(|_| invalid().details(json!({"check":"authenticated_object"})))?;
        if bytes.len() != n {
            return Err(invalid());
        }
        output.write_all(bytes).map_err(io)?;
        hash.update(bytes);
        cursor += n as u64;
        if cursor == object.size {
            break;
        }
    }
    if input.read(&mut [0]).map_err(io)? != 0 || hex::encode(hash.finalize()) != object.sha256 {
        return Err(invalid());
    }
    output.sync_all().map_err(io)
}

fn publish(dir: tempfile::TempDir, dest: &Path) -> Result<()> {
    if fs::symlink_metadata(dest).is_ok() {
        return Err(invalid());
    }
    fs::rename(dir.path(), dest).map_err(io)?;
    // The directory now has a new identity. Avoid removing anything later
    // created under its previous temporary name.
    let _ = dir.keep();
    Ok(())
}

pub fn backup(source: &Path, target: &Path, protection: &BackupKey) -> Result<Value> {
    let source = location(source, false)?;
    let target = location(target, true)?;
    sibling(&source, &target)?;
    if !profile::plain(&source.join(DATABASE), false)? {
        return Err(invalid());
    }
    closed(&source)?;
    let profile = Profile::claim(source)?;
    let db = Profile::reader(&profile.file)?;
    super::ready(&db)?;
    review::integrity(&db)?;
    allowed(&db, &target)?;
    let epoch = db.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
        r.get(0)
    })?;
    let files = inventory(&profile.root)?;
    contents(&db, &files)?;
    let (ownership, _predecessors) = resume::provenance(&db, &profile.root)?;
    let parent = target.parent().ok_or_else(invalid)?;
    free(parent, &files)?;
    let scratch = tempfile::tempdir_in(parent).map_err(io)?;
    let id = crate::new_id("backup");
    let mut raw = Zeroizing::new([0; 32]);
    getrandom::fill(raw.as_mut()).map_err(|_| invalid())?;
    let (key_id, wrapped) = protection.create(&id, &raw)?;
    let key = cipher(&raw)?;
    let header = Header {
        format: FORMAT.into(),
        source_identity: ownership,
        id,
        key_id,
        wrapped,
        epoch,
        created_at: utc_now(),
        files,
    };
    let bytes = serde_json::to_vec(&header)?;
    if bytes.len() > 64 * 1024 * 1024 {
        return Err(invalid());
    }
    let digest = hash(&bytes);
    for (index, (name, object)) in header.files.iter().enumerate() {
        let path = profile.root.join(name);
        location(path.parent().ok_or_else(invalid)?, false)?;
        seal(
            &path,
            &scratch.path().join(block_name(index)),
            object,
            &key,
            &digest,
            index,
        )?;
    }
    closed(&profile.root)?;
    if inventory(&profile.root)? != header.files {
        return Err(invalid());
    }
    let mut file = File::create_new(scratch.path().join("backup.json")).map_err(io)?;
    file.write_all(&bytes).map_err(io)?;
    file.sync_all().map_err(io)?;
    drop(file);
    publish(scratch, &target)?;
    Ok(json!({"backup_sha256":digest,"objects":header.files.len(),"id":header.id,"stage":"sealed"}))
}

fn read_header(input: &Path, expected: &str) -> Result<Header> {
    let mut bytes = vec![];
    regular(&input.join("backup.json"))?
        .take(64 * 1024 * 1024 + 1)
        .read_to_end(&mut bytes)
        .map_err(io)?;
    if bytes.len() > 64 * 1024 * 1024 || hash(&bytes) != expected {
        return Err(invalid());
    }
    let header: Header = serde_json::from_slice(&bytes)?;
    if header.format != FORMAT
        || !header.files.contains_key(DATABASE)
        || header.files.len() + 1 != fs::read_dir(input).map_err(io)?.count()
    {
        return Err(invalid());
    }
    let mut seen = BTreeSet::new();
    for (name, item) in &header.files {
        if name != DATABASE {
            check_file(name, item)?;
        }
        if !seen.insert(name.to_lowercase()) {
            return Err(invalid());
        }
    }
    Ok(header)
}

/// Always unpack into a new, non-bootable staging directory. The database
/// receives its final filename only after the review barrier has committed.
fn unpack(
    input: &Path,
    parent: &Path,
    expected: &str,
    protection: &BackupKey,
) -> Result<(tempfile::TempDir, Header)> {
    let header = read_header(input, expected)?;
    let key = protection.load(&header)?;
    free(parent, &header.files)?;
    let candidate = tempfile::tempdir_in(parent).map_err(io)?;
    for (index, (name, object)) in header.files.iter().enumerate() {
        let dest = candidate.path().join(if name == DATABASE {
            "candidate.sqlite"
        } else {
            name
        });
        let parent = dest.parent().ok_or_else(invalid)?;
        fs::create_dir_all(parent).map_err(io)?;
        location(parent, false)?;
        unseal(
            &input.join(block_name(index)),
            &dest,
            object,
            &key,
            expected,
            index,
        )?;
    }
    let db = Profile::reader(&candidate.path().join("candidate.sqlite"))?;
    crate::store::verify_layout(&db)?;
    let (app,version,epoch):(i64,i64,String)=db.query_row(
        "SELECT application_id,user_version,epoch FROM pragma_application_id,pragma_user_version,native_profile
         WHERE id=1",[],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))
    )?;
    if app != profile::APP_ID || version != profile::REVISION || epoch != header.epoch {
        return Err(invalid());
    }
    super::ready(&db)?;
    review::integrity(&db)?;
    contents(&db, &header.files)?;
    Ok((candidate, header))
}

pub fn validate_backup(input: &Path, expected: &str, protection: &BackupKey) -> Result<Value> {
    let input = location(input, false)?;
    let (_stage, header) = unpack(
        &input,
        input.parent().ok_or_else(invalid)?,
        expected,
        protection,
    )?;
    Ok(
        json!({"backup_sha256":expected,"objects":header.files.len(),"id":header.id,"stage":"verified"}),
    )
}

fn blockers(db: &Connection) -> Result<BTreeSet<String>> {
    let mut issues = BTreeSet::new();
    // Restoring a snapshot taken during observation cannot implicitly
    // close the old writer's rollback window, even with no pending runs.
    if !super::cutover::transferable(db)? {
        issues.insert("incomplete_cutover".into());
    }
    if super::probes::has_pending(db)? {
        issues.insert("unfinished_job".into());
    }
    for (sql, code) in [
        (
            "SELECT 1 FROM zeek_operations WHERE status IN ('running','unknown')",
            "unsettled_effects",
        ),
        (
            "SELECT 1 FROM zeek_processes WHERE status NOT IN ('exited','failed')",
            "unsettled_processes",
        ),
        (
            "SELECT 1 FROM zeek_model_requests WHERE receipt_json IS NULL",
            "unconfirmed_provider_request",
        ),
        (
            "SELECT 1 FROM zeek_approvals WHERE status='pending'",
            "pending_approvals",
        ),
        (
            "SELECT 1 FROM zeek_runs WHERE status NOT IN ('succeeded','cancelled','failed')",
            "unfinished_execution",
        ),
        (
            "SELECT 1 FROM zeek_configuration_pending",
            "pending_configuration",
        ),
    ] {
        if db.prepare_cached(sql)?.exists([])? {
            issues.insert(code.into());
        }
    }
    Ok(issues)
}

pub fn restore(
    input: &Path,
    target: &Path,
    expected: &str,
    protection: &BackupKey,
) -> Result<Value> {
    restored_copy(input, target, expected, protection, false)
}

/// Reclaim free pages only in an unpublished, authenticated scratch database.
/// Logical contents, restore provenance and the review barrier remain intact.
pub fn compact(
    input: &Path,
    target: &Path,
    expected: &str,
    protection: &BackupKey,
) -> Result<Value> {
    restored_copy(input, target, expected, protection, true)
}

fn reclaim_pages(db: &Connection, directory: &Path, size: u64) -> Result<()> {
    let need = size.saturating_mul(2).saturating_add(64 * 1024 * 1024);
    if fs2::available_space(directory).map_err(io)? < need {
        return Err(invalid().details(json!({"check":"available_space","required":need})));
    }
    // A deleted high-water mark may be greater than every remaining ID.
    // It lives in SQLite metadata outside the application projection.
    let counters = || -> Result<Vec<(String, i64)>> {
        let mut query = db.prepare("SELECT name,seq FROM sqlite_sequence ORDER BY name,seq")?;
        Ok(query
            .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<rusqlite::Result<_>>()?)
    };
    let reserved = counters()?;
    let projection = review::backup_digest(db)?;
    db.execute_batch("VACUUM")?;
    crate::store::verify_layout(db)?;
    review::integrity(db)?;
    if counters()? != reserved || review::backup_digest(db)? != projection {
        return Err(invalid());
    }
    Ok(())
}

fn restored_copy(
    input: &Path,
    target: &Path,
    expected: &str,
    protection: &BackupKey,
    compact: bool,
) -> Result<Value> {
    let input = location(input, false)?;
    let target = location(target, true)?;
    sibling(&input, &target)?;
    let (candidate, mut header) = unpack(
        &input,
        target.parent().ok_or_else(invalid)?,
        expected,
        protection,
    )?;
    let source = candidate.path().join("candidate.sqlite");
    let mut db = Connection::open_with_flags(
        &source,
        rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE | rusqlite::OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )?;
    db.execute_batch("PRAGMA trusted_schema=OFF; PRAGMA foreign_keys=ON; PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;")?;
    let original_size = header.files.get(DATABASE).ok_or_else(invalid)?.size;
    if compact {
        allowed(&db, &target)?;
        reclaim_pages(&db, candidate.path(), original_size)?;
    }
    let tx = db.transaction()?;
    allowed(&tx, &target)?;
    let epoch = crate::new_id("epoch");
    let issues = blockers(&tx)?;
    let origin = resume::origin(&tx, &header, candidate.path(), &target)?;
    if tx.execute(
        "UPDATE native_profile SET epoch=? WHERE epoch=? AND id=1",
        [&epoch, &header.epoch],
    )? != 1
    {
        return Err(invalid());
    }
    tx.execute("UPDATE zeek_events SET epoch=?", [&epoch])?;
    tx.execute(
        "UPDATE zeek_grants SET version=version+1,snapshot_json=json_set(snapshot_json,
        '$.version',version+1,'$.updated_at',?1,'$.revoked_at',?1)
        WHERE json_extract(snapshot_json,'$.revoked_at') IS NULL",
        [utc_now()],
    )?;
    crate::hyper::after_backup_restore(&tx, &epoch)?;
    super::cutover::after_restore(&tx)?;
    crate::configuration::verify_plugins_at(&tx, candidate.path())?;
    crate::configuration::relocate_profile(&tx, &target)?;
    crate::workflows::relocate_profile(&tx, &target)?;
    header.files.remove(DATABASE);
    let mut report = json!({"format":"zeekagent.backup-review.v1","backup_sha256":expected,
        "epoch":epoch,"projection_sha256":review::backup_digest(&tx)?,"contents":hash(serde_json::to_vec(&header.files)?),
        "blockers":issues,"objects":header.files.len()+1,"id":header.id});
    if let Some(origin) = origin {
        report["origin"] = origin;
    }
    let raw = report.to_string();
    let digest = hash(&raw);
    tx.execute(
        "INSERT INTO zeek_backup_review(id,backup_digest,review_digest,review_json) VALUES(1,?,?,?)
         ON CONFLICT(id) DO UPDATE SET backup_digest=excluded.backup_digest,review_digest=excluded.review_digest,
              review_json=excluded.review_json,activated_at=NULL",params![expected,digest,raw])?;
    review::integrity(&tx)?;
    tx.commit()?;
    drop(db);
    fs::rename(source, candidate.path().join(DATABASE)).map_err(io)?;
    closed(candidate.path())?;
    let mut result =
        json!({"stage":"review","review_sha256":digest,"backup_sha256":expected,"review":report});
    if compact {
        let size = fs::metadata(candidate.path().join(DATABASE))
            .map_err(io)?
            .len();
        result["compaction"] = json!({
            "original_bytes":original_size, "candidate_bytes":size,
            "reclaimed_bytes":original_size.saturating_sub(size)
        });
    }
    publish(candidate, &target)?;
    Ok(result)
}

pub(super) fn marker(db: &Connection) -> Result<Option<Value>> {
    let row:Option<(String,String,String,bool)>=db.prepare_cached(
        "SELECT backup_digest,review_digest,review_json,activated_at IS NOT NULL FROM zeek_backup_review WHERE id=1"
    )?.query_row([],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional()?;
    let Some((backup, digest, raw, active)) = row else {
        return Ok(None);
    };
    let report = parse(&raw)?;
    let epoch: String = db.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
        r.get(0)
    })?;
    if report["epoch"] != epoch
        || report["format"] != "zeekagent.backup-review.v1"
        || hash(&raw) != digest
        || report["backup_sha256"] != backup
        || !report["blockers"].is_array()
        || active && report["blockers"] != json!([])
        || !resume::valid_fence(&report, active)?
    {
        return Err(invalid());
    }
    let stage = if active { "activated" } else { "review" };
    Ok(Some(
        json!({"stage":stage,"backup_sha256":backup,"review_sha256":digest,"review":report}),
    ))
}

pub(super) fn verify(db: &Connection, root: &Path, expected: &str) -> Result<Value> {
    let summary = marker(db)?.ok_or_else(invalid)?;
    let report = &summary["review"];
    let mut files = inventory(root)?;
    files.remove(DATABASE);
    if summary["stage"] != "review"
        || summary["review_sha256"] != expected
        || report["projection_sha256"] != review::backup_digest(db)?
        || report["contents"] != hash(serde_json::to_vec(&files)?)
        || report["blockers"] != json!(resume::remaining(db, report)?)
    {
        return Err(invalid());
    }
    contents(db, &files)?;
    review::integrity(db)?;
    Ok(report.clone())
}

pub(super) fn activate(db: &Connection, root: &Path, expected: &str) -> Result<Value> {
    let report = verify(db, root, expected)?;
    if report["blockers"] != json!([]) {
        return Err(invalid());
    }
    projection::require_current_roots(db, root)?;
    if db.execute("UPDATE zeek_backup_review SET activated_at=? WHERE review_digest=? AND activated_at IS NULL",
        params![utc_now(),expected])?!=1{return Err(invalid());}
    super::ready(db)?;
    marker(db)?.ok_or_else(invalid)
}
