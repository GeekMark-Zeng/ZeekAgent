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

    pub(crate) fn load(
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
            crate::history::cutover::check_registered_root(db, Path::new(&root))?;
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

    pub(super) fn pin_root(&self) -> Result<Vec<File>> {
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
        if self.id.is_some()
            && !path.starts_with(".zeek/")
            && (create || !path.starts_with(".agents/skills/"))
        {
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

    pub fn list(&self, path: &str) -> Result<Vec<String>> {
        let sentinel = format!("{path}/.index");
        let Some((file, _pins)) = self.parent(&sentinel, false)? else {
            return Ok(vec![]);
        };
        let mut entries = Vec::new();
        for entry in fs::read_dir(file.parent().ok_or_else(forbidden)?).map_err(|_| forbidden())? {
            if entries.len() >= 10000 {
                return Err(too_large());
            }
            let name = entry
                .map_err(|_| forbidden())?
                .file_name()
                .into_string()
                .map_err(|_| forbidden())?;
            normal(&name)?;
            entries.push(name);
        }
        entries.sort();
        Ok(entries)
    }

    pub fn directory(&self, path: &str) -> Result<bool> {
        let Some((file, _pins)) = self.parent(path, false)? else {
            return Ok(false);
        };
        let meta = match fs::symlink_metadata(file) {
            Ok(meta) => meta,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(false),
            _ => return Err(forbidden()),
        };
        if allowed(&meta, true) {
            return Ok(true);
        }
        if allowed(&meta, false) {
            return Ok(false);
        }
        Err(forbidden())
    }

    pub fn assets(&self, dir: &str, remaining: &mut usize) -> Result<Vec<String>> {
        let mut pending = vec![(String::new(), 0usize)];
        let mut names = Vec::new();
        while let Some((relative, depth)) = pending.pop() {
            let folder = if relative.is_empty() {
                dir.to_owned()
            } else {
                format!("{dir}/{relative}")
            };
            for name in self.list(&folder)? {
                if name == ".git" {
                    continue;
                }
                *remaining = remaining.checked_sub(1).ok_or_else(too_large)?;
                let entry = if relative.is_empty() {
                    name
                } else {
                    format!("{relative}/{name}")
                };
                let target = format!("{dir}/{entry}");
                if self.directory(&target)? {
                    if depth >= 16 {
                        return Err(too_large());
                    }
                    pending.push((entry, depth + 1));
                } else {
                    let (path, _pins) = self.parent(&target, false)?.ok_or_else(conflict)?;
                    open_regular(&path)?.ok_or_else(conflict)?;
                    if entry != "SKILL.md" {
                        names.push(entry);
                    }
                }
            }
        }
        names.sort();
        Ok(names)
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

pub(super) fn open_regular(path: &Path) -> Result<Option<File>> {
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
    Ok(Some(file))
}

fn read_file(path: &Path) -> Result<Option<Vec<u8>>> {
    read_limited(path, LIMIT)
}

pub(super) fn read_limited(path: &Path, limit: usize) -> Result<Option<Vec<u8>>> {
    let Some(file) = open_regular(path)? else {
        return Ok(None);
    };
    let meta = file.metadata().map_err(|_| forbidden())?;
    if meta.len() > limit as u64 {
        return Err(too_large());
    }
    let mut bytes = Vec::with_capacity(meta.len() as usize);
    file.take((limit as u64).saturating_add(1))
        .read_to_end(&mut bytes)
        .map_err(|_| forbidden())?;
    if bytes.len() > limit {
        return Err(too_large());
    }
    Ok(Some(bytes))
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Change {
    pub scope: Scope,
    pub path: String,
    pub before: Option<String>,
    pub after: Option<String>,
    #[serde(default)]
    archive: Option<Archive>,
    #[serde(default)]
    asset: Option<String>,
    #[serde(default)]
    executable: bool,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Archive {
    destination: String,
    identity: Value,
    assets: Vec<String>,
}

impl Change {
    /// Only a newly imported skill may introduce an arbitrary binary asset.
    /// The authenticated journal carries the exact addition, never a caller-
    /// supplied source path that could be replaced before crash recovery.
    pub(super) fn asset(scope: Scope, path: String, data: &[u8], executable: bool) -> Result<Self> {
        use base64::Engine;
        let mut value = Self::from_bytes(scope, path, None, None)?;
        value.asset = Some(base64::engine::general_purpose::STANDARD.encode(data));
        value.executable = executable;
        value.verify_asset()?;
        Ok(value)
    }

    fn verify_asset(&self) -> Result<()> {
        if self.scope.id.is_none()
            || self.before.is_some()
            || self.after.is_some()
            || self.archive.is_some()
            || self.asset.is_none()
        {
            return Err(forbidden());
        }
        let (name, relative) = self
            .path
            .strip_prefix(".zeek/skills/")
            .and_then(|v| v.split_once('/'))
            .ok_or_else(forbidden)?;
        normal(name)?;
        if relative.eq_ignore_ascii_case("SKILL.md") {
            return Err(forbidden());
        }
        for part in relative.split('/') {
            normal(part)?;
        }
        Ok(())
    }

    fn asset_bytes(&self) -> Result<Vec<u8>> {
        use base64::Engine;
        self.verify_asset()?;
        base64::engine::general_purpose::STANDARD
            .decode(self.asset.as_ref().ok_or_else(conflict)?)
            .map_err(|_| conflict())
    }

    fn asset_matches(&self, after: bool) -> Result<bool> {
        let bytes = self.asset_bytes()?;
        let Some((path, _pins)) = self.scope.parent(&self.path, false)? else {
            return Ok(!after);
        };
        let actual = read_limited(&path, bytes.len())?;
        Ok(actual.as_deref() == after.then_some(bytes.as_slice()))
    }

    fn apply_asset(&self, forward: bool) -> Result<()> {
        if self.asset_matches(forward)? {
            return Ok(());
        }
        if !self.asset_matches(!forward)? {
            return Err(conflict());
        }
        let (path, _pins) = self
            .scope
            .parent(&self.path, forward)?
            .ok_or_else(conflict)?;
        let parent = path.parent().ok_or_else(forbidden)?;
        if forward {
            let mut tmp = tempfile::Builder::new()
                .prefix(".zeek-asset-")
                .tempfile_in(parent)
                .map_err(|_| forbidden())?;
            tmp.write_all(&self.asset_bytes()?)
                .map_err(|_| forbidden())?;
            #[cfg(unix)]
            if self.executable {
                use std::os::unix::fs::PermissionsExt;
                tmp.as_file()
                    .set_permissions(fs::Permissions::from_mode(0o700))
                    .map_err(|_| forbidden())?;
            }
            tmp.as_file().sync_all().map_err(|_| forbidden())?;
            tmp.persist_noclobber(&path).map_err(|_| conflict())?;
        } else {
            if !self.asset_matches(true)? {
                return Err(conflict());
            }
            fs::remove_file(&path).map_err(|_| conflict())?;
        }
        #[cfg(unix)]
        File::open(parent)
            .and_then(|f| f.sync_all())
            .map_err(|_| Error::unavailable())?;
        if !self.asset_matches(forward)? {
            return Err(conflict());
        }
        Ok(())
    }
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
            archive: None,
            asset: None,
            executable: false,
        })
    }

    pub fn archive_skill(mut self, assets: Vec<String>) -> Result<Self> {
        let directory = self.path.strip_suffix("/SKILL.md").ok_or_else(conflict)?;
        if !directory.starts_with(&self.scope.file("skills/"))
            || self.after.is_some()
            || self.before.is_none()
        {
            return Err(conflict());
        }
        let (path, _pins) = self.scope.parent(directory, false)?.ok_or_else(conflict)?;
        let _directory = pin(&path)?;
        if self.scope.assets(directory, &mut 10000)? != assets {
            return Err(conflict());
        }
        let identity = workspaces::identity(&path).map_err(|_| forbidden())?;
        self.archive = Some(Archive {
            destination: self
                .scope
                .file(&format!("skills/.trash/{}", crate::new_id("archive"))),
            identity,
            assets,
        });
        Ok(self)
    }

    fn archived(&self, archive: &Archive, after: bool) -> Result<bool> {
        let directory = self.path.strip_suffix("/SKILL.md").ok_or_else(conflict)?;
        let (present, absent) = if after {
            (archive.destination.as_str(), directory)
        } else {
            (directory, archive.destination.as_str())
        };
        if !self.scope.directory(present)? || self.scope.directory(absent)? {
            return Ok(false);
        }
        let (path, _pins) = self.scope.parent(present, false)?.ok_or_else(conflict)?;
        let _directory = pin(&path)?;
        Ok(
            workspaces::identity(&path).map_err(|_| forbidden())? == archive.identity
                && self.scope.read(&format!("{present}/SKILL.md"))?.as_deref()
                    == self.before.as_deref().map(str::as_bytes)
                && self.scope.assets(present, &mut 10000)? == archive.assets,
        )
    }

    fn move_skill(&self, archive: &Archive, forward: bool) -> Result<()> {
        if self.archived(archive, forward)? {
            return Ok(());
        }
        if !self.archived(archive, !forward)? {
            return Err(conflict());
        }
        let directory = self.path.strip_suffix("/SKILL.md").ok_or_else(conflict)?;
        let (from, to) = if forward {
            (directory, archive.destination.as_str())
        } else {
            (archive.destination.as_str(), directory)
        };
        let (src, _in) = self.scope.parent(from, false)?.ok_or_else(conflict)?;
        let (dst, _out) = self.scope.parent(to, true)?.ok_or_else(conflict)?;
        if dst.try_exists().map_err(|_| forbidden())?
            || !plain(&src, true)?
            || workspaces::identity(&src).map_err(|_| forbidden())? != archive.identity
        {
            return Err(conflict());
        }
        fs::rename(&src, &dst).map_err(|_| conflict())?;
        if !self.archived(archive, forward)? {
            return Err(conflict());
        }
        Ok(())
    }

    pub fn matches(&self, after: bool) -> Result<bool> {
        if self.asset.is_some() {
            return self.asset_matches(after);
        }
        if let Some(archive) = &self.archive {
            return self.archived(archive, after);
        }
        let expected = if after { &self.after } else { &self.before };
        Ok(self.scope.read(&self.path)?.as_deref() == expected.as_deref().map(str::as_bytes))
    }

    pub fn apply(&self, forward: bool) -> Result<()> {
        if self.asset.is_some() {
            return self.apply_asset(forward);
        }
        if self.scope.id.is_some() && !self.path.starts_with(".zeek/") {
            return Err(forbidden());
        }
        if let Some(archive) = &self.archive {
            return self.move_skill(archive, forward);
        }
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
