//! Opening a package requires the independently conveyed manifest digest.
//! Only allowlisted profile-relative files can be materialized. The original
//! data directory and the workspace roots are never opened for writing.
use std::{
    collections::BTreeMap,
    fs::{self, File},
    io::{Read, Write},
    path::{Component, Path, PathBuf},
};

use rusqlite::{Connection, params};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::{file_digest, hash, invalid, parse, regular};
use crate::{Error, Result, profile::plain};

#[derive(Deserialize, Serialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub(super) struct Object {
    pub size: u64,
    pub sha256: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Inventory {
    pub counts: BTreeMap<String, u64>,
    pub sha256: String,
    pub identities: Vec<Value>,
    pub retired_event_keys: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Manifest {
    format: String,
    pub source_revision: String,
    pub source_sha256: String,
    maintenance: Vec<String>,
    target_revision: String,
    framework: Value,
    pub graph: Value,
    pub graph_storage: Option<zeekagent_history::blocks::Layout>,
    pub entities: Inventory,
    pub files: BTreeMap<String, Object>,
}

fn hexadecimal(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
}

fn component(value: &str) -> bool {
    let stem = value
        .split('.')
        .next()
        .unwrap_or("")
        .trim_end()
        .to_ascii_lowercase();
    !value.is_empty()
        && !value.ends_with([' ', '.'])
        && !value.chars().any(char::is_control)
        && !value.contains([':', '/', '\\'])
        && !matches!(
            stem.as_str(),
            "con" | "prn" | "aux" | "nul" | "conin$" | "conout$"
        )
        && !(stem.len() == 4
            && (stem.starts_with("com") || stem.starts_with("lpt"))
            && stem.as_bytes()[3].is_ascii_digit())
}

pub(super) fn local_name(path: &Path) -> Result<()> {
    if !path.is_absolute()
        || path.parent().is_none()
        || path.components().any(|part| match part {
            Component::Normal(name) => name.to_str().is_none_or(|n| !component(n)),
            Component::CurDir | Component::ParentDir => true,
            _ => false,
        })
    {
        return Err(invalid());
    }
    #[cfg(windows)]
    {
        use std::path::Prefix;
        if !matches!(path.components().next(), Some(Component::Prefix(prefix))
            if matches!(prefix.kind(),Prefix::Disk(_)|Prefix::VerbatimDisk(_)))
        {
            return Err(invalid());
        }
    }
    Ok(())
}

pub(super) fn location(path: &Path, allow_new: bool) -> Result<PathBuf> {
    local_name(path)?;
    for parent in path.ancestors() {
        if !plain(parent, true)? && !(allow_new && parent == path) {
            return Err(invalid());
        }
    }
    let parent = path
        .parent()
        .ok_or_else(invalid)?
        .canonicalize()
        .map_err(|_| invalid())?;
    let full = parent.join(path.file_name().ok_or_else(invalid)?);
    if path.exists() && path.canonicalize().map_err(|_| invalid())? != full {
        return Err(invalid());
    }
    Ok(full)
}

pub(super) fn check_file(name: &str, object: &Object) -> Result<()> {
    if !hexadecimal(&object.sha256) || !name.split('/').all(component) {
        return Err(invalid());
    }
    if let Some(blob) = name.strip_prefix("blobs/") {
        if blob != object.sha256 {
            return Err(invalid());
        }
    } else if object.size > 64 * 1024 * 1024
        || !matches!(
            name,
            "config.yaml" | "mcp.json" | "AGENTS.md" | "home/.agents/AGENTS.md"
        ) && ![
            "agents/",
            "skills/",
            "mcp/",
            "commands/",
            "home/.agents/skills/",
            "workflows/",
            "plugins/",
        ]
        .iter()
        .any(|p| name.starts_with(p))
    {
        return Err(invalid());
    }
    Ok(())
}

impl Manifest {
    pub(super) fn validate(&self) -> Result<()> {
        let revision = self
            .source_revision
            .strip_prefix("current-")
            .and_then(|v| v.parse::<u32>().ok())
            .filter(|v| (10..=26).contains(v))
            .ok_or_else(invalid)?;
        let expected: &[&str] = match revision {
            10 => &["compact"],
            26 => &[],
            _ => &["backup", "upgrade"],
        };
        match (self.format.as_str(), &self.graph_storage) {
            ("zeekagent.profile-transfer.v1", None) => (),
            ("zeekagent.profile-transfer.v2", Some(layout)) => {
                layout.validate().map_err(|_| invalid())?
            }
            _ => return Err(invalid()),
        }
        if !self
            .entities
            .counts
            .keys()
            .map(String::as_str)
            .eq(super::tables::REQUIRED.iter().copied())
            || self.target_revision != "current-26"
            || self.source_revision != format!("current-{revision}")
            || self.maintenance != expected
            || !hexadecimal(&self.source_sha256)
            || !hexadecimal(&self.entities.sha256)
            || self.graph["framework"] != self.framework
            || self.graph["revision"] != self.target_revision
            || self.graph["format"] != "zeek-checkpoint-transfer/1"
            || revision == 26 && self.graph["source_sha256"] != self.source_sha256
            || !self.graph["archive_sha256"]
                .as_str()
                .is_some_and(hexadecimal)
            || self.entities.retired_event_keys > 1
        {
            return Err(invalid());
        }
        let mut names = std::collections::BTreeSet::new();
        for (name, file) in &self.files {
            check_file(name, file)?;
            if !names.insert(name.to_lowercase()) {
                return Err(invalid());
            }
        }
        Ok(())
    }
}

pub(super) struct Package {
    pub directory: PathBuf,
    pub manifest: Manifest,
    pub original: String,
    pub digest: String,
}

impl Package {
    pub fn open(directory: &Path, expected: &str) -> Result<Self> {
        let root = location(directory, false)?;
        if !plain(&root.join("objects"), true)? || !hexadecimal(expected) {
            return Err(invalid());
        }
        let mut original = String::new();
        regular(&root.join("manifest.json"))?
            .take(64 * 1024 * 1024 + 1)
            .read_to_string(&mut original)
            .map_err(|_| invalid())?;
        if original.len() > 64 * 1024 * 1024 || hash(original.as_bytes()) != expected {
            return Err(invalid());
        }
        let manifest: Manifest = serde_json::from_value(parse(&original)?)?;
        manifest.validate()?;
        Ok(Self {
            directory: root,
            manifest,
            original,
            digest: expected.into(),
        })
    }

    pub fn stream(&self, file: &str) -> Result<File> {
        if !matches!(
            file,
            "entities.ndjson" | "checkpoints.ndjson" | "checkpoints.blocks"
        ) {
            return Err(invalid());
        }
        regular(&self.directory.join(file))
    }

    /// A retry may reuse the completed projection, but must still prove
    /// that the sealed streams and all original object bytes are intact.
    pub fn confirm_sources(&self) -> Result<()> {
        super::graph::confirm_files(self)?;
        if file_digest(self.stream("entities.ndjson")?)?.1 != self.manifest.entities.sha256 {
            return Err(invalid());
        }
        let source = self.directory.join("objects");
        let mut seen = std::collections::BTreeSet::new();
        for item in self.manifest.files.values() {
            if seen.insert(&item.sha256) {
                let (size, sum) = file_digest(regular(&source.join(&item.sha256))?)?;
                if size != item.size || sum != item.sha256 {
                    return Err(invalid());
                }
            }
        }
        Ok(())
    }

    pub fn copy_objects(&self, db: &Connection, target: &Path) -> Result<()> {
        let source = self.directory.join("objects");
        let mut add=db.prepare_cached(
            "INSERT INTO zeek_history_objects(path,size,sha256) VALUES(?,?,?) ON CONFLICT(path) DO NOTHING"
        )?;
        for (name, item) in &self.manifest.files {
            let mut file = regular(&source.join(&item.sha256))?;
            if file.metadata().map_err(|_| invalid())?.len() != item.size {
                return Err(invalid());
            }
            let destination = target.join(name);
            let parent = destination.parent().ok_or_else(invalid)?;
            for part in parent
                .strip_prefix(target)
                .map_err(|_| invalid())?
                .ancestors()
                .collect::<Vec<_>>()
                .into_iter()
                .rev()
            {
                let path = target.join(part);
                if !plain(&path, true)? {
                    fs::create_dir(&path).map_err(|_| Error::unavailable())?;
                }
            }
            if !plain(&destination, false)? {
                let mut temp =
                    tempfile::NamedTempFile::new_in(target.parent().ok_or_else(invalid)?)
                        .map_err(|_| Error::unavailable())?;
                let mut block = [0u8; 65536];
                let mut remaining = item.size;
                while remaining > 0 {
                    let size = block.len().min(remaining as usize);
                    file.read_exact(&mut block[..size]).map_err(|_| invalid())?;
                    temp.write_all(&block[..size])
                        .map_err(|_| Error::unavailable())?;
                    remaining -= size as u64;
                }
                temp.as_file()
                    .sync_all()
                    .map_err(|_| Error::unavailable())?;
                if file.read(&mut block[..1]).map_err(|_| invalid())? != 0
                    || file_digest(temp.reopen().map_err(|_| invalid())?)?.1 != item.sha256
                {
                    return Err(invalid());
                }
                temp.persist_noclobber(&destination)
                    .map_err(|_| invalid())?;
            } else if file_digest(file)?.1 != item.sha256 {
                return Err(invalid());
            }
            verify_object(target, name, item)?;
            add.execute(params![name, item.size, item.sha256])?;
        }
        Ok(())
    }
}

pub(super) fn verify_object(target: &Path, name: &str, item: &Object) -> Result<()> {
    check_file(name, item)?;
    let path = target.join(name);
    location(path.parent().ok_or_else(invalid)?, false)?;
    let (size, digest) = file_digest(regular(&path)?)?;
    if item.size != size || item.sha256 != digest {
        return Err(invalid());
    }
    Ok(())
}

pub(super) fn verify_files(db: &Connection, target: &Path, manifest: &Manifest) -> Result<()> {
    let mut pending = vec![target.to_path_buf()];
    let folders = manifest
        .files
        .keys()
        .flat_map(|name| name.match_indices('/').map(|(i, _)| &name[..i]))
        .collect::<std::collections::BTreeSet<_>>();
    while let Some(dir) = pending.pop() {
        for entry in fs::read_dir(&dir).map_err(|_| invalid())? {
            let path = entry.map_err(|_| invalid())?.path();
            let name = path
                .strip_prefix(target)
                .map_err(|_| invalid())?
                .to_str()
                .ok_or_else(invalid)?
                .replace('\\', "/");
            if matches!(
                name.as_str(),
                "native.sqlite3"
                    | "native.sqlite3-journal"
                    | "native.sqlite3-wal"
                    | "native.sqlite3-shm"
                    | "service.lock"
            ) {
                continue;
            }
            if folders.contains(name.as_str()) && plain(&path, true)? {
                pending.push(path);
            } else if !manifest.files.contains_key(&name) {
                return Err(invalid());
            }
        }
    }
    let mut q =
        db.prepare_cached("SELECT path,size,sha256 FROM zeek_history_objects ORDER BY path")?;
    let mut rows = q.query([])?;
    let mut count = 0;
    while let Some(row) = rows.next()? {
        let name: String = row.get(0)?;
        let object = manifest.files.get(&name).ok_or_else(invalid)?;
        if row.get::<_, u64>(1)? != object.size || row.get::<_, String>(2)? != object.sha256 {
            return Err(invalid());
        }
        verify_object(target, &name, object)?;
        count += 1;
    }
    if count != manifest.files.len() {
        return Err(invalid());
    }
    Ok(())
}
