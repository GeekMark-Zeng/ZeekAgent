//! Extract the chosen side of a stopped replacement into a new directory.
//! Never repair in place, replay a journal against an original, or accept a
//! retirement fence as evidence of a replacement.
use super::{Error, Result, input, open, parse, sha};
use clap::ValueEnum;
use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeSet,
    fs::{self, File},
    io::{Read, Seek},
    path::{Path, PathBuf},
};

#[derive(Clone, Copy, ValueEnum)]
pub(crate) enum Action {
    /// Extract the prepared database after verifying its sealed rescue set.
    Finish,
    /// Extract the original files, including any recorded SQLite side files.
    Rollback,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Journal {
    schema_version: String,
    restore_id: String,
    data_directory: PathBuf,
    staged_digest: String,
    previous_files: Vec<Rescue>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Rescue {
    name: String,
    digest: String,
}

fn valid(value: &str, n: usize) -> bool {
    value.len() == n
        && value
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn authenticated(path: &Path, digest: &str) -> Result<File> {
    let expected = digest
        .strip_prefix("sha256:")
        .filter(|v| valid(v, 64))
        .ok_or(Error::Review)?;
    let mut file = input::file(path)?;
    let mut hash = Sha256::new();
    std::io::copy(&mut file, &mut hash)?;
    if hex::encode(hash.finalize()) != expected {
        return Err(Error::Changed);
    }
    file.rewind()?;
    Ok(file)
}

fn same_path(a: &Path, b: &Path) -> bool {
    #[cfg(windows)]
    {
        a.to_string_lossy().to_lowercase() == b.to_string_lossy().to_lowercase()
    }
    #[cfg(not(windows))]
    {
        a == b
    }
}

fn overlaps(a: &Path, b: &Path) -> bool {
    a.ancestors().any(|dir| same_path(dir, b)) || b.ancestors().any(|dir| same_path(dir, a))
}

pub(crate) fn recover(
    action: Action,
    snapshot: &Path,
    recorded: &Path,
    target: &Path,
    expected: &str,
) -> Result<Value> {
    input::location(recorded)?;
    input::location(target)?;
    let _source = input::pin(snapshot)?;
    let parent = target.parent().ok_or(Error::Path)?;
    let _output = input::pin(parent)?;
    input::absent(target)?;
    if !valid(expected, 64)
        || overlaps(snapshot, recorded)
        || overlaps(target, recorded)
        || overlaps(
            &parent
                .canonicalize()?
                .join(target.file_name().ok_or(Error::Path)?),
            &snapshot.canonicalize()?,
        )
    {
        return Err(Error::Path);
    }
    for name in ["service.lock", "native.sqlite3"] {
        input::absent(&snapshot.join(name))?;
    }
    let path = snapshot.join("restore.pending.json");
    let mut marker = input::file(&path)?;
    let mut raw = String::new();
    (&mut marker).take(65537).read_to_string(&mut raw)?;
    if raw.len() > 65536 || sha(&raw) != expected {
        return Err(Error::Changed);
    }
    let journal: Journal = serde_json::from_value(parse(&raw)?)?;
    let suffix = journal
        .restore_id
        .strip_prefix("restore_")
        .filter(|v| valid(v, 32))
        .ok_or(Error::Review)?;
    if journal.schema_version != "zeek.restore-journal/1"
        || !same_path(&journal.data_directory, recorded)
        || !journal
            .staged_digest
            .strip_prefix("sha256:")
            .is_some_and(|v| valid(v, 64))
    {
        return Err(Error::Review);
    }
    // Only resolve the asserted local owner after the journal matches it.
    // Windows short names may spell the same location differently.
    if let Ok(_owner) = input::pin(recorded) {
        let owner = recorded.canonicalize()?;
        if overlaps(&owner, &snapshot.canonicalize()?) || parent.canonicalize()?.starts_with(&owner)
        {
            return Err(Error::Path);
        }
    }
    let mut names = BTreeSet::new();
    let rescue = snapshot.join(format!("rescue_{suffix}"));
    let mut files = Vec::new();
    let mut size = 0u64;
    for item in &journal.previous_files {
        let name = match item.name.as_str() {
            "zeek.db" => "stopped.db",
            "zeek.db-wal" => "stopped.db-wal",
            "zeek.db-shm" => "stopped.db-shm",
            _ => return Err(Error::Review),
        };
        if !names.insert(name) {
            return Err(Error::Review);
        }
        let file = authenticated(&rescue.join(&item.name), &item.digest)?;
        size = size
            .checked_add(file.metadata()?.len())
            .ok_or(Error::Capacity)?;
        files.push((name, file, &item.digest));
    }
    if !files.is_empty() && !names.contains("stopped.db") {
        return Err(Error::Review);
    }
    let label = match action {
        Action::Finish => {
            let stage = snapshot.join(format!(".{}", journal.restore_id));
            let file = authenticated(&stage.join("zeek.db"), &journal.staged_digest)?;
            for n in ["zeek.db-wal", "zeek.db-shm", "zeek.db-journal"] {
                input::absent(&stage.join(n))?;
            }
            size = file.metadata()?.len();
            files = vec![("stopped.db", file, &journal.staged_digest)];
            "finish"
        }
        Action::Rollback if files.is_empty() => return Err(Error::Review),
        Action::Rollback => "rollback",
    };
    input::capacity(parent, size)?;
    let draft = tempfile::Builder::new()
        .prefix("recover-")
        .tempdir_in(parent)?;
    let mut receipts = json!({});
    for (name, mut file, digest) in files {
        let dest = draft.path().join(name);
        let mut out = File::create_new(&dest)?;
        std::io::copy(&mut file, &mut out)?;
        out.sync_all()?;
        drop(out);
        authenticated(&dest, digest)?;
        receipts[name] = json!(digest);
    }
    if matches!(action, Action::Finish) {
        let staged = open(&draft.path().join("stopped.db"))?;
        if staged.query_row("PRAGMA integrity_check", [], |r| r.get::<_, String>(0))? != "ok"
            || staged.prepare("PRAGMA foreign_key_check")?.exists([])?
        {
            return Err(Error::Database);
        }
    }
    authenticated(&path, &format!("sha256:{expected}"))?;
    input::absent(target)?;
    fs::rename(draft.path(), target)?;
    let _ = draft.keep();
    Ok(
        json!({"stage":"extracted","action":label,"journal_sha256":expected,"files":receipts,
        "side_files":matches!(action,Action::Rollback)&&names.len()>1}),
    )
}
