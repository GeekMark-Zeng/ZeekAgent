//! Produce a sealed, data-only package from a closed database copy. This
//! process never attaches the original database to the native profile.
use rusqlite::{Connection, OpenFlags, limits::Limit};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io::{BufWriter, Read, Write},
    path::Path,
};

mod assets;
mod checkpoint;
mod entities;
mod graph;
mod input;
mod layout;
mod pack;
mod recover;
mod wire;

pub(super) use recover::{Action, recover};

const MAX: usize = 64 * 1024 * 1024;

#[derive(Debug)]
pub(super) enum Error {
    Path,
    Capacity,
    Changed,
    Database,
    Revision,
    Review,
    Configuration,
    Payload,
    Identity,
    Assets,
    Storage,
}

impl Error {
    pub(super) fn code(&self) -> &'static str {
        match self {
            Self::Path => "offline_paths",
            Self::Capacity => "available_space",
            Self::Changed => "source_changed",
            Self::Database => "database_integrity",
            Self::Revision => "source_revision",
            Self::Review => "restore_review",
            Self::Configuration => "configuration",
            Self::Payload => "checkpoint_payload",
            Self::Identity => "row_identity",
            Self::Assets => "snapshot_inventory",
            Self::Storage => "storage",
        }
    }
}
impl From<std::io::Error> for Error {
    fn from(_: std::io::Error) -> Self {
        Self::Storage
    }
}
impl From<rusqlite::Error> for Error {
    fn from(_: rusqlite::Error) -> Self {
        Self::Database
    }
}
impl From<serde_json::Error> for Error {
    fn from(_: serde_json::Error) -> Self {
        Self::Identity
    }
}
type Result<T> = std::result::Result<T, Error>;

fn sha(data: impl AsRef<[u8]>) -> String {
    hex::encode(Sha256::digest(data))
}
fn digest(value: &Value) -> Result<String> {
    let mut v = value.clone();
    v.sort_all_objects();
    Ok(format!("sha256:{}", sha(serde_json::to_vec(&v)?)))
}
fn parse(text: &str) -> Result<Value> {
    Ok(zeekagent_domain::strict_json(text)?)
}
fn field<'a>(value: &'a Value, name: &str) -> Result<&'a str> {
    value[name].as_str().ok_or(Error::Identity)
}
fn writer(path: &Path) -> Result<BufWriter<File>> {
    Ok(BufWriter::with_capacity(
        256 * 1024,
        File::create_new(path)?,
    ))
}
fn finish(mut out: BufWriter<File>) -> Result<()> {
    out.flush()?;
    out.get_ref().sync_all()?;
    Ok(())
}
fn open(path: &Path) -> Result<Connection> {
    let mut uri = url::Url::from_file_path(path).map_err(|_| Error::Path)?;
    uri.set_query(Some("mode=ro&immutable=1"));
    let db = Connection::open_with_flags(
        uri.as_str(),
        OpenFlags::SQLITE_OPEN_READ_ONLY
            | OpenFlags::SQLITE_OPEN_URI
            | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?;
    db.set_limit(Limit::SQLITE_LIMIT_LENGTH, MAX as i32)?;
    db.execute_batch("PRAGMA query_only=ON;PRAGMA trusted_schema=OFF;PRAGMA temp_store=FILE")?;
    Ok(db)
}

pub(super) fn seal_upgrade(
    copy: &Path,
    assets: &Path,
    package: &Path,
    target: &Path,
) -> Result<Value> {
    input::location(target)?;
    input::location(package)?;
    let parent = target.parent().ok_or(Error::Path)?;
    let _output = input::pin(parent)?;
    let _package = input::pin(package.parent().ok_or(Error::Path)?)?;
    let _assets = input::pin(assets)?;
    input::absent(target)?;
    let package_name = package.file_name().ok_or(Error::Path)?;
    let target_name = target.file_name().ok_or(Error::Path)?;
    let same_parent =
        parent.canonicalize()? == package.parent().ok_or(Error::Path)?.canonicalize()?;
    if parent.canonicalize()?.starts_with(assets.canonicalize()?)
        || same_parent && package_name.eq_ignore_ascii_case(target_name)
    {
        return Err(Error::Path);
    }
    publish(copy, assets, package)
}

pub(super) fn publish(copy: &Path, assets: &Path, destination: &Path) -> Result<Value> {
    let _assets = input::pin(assets)?;
    for name in [
        "zeek.db",
        "native.sqlite3",
        "service.lock",
        "restore.pending.json",
    ] {
        input::absent(&assets.join(name))?;
    }
    let parent = destination.parent().ok_or(Error::Path)?;
    let _destination = input::pin(parent)?;
    let _source = input::pin(copy.parent().ok_or(Error::Path)?)?;
    input::location(destination)?;
    input::absent(destination)?;
    let (mut pinned, source) = input::source(copy)?;
    let root = assets.canonicalize()?;
    if parent.canonicalize()?.starts_with(&root) || copy.canonicalize()?.starts_with(&root) {
        return Err(Error::Path);
    }
    let size = pinned.metadata()?.len();
    input::capacity(parent, size)?;
    let scratch = tempfile::Builder::new()
        .prefix("handoff-")
        .tempdir_in(parent)?;
    let package = scratch.path().join("transfer");
    fs::create_dir(&package)?;
    let db = open(copy)?;
    let layout = layout::Layout::inspect(&db)?;
    let mut steps = Vec::new();
    let db = if layout.revision == 26 {
        db
    } else {
        // Old layouts are projected from a verified private copy. No DDL,
        // triggers or mutable migration instructions come from source SQL.
        drop(db);
        input::capacity(parent, size.saturating_mul(2))?;
        let path = scratch.path().join("snapshot.db");
        let mut out = File::create_new(&path)?;
        if std::io::copy(&mut (&mut pinned).take(size + 1), &mut out)? != size {
            return Err(Error::Changed);
        }
        out.sync_all()?;
        drop(out);
        if input::source(&path)?.1 != source {
            return Err(Error::Changed);
        }
        if layout.revision == 10 {
            steps.push("compact")
        } else {
            steps.extend(["backup", "upgrade"]);
        }
        open(&path)?
    };
    let (archive, blocks) = graph::write(&db, &layout, &package, &source)?;
    let rows = entities::write(&db, &layout, &package)?;
    let files = assets::transfer(&db, assets, &package)?;
    drop(db);
    let manifest = json!({
        "format":"zeekagent.profile-transfer.v2",
        "source_revision":format!("current-{}",layout.revision),
        "source_sha256":source,
        "maintenance":steps,
        "target_revision":"current-26",
        "framework":layout::versions(),
        "graph":archive,
        "graph_storage":blocks,
        "entities":rows,
        "files":files
    });
    let data = serde_json::to_vec(&manifest)?;
    if data.len() > MAX {
        return Err(Error::Assets);
    }
    let mut out = writer(&package.join("manifest.json"))?;
    out.write_all(&data)?;
    finish(out)?;
    if input::source(copy)?.1 != source {
        return Err(Error::Changed);
    }
    input::absent(destination)?;
    fs::rename(&package, destination)?;
    Ok(json!({"manifest_sha256":sha(&data)}))
}
