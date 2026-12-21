//! Local configuration sources. The caller must acquire current database ownership
//! before publication. No path in a request body can select a different root.
use super::{Error, Result, conflict, forbidden, too_large};
use crate::conversations::workspaces;
use rusqlite::{Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::{Component, Path, PathBuf},
};

pub(super) const LIMIT: usize = 4 * 1024 * 1024;

pub(super) fn hash(content: Option<&[u8]>) -> String {
    content.map_or_else(
        || "missing".into(),
        |v| format!("sha256:{}", hex::encode(Sha256::digest(v))),
    )
}

#[derive(Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Scope {
    pub id: Option<String>,
    pub root: PathBuf,
    pub identity: Value,
    pub location_epoch: i64,
}

impl Scope {
    pub fn key(&self) -> &str {
        self.id.as_deref().unwrap_or_default()
    }

    pub(super) fn load(
        db: &Connection,
        profile: &Path,
        id: Option<&str>,
        writable: bool,
    ) -> Result<Self> {
        if let Some(id) = id {
            let (root, identity, location_epoch, archived): (String, String, i64, bool) = db
                .query_row(
                    "SELECT canonical_root,root_identity,location_epoch,archived_at IS NOT NULL
                FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL",
                    [id],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
                )
                .optional()?
                .ok_or_else(Error::missing)?;
            if archived && writable {
                return Err(forbidden());
            }
            Ok(Self {
                id: Some(id.into()),
                root: root.into(),
                identity: serde_json::from_str(&identity)?,
                location_epoch,
            })
        } else {
            Ok(Self {
                id: None,
                root: profile.to_path_buf(),
                identity: Value::Null,
                location_epoch: 0,
            })
        }
    }

    /// Called outside a write transaction. Workspace identity was pinned at registration.
    pub fn pin_identity(&mut self) -> Result<()> {
        let _held = self.pin_root()?;
        self.identity = workspaces::identity(&self.root).map_err(|_| forbidden())?;
        Ok(())
    }

    pub fn verify(&self, db: &Connection, profile: &Path, writable: bool) -> Result<()> {
        let current = Self::load(db, profile, self.id.as_deref(), writable)?;
        if current.location_epoch != self.location_epoch
            || current.root != self.root
            || self.id.is_some() && current.identity != self.identity
        {
            return Err(conflict());
        }
        Ok(())
    }

    pub fn file(&self, path: &str) -> String {
        if self.id.is_some() {
            format!(".zeek/{path}")
        } else {
            path.into()
        }
    }

    fn pin_root(&self) -> Result<Vec<File>> {
        if !self.root.is_absolute() || self.root.parent().is_none() {
            return Err(forbidden());
        }
        #[cfg(windows)]
        {
            use std::path::Prefix;
            if !matches!(self.root.components().next(),Some(Component::Prefix(p))
                if matches!(p.kind(),Prefix::Disk(_)|Prefix::VerbatimDisk(_)))
            {
                return Err(forbidden());
            }
        }
        let mut ancestors = self
            .root
            .ancestors()
            .filter(|p| p.parent().is_some())
            .collect::<Vec<_>>();
        let mut pins = Vec::new();
        while let Some(path) = ancestors.pop() {
            pins.push(pin(path)?);
        }
        if (!self.identity.is_null() || self.id.is_some())
            && workspaces::identity(&self.root).map_err(|_| forbidden())? != self.identity
        {
            return Err(conflict());
        }
        Ok(pins)
    }

    /// Returns None for a missing parent when inspecting a resource. Creating the parent
    /// is reserved for the publication phase of an already authorized write.
    pub(super) fn parent(&self, path: &str, create: bool) -> Result<Option<(PathBuf, Vec<File>)>> {
        let mut pins = self.pin_root()?;
        let mut parts = path.split('/').peekable();
        let mut current = self.root.clone();
        if self.id.is_some() && !path.starts_with(".zeek/") {
            return Err(forbidden());
        }
        while let Some(component) = parts.next() {
            normal(component)?;
            current.push(component);
            if parts.peek().is_none() {
                return Ok(Some((current, pins)));
            }
            if !plain(&current, true)? {
                if !create {
                    return Ok(None);
                }
                if let Err(e) = fs::create_dir(&current)
                    && e.kind() != std::io::ErrorKind::AlreadyExists
                {
                    return Err(forbidden());
                }
            }
            pins.push(pin(&current)?);
        }
        Err(forbidden())
    }

    pub fn read(&self, path: &str) -> Result<Option<Vec<u8>>> {
        let Some((file, _pins)) = self.parent(path, false)? else {
            return Ok(None);
        };
        read_file(&file)
    }
}

pub(super) fn normal(part: &str) -> Result<()> {
    let mut parsed = Path::new(part).components();
    let stem = part
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end()
        .to_ascii_uppercase();
    if !matches!(parsed.next(), Some(Component::Normal(_)))
        || parsed.next().is_some()
        || part.ends_with([' ', '.'])
        || part.contains(['/', '\\', ':', '*', '?', '"', '<', '>', '|'])
        || part.chars().any(char::is_control)
        || matches!(
            stem.as_str(),
            "CON" | "PRN" | "NUL" | "AUX" | "CONIN$" | "CONOUT$"
        )
        || (stem.starts_with("COM") || stem.starts_with("LPT")) && stem.chars().count() == 4
    {
        return Err(forbidden());
    }
    Ok(())
}

fn allowed(meta: &fs::Metadata, dir: bool) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if meta.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    !meta.is_symlink() && if dir { meta.is_dir() } else { meta.is_file() }
}

fn plain(path: &Path, directory: bool) -> Result<bool> {
    match fs::symlink_metadata(path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Ok(meta) if allowed(&meta, directory) => Ok(true),
        _ => Err(forbidden()),
    }
}

fn pin(path: &Path) -> Result<File> {
    if !plain(path, true)? {
        return Err(forbidden());
    }
    let mut open = OpenOptions::new();
    open.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        const OPEN_REPARSE_POINT: u32 = 0x00200000;
        const BACKUP_SEMANTICS: u32 = 0x02000000;
        const TRAVERSE_ATTRIBUTES: u32 = 0x20 | 0x80;
        // Deny deletion or renaming of every parent. Replacing a child uses
        // FILE_ADD_FILE on the parent, which requires write sharing on Windows.
        open.access_mode(TRAVERSE_ATTRIBUTES)
            .share_mode(3)
            .custom_flags(OPEN_REPARSE_POINT | BACKUP_SEMANTICS);
    }
    let file = open.open(path).map_err(|_| forbidden())?;
    if !allowed(&file.metadata().map_err(|_| forbidden())?, true) {
        return Err(forbidden());
    }
    Ok(file)
}

fn read_file(path: &Path) -> Result<Option<Vec<u8>>> {
    if !plain(path, false)? {
        return Ok(None);
    }
    let mut open = OpenOptions::new();
    open.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        open.share_mode(1).custom_flags(0x00200000);
    }
    let file = open.open(path).map_err(|_| forbidden())?;
    let meta = file.metadata().map_err(|_| forbidden())?;
    if !allowed(&meta, false) {
        return Err(forbidden());
    }
    #[cfg(windows)]
    if winapi_util::file::information(&file)
        .map_err(|_| forbidden())?
        .number_of_links()
        != 1
    {
        return Err(forbidden());
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        let observed = fs::symlink_metadata(path).map_err(|_| forbidden())?;
        if meta.nlink() != 1
            || observed.dev() != meta.dev()
            || observed.ino() != meta.ino()
            || path.canonicalize().map_err(|_| forbidden())? != path
        {
            return Err(forbidden());
        }
    }
    if meta.len() > LIMIT as u64 {
        return Err(too_large());
    }
    let mut bytes = Vec::with_capacity(meta.len() as usize);
    file.take(LIMIT as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| forbidden())?;
    if bytes.len() > LIMIT {
        return Err(too_large());
    }
    Ok(Some(bytes))
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Change {
    pub scope: Scope,
    pub path: String,
    pub before: Option<String>,
    pub after: Option<String>,
}

impl Change {
    pub fn from_bytes(
        scope: Scope,
        path: String,
        before: Option<Vec<u8>>,
        after: Option<Vec<u8>>,
    ) -> Result<Self> {
        fn text(value: Vec<u8>) -> Result<String> {
            if value.len() > LIMIT {
                return Err(too_large());
            }
            String::from_utf8(value).map_err(|_| forbidden())
        }
        Ok(Self {
            scope,
            path,
            before: before.map(text).transpose()?,
            after: after.map(text).transpose()?,
        })
    }

    pub fn matches(&self, after: bool) -> Result<bool> {
        let expected = if after { &self.after } else { &self.before };
        Ok(self.scope.read(&self.path)?.as_deref() == expected.as_deref().map(str::as_bytes))
    }

    pub fn apply(&self, forward: bool) -> Result<()> {
        let (base, target) = if forward {
            (&self.before, &self.after)
        } else {
            (&self.after, &self.before)
        };
        let Some((path, _pins)) = self.scope.parent(&self.path, target.is_some())? else {
            return if target.is_none() {
                Ok(())
            } else {
                Err(forbidden())
            };
        };
        let observed = read_file(&path)?;
        if observed.as_deref() == target.as_deref().map(str::as_bytes) {
            return Ok(());
        }
        if observed.as_deref() != base.as_deref().map(str::as_bytes) {
            return Err(conflict());
        }
        let parent = path.parent().ok_or_else(forbidden)?;
        if let Some(text) = target {
            if text.len() > LIMIT {
                return Err(too_large());
            }
            let mut tmp = tempfile::Builder::new()
                .prefix(".zeek-write-")
                .tempfile_in(parent)
                .map_err(|_| forbidden())?;
            tmp.write_all(text.as_bytes()).map_err(|_| forbidden())?;
            if observed.is_some() {
                let perms = fs::symlink_metadata(&path)
                    .map_err(|_| forbidden())?
                    .permissions();
                if perms.readonly() {
                    return Err(forbidden());
                }
                tmp.as_file()
                    .set_permissions(perms)
                    .map_err(|_| forbidden())?;
            }
            tmp.as_file().sync_all().map_err(|_| forbidden())?;
            if read_file(&path)? != observed {
                return Err(conflict());
            }
            if observed.is_some() {
                tmp.persist(&path)
            } else {
                tmp.persist_noclobber(&path)
            }
            .map_err(|_| conflict())?;
        } else {
            if read_file(&path)? != observed {
                return Err(conflict());
            }
            fs::remove_file(&path).map_err(|_| conflict())?;
        }
        #[cfg(unix)]
        File::open(parent)
            .and_then(|f| f.sync_all())
            .map_err(|_| Error::unavailable())?;
        if read_file(&path)?.as_deref() != target.as_deref().map(str::as_bytes) {
            return Err(conflict());
        }
        Ok(())
    }
}
