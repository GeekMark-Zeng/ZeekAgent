//! Checks are ordered so a UNC path or a Windows name alias is rejected
//! before probing it. Open handles exclude replacement while hashing a copy.
use super::{Error, Result, field, parse};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    ffi::OsString,
    fs::{File, OpenOptions},
    io::{ErrorKind, Seek},
    path::{Component, Path},
};

pub fn capacity(root: &Path, n: u64) -> Result<()> {
    if fs2::available_space(root)? < n.saturating_add(128 * 1024 * 1024) {
        return Err(Error::Capacity);
    }
    Ok(())
}

pub fn absent(path: &Path) -> Result<()> {
    match path.symlink_metadata() {
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(()),
        _ => Err(Error::Path),
    }
}

fn portable(name: &str) -> bool {
    let stem = name
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end()
        .to_ascii_uppercase();
    !name.is_empty()
        && !name.ends_with([' ', '.'])
        && !name.contains([':', '\\', '/'])
        && !name.chars().any(char::is_control)
        && !matches!(
            stem.as_str(),
            "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
        )
        && !((stem.starts_with("LPT") || stem.starts_with("COM"))
            && stem[3..].chars().count() == 1
            && stem.ends_with(|c: char| {
                c.is_ascii_digit() || matches!(c, '\u{b9}' | '\u{b2}' | '\u{b3}')
            }))
}

pub fn location(path: &Path) -> Result<()> {
    if !path.is_absolute()
        || path.parent().is_none()
        || path.components().any(|part| match part {
            Component::Normal(n) => n.to_str().is_none_or(|s| !portable(s)),
            Component::CurDir | Component::ParentDir => true,
            _ => false,
        })
    {
        return Err(Error::Path);
    }
    #[cfg(windows)]
    if !matches!(path.components().next(),
        Some(Component::Prefix(p)) if matches!(p.kind(),std::path::Prefix::Disk(l) if zeekagent_migrate::fixed_drive(l)))
    {
        return Err(Error::Path);
    }
    Ok(())
}

fn check(path: &Path, folder: bool) -> Result<()> {
    let attr = path.symlink_metadata()?;
    if attr.is_symlink()
        || (if folder {
            !attr.is_dir()
        } else {
            !attr.is_file()
        })
    {
        return Err(Error::Path);
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if attr.file_attributes() & 0x400 != 0 {
            return Err(Error::Path);
        }
    }
    Ok(())
}

fn pin_directory(path: &Path) -> Result<File> {
    check(path, true)?;
    let mut open = OpenOptions::new();
    open.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        // BACKUP_SEMANTICS for a directory, OPEN_REPARSE_POINT for the leaf.
        open.access_mode(0).share_mode(3).custom_flags(0x0220_0000);
    }
    let item = open.open(path)?;
    if !item.metadata()?.is_dir() {
        return Err(Error::Path);
    }
    #[cfg(windows)]
    if winapi_util::file::information(&item)?.file_attributes() & 0x400 != 0 {
        return Err(Error::Path);
    }
    Ok(item)
}

pub fn pin(path: &Path) -> Result<Vec<File>> {
    location(path)?;
    let mut handles = Vec::new();
    for dir in path
        .ancestors()
        .filter(|p| p.parent().is_some())
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
    {
        handles.push(pin_directory(dir)?);
    }
    Ok(handles)
}

pub fn directory(path: &Path) -> Result<()> {
    location(path)?;
    for dir in path
        .ancestors()
        .filter(|p| p.parent().is_some())
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
    {
        check(dir, true)?;
    }
    Ok(())
}

pub fn file(path: &Path) -> Result<File> {
    location(path)?;
    let _pins = pin(path.parent().ok_or(Error::Path)?)?;
    check(path, false)?;
    let mut open = OpenOptions::new();
    open.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        open.share_mode(1).custom_flags(0x0020_0000);
    }
    let file = open.open(path)?;
    if !file.metadata()?.is_file() {
        return Err(Error::Path);
    }
    #[cfg(windows)]
    {
        let attr = winapi_util::file::information(&file)?;
        if attr.number_of_links() != 1 || attr.file_attributes() & 0x400 != 0 {
            return Err(Error::Path);
        }
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        if file.metadata()?.nlink() != 1 {
            return Err(Error::Path);
        }
    }
    Ok(file)
}

pub fn source(path: &Path) -> Result<(File, String)> {
    location(path)?;
    if path.file_name().and_then(|n| n.to_str()).is_none_or(|s| {
        ["zeek.db", "native.sqlite3"]
            .iter()
            .any(|r| s.eq_ignore_ascii_case(r))
    }) {
        return Err(Error::Path);
    }
    let mut reader = file(path)?;
    absent(&path.with_file_name("restore.pending.json"))?;
    for suffix in ["-wal", "-shm", "-journal"] {
        let mut name = OsString::from(path);
        name.push(suffix);
        absent(Path::new(&name))?;
    }
    let mut hash = Sha256::new();
    let n = std::io::copy(&mut reader, &mut hash)?;
    if n == 0 || n != reader.metadata()?.len() {
        return Err(Error::Changed);
    }
    reader.rewind()?;
    Ok((reader, hex::encode(hash.finalize())))
}

fn numbers(file: &File) -> Result<(u64, u64)> {
    #[cfg(windows)]
    {
        let attr = winapi_util::file::information(file)?;
        Ok((attr.volume_serial_number(), attr.file_index()))
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        let meta = file.metadata()?;
        Ok((meta.dev(), meta.ino()))
    }
}

pub fn identity(row: &Value) -> Result<Value> {
    let name = field(row, "canonical_root")?;
    let mut result =
        json!({"workspace_id":field(row,"id")?,"canonical_root":name,"status":"unavailable"});
    if !row["deleted_at"].is_null() {
        result["status"] = json!("deleted");
        return Ok(result);
    }
    let prior = parse(field(row, "root_identity")?)?;
    let device = prior["device"].as_u64().ok_or(Error::Identity)?;
    #[cfg(windows)]
    let device = device & u32::MAX as u64;
    let inode = prior["inode"].as_u64().ok_or(Error::Identity)?;
    let dir = Path::new(name);
    let Ok(guards) = pin(dir) else {
        return Ok(result);
    };
    if let Some(handle) = guards.last()
        && let Ok(actual) = numbers(handle)
    {
        if actual != (device, inode) {
            result["status"] = json!("changed");
        } else {
            result["status"] = json!("available");
            result["device"] = json!(device);
            result["inode"] = json!(inode);
        }
    }
    Ok(result)
}
