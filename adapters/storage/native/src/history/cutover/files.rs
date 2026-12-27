//! Bind two ordinary, disjoint roots. The legacy marker is deliberately
//! NOT a recovery plan: old startup rejects its presence and the old repair
//! parser rejects the foreign shape. Never replace any existing marker.
use super::{Pair, changed, runtime};
use crate::{
    Result,
    history::{
        invalid,
        package::{Manifest, location, verify_object},
    },
    profile,
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
};

const GUARD: &str = "restore.pending.json";
const OLD: &str = "zeek.db";

#[derive(Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub(super) struct Directory {
    pub path: PathBuf,
    pub identity: Value,
}

impl Directory {
    pub fn inspect(raw: &Path) -> Result<Self> {
        let path = location(raw, false)?;
        let identity = crate::conversations::workspaces::identity(&path).map_err(|_| changed())?;
        Ok(Self { path, identity })
    }
    pub fn verify(&self) -> Result<()> {
        if Self::inspect(&self.path)? != *self {
            return Err(changed());
        }
        Ok(())
    }
}

#[derive(Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub(super) struct Resource {
    pub path: PathBuf,
    pub bytes: u64,
    pub sha256: String,
    pub(super) identity: Value,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bundle: Option<runtime::Bundle>,
}

pub(in crate::history) fn pinned(path: &Path) -> Result<File> {
    let parent = path.parent().ok_or_else(changed)?;
    location(parent, false)?;
    pinned_leaf(path)
}

fn pinned_leaf(path: &Path) -> Result<File> {
    if !profile::plain(path, false)? {
        return Err(changed());
    }
    let mut options = OpenOptions::new();
    options.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        options.share_mode(1).custom_flags(0x00200000);
    }
    let f = options.open(path).map_err(|_| changed())?;
    profile::one_link(&f)?;
    if !profile::regular_metadata(&f.metadata().map_err(|_| changed())?, false)
        || !profile::plain(path, false)?
    {
        return Err(changed());
    }
    Ok(f)
}

/// One-off runtime inventory. Validate each directory once while its complete
/// ancestry stays pinned against replacement. The caller retains the handles
/// across the database commit. Other platforms recheck every file path.
pub(super) struct Inventory<'a> {
    pins: &'a mut Vec<File>,
    #[cfg(windows)]
    directories: std::collections::BTreeSet<PathBuf>,
}

impl<'a> Inventory<'a> {
    pub(super) fn start(root: &Path, pins: &'a mut Vec<File>) -> Result<Self> {
        location(root, false)?;
        #[cfg(windows)]
        {
            let parents = root
                .ancestors()
                .skip(1)
                .filter(|p| p.parent().is_some())
                .collect::<Vec<_>>();
            for path in parents.into_iter().rev() {
                pins.push(profile::pin_directory(path)?);
            }
        }
        Ok(Self {
            pins,
            #[cfg(windows)]
            directories: Default::default(),
        })
    }

    pub(super) fn directory(&mut self, dir: &Path) -> Result<()> {
        #[cfg(windows)]
        {
            if !self.directories.is_empty()
                && !self.directories.contains(dir.parent().ok_or_else(changed)?)
            {
                return Err(changed());
            }
            self.pins.push(profile::pin_directory(dir)?);
            // Check canonical spelling after acquiring the no-rename handle.
            if dir.canonicalize().map_err(|_| changed())? != dir
                || !self.directories.insert(dir.to_owned())
            {
                return Err(changed());
            }
        }
        #[cfg(not(windows))]
        if !profile::plain(dir, true)? {
            return Err(changed());
        }
        Ok(())
    }

    pub(super) fn file(&self, path: &Path) -> Result<File> {
        #[cfg(windows)]
        {
            if !self
                .directories
                .contains(path.parent().ok_or_else(changed)?)
            {
                return Err(changed());
            }
            pinned_leaf(path)
        }
        #[cfg(not(windows))]
        pinned(path)
    }

    pub(super) fn retain(&mut self, file: File) {
        self.pins.push(file);
    }
}

pub(super) fn registration_barrier(root: &Path) -> Result<File> {
    let owner = pinned(&root.join("service.lock"))?;
    owner.try_lock_shared().map_err(|_| changed())?;
    Ok(owner)
}

#[cfg(windows)]
pub(in crate::history) fn identity(f: &File) -> Result<Value> {
    let meta = winapi_util::file::information(f).map_err(|_| changed())?;
    Ok(json!({"device":meta.volume_serial_number(),"inode":meta.file_index()}))
}
#[cfg(unix)]
pub(in crate::history) fn identity(f: &File) -> Result<Value> {
    use std::os::unix::fs::MetadataExt;
    let meta = f.metadata().map_err(|_| changed())?;
    Ok(json!({"device":meta.dev(),"inode":meta.ino()}))
}
#[cfg(not(any(windows, unix)))]
pub(in crate::history) fn identity(_: &File) -> Result<Value> {
    Err(changed())
}

impl Resource {
    pub fn inspect(path: &Path) -> Result<(Self, File)> {
        let name = path
            .file_name()
            .and_then(|n| n.to_str())
            .filter(|s| !s.is_empty() && !s.ends_with([' ', '.']) && !s.contains(':'))
            .ok_or_else(invalid)?;
        let parent = location(path.parent().ok_or_else(changed)?, false)?;
        let exact = parent.join(name);
        let mut f = pinned(&exact)?;
        if exact.canonicalize().map_err(|_| changed())? != exact {
            return Err(changed());
        }
        let mut digest = Sha256::new();
        let bytes = std::io::copy(&mut f, &mut digest).map_err(|_| changed())?;
        if bytes == 0 || f.metadata().map_err(|_| changed())?.len() != bytes {
            return Err(changed());
        }
        Ok((
            Self {
                path: exact,
                bytes,
                sha256: hex::encode(digest.finalize()),
                identity: identity(&f)?,
                bundle: None,
            },
            f,
        ))
    }
    pub fn verify(&self) -> Result<File> {
        let (current, pin) = Self::inspect(&self.path)?;
        if current != *self {
            return Err(changed());
        }
        Ok(pin)
    }
}

pub(super) struct Guards {
    pub source: File,
    pub marker: Option<File>,
    pub files: Vec<File>,
}

pub(super) fn locked(root: &Path) -> Result<File> {
    if !profile::plain(&root.join(OLD), false)?
        || profile::plain(&root.join("native.sqlite3"), false)?
    {
        return Err(changed());
    }
    let lock = profile::service_lock(root)?;
    for suffix in ["-wal", "-shm", "-journal"] {
        if profile::plain(&root.join(format!("{OLD}{suffix}")), false)? {
            return Err(changed());
        }
    }
    Ok(lock)
}

pub(super) fn sources(
    root: &Path,
    copy: &Path,
    old: &Path,
    new: &Path,
) -> Result<([Resource; 4], Guards)> {
    let lock = locked(root)?;
    let (source, f1) = Resource::inspect(&root.join(OLD))?;
    let (backup, f2) = Resource::inspect(copy)?;
    let (old, f3) = Resource::inspect(old)?;
    let (new, f4) = Resource::inspect(new)?;
    if source.sha256 != backup.sha256
        || source.identity == backup.identity
        || old.identity == new.identity
        || old.sha256 == new.sha256
        || [old.sha256.as_str(), new.sha256.as_str()].contains(&source.sha256.as_str())
    {
        return Err(changed());
    }
    Ok((
        [source, backup, old, new],
        Guards {
            source: lock,
            marker: None,
            files: vec![f1, f2, f3, f4],
        },
    ))
}

pub(super) fn assets(root: &Path, manifest: &Manifest) -> Result<()> {
    for (name, file) in &manifest.files {
        verify_object(root, name, file)?;
    }
    // Files present only on the live service must not acquire access after
    // the operator approved a different set. Unreferenced content blobs
    // are immaterial and are not exposed to the new service.
    for sub in [
        "config.yaml",
        "mcp.json",
        "AGENTS.md",
        "home/.agents/AGENTS.md",
        "agents",
        "skills",
        "mcp",
        "commands",
        "home/.agents/skills",
        "workflows",
        "plugins",
    ] {
        let path = root.join(sub);
        let mut cursor = root.to_owned();
        let mut missing = false;
        for part in sub.split('/') {
            cursor.push(part);
            match cursor.symlink_metadata() {
                Ok(meta) => {
                    if !profile::plain(&cursor, meta.is_dir())? {
                        return Err(changed());
                    }
                }
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                    missing = true;
                    break;
                }
                Err(_) => return Err(changed()),
            }
        }
        if missing {
            continue;
        }
        let mut pending = vec![path];
        while let Some(path) = pending.pop() {
            if path.is_dir() && profile::plain(&path, true)? {
                for entry in fs::read_dir(&path).map_err(|_| changed())? {
                    pending.push(entry.map_err(|_| changed())?.path());
                }
            } else {
                let name = path
                    .strip_prefix(root)
                    .ok()
                    .and_then(Path::to_str)
                    .ok_or_else(changed)?
                    .replace('\\', "/");
                if !manifest.files.contains_key(&name) {
                    return Err(changed());
                }
            }
        }
    }
    Ok(())
}

fn stamp(digest: &str) -> Result<Vec<u8>> {
    Ok(serde_json::to_vec(
        &json!({"guard":"zeekagent.retired-writer.v1","binding_sha256":digest}),
    )?)
}

pub(in crate::history) fn marker(root: &Path, digest: &str, install: bool) -> Result<File> {
    let file = root.join(GUARD);
    guarded_file(&file, &stamp(digest)?, install)
}

pub(super) fn stage_marker(file: &Path, body: &[u8]) -> Result<tempfile::NamedTempFile> {
    let parent = file.parent().ok_or_else(changed)?;
    let mut temp = tempfile::NamedTempFile::new_in(parent).map_err(|_| changed())?;
    temp.write_all(body).map_err(|_| changed())?;
    temp.as_file().sync_all().map_err(|_| changed())?;
    Ok(temp)
}

pub(super) fn guarded_file(file: &Path, body: &[u8], install: bool) -> Result<File> {
    if !profile::plain(file, false)? {
        if !install {
            return Err(changed());
        }
        drop(
            stage_marker(file, body)?
                .persist_noclobber(file)
                .map_err(|_| changed())?,
        );
    }
    let mut handle = pinned(file)?;
    let mut verified = vec![];
    (&mut handle)
        .take(body.len() as u64 + 1)
        .read_to_end(&mut verified)
        .map_err(|_| changed())?;
    if verified != body {
        return Err(changed());
    }
    Ok(handle)
}

pub(super) fn guard_present(root: &Path) -> Result<bool> {
    profile::plain(&root.join(GUARD), false)
}

pub(super) fn ensure_clear(root: &Path) -> Result<()> {
    if guard_present(root)? {
        return Err(changed());
    }
    Ok(())
}

pub(super) fn release(pair: &Pair, digest: &str) -> Result<()> {
    let root = &pair.legacy.path;
    let file = root.join(GUARD);
    if !profile::plain(&file, false)? {
        return Ok(());
    }
    #[cfg(windows)]
    zeekagent_sandbox::remove_cutover_guard(
        root,
        serde_json::from_value(pair.legacy.identity.clone())?,
        digest,
    )
    .map_err(|_| changed())?;
    #[cfg(not(windows))]
    {
        drop(marker(root, digest, false)?);
        fs::remove_file(&file).map_err(|_| changed())?;
    }
    ensure_clear(root)
}

pub(super) fn check(pair: &Pair, digest: &str, all: bool) -> Result<Guards> {
    pair.legacy.verify()?;
    pair.native.verify()?;
    let source = locked(&pair.legacy.path)?;
    let mut files = runtime::verify(&pair.service, runtime::Role::Native, all)?;
    files.extend(runtime::verify(&pair.previous, runtime::Role::Legacy, all)?);
    if all {
        files.push(pair.original.verify()?);
        files.push(pair.backup.verify()?);
    } else {
        let db = pinned(&pair.original.path)?;
        if identity(&db)? != pair.original.identity
            || db.metadata().map_err(|_| changed())?.len() != pair.original.bytes
        {
            return Err(changed());
        }
        files.push(db);
    }
    Ok(Guards {
        source,
        marker: Some(marker(&pair.legacy.path, digest, false)?),
        files,
    })
}
