//! A Studio build includes code loaded after the main executable. A local
//! receipt describes the build but cannot replace a prior approved digest.
use super::{Directory, Resource, changed, files, hash, package, profile, projection, workspaces};
use crate::Result;
use rusqlite::Connection;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet, HashMap},
    ffi::OsString,
    fs::{self, File},
    io::Read,
    path::{Path, PathBuf},
};

const RECEIPT: &str = "studio-runtime.json";
const TARGET: &str = "x86_64-pc-windows-msvc";
const OLD: &[&str] = &[
    "python.exe",
    "studio_core.py",
    "studio_supervisor.py",
    "studio_sdk_rebase.py",
    "studio_monitor.py",
    "studio_provider_runtime.py",
    "studio_browser_worker.py",
    "Lib/site-packages/zeekagent/service/api/app.py",
];
// Matches tooling/packaging/native-runtime.mjs::verifyRuntime.
const NEW: &[&str] = &[
    "zeekagent.exe",
    "zeekagent-server.exe",
    "zeekagent-supervisor.exe",
    "zeekagent-monitor.exe",
    "zeekagent-browser-worker.exe",
    "zeekagent-migrate.exe",
    "wxc-exec.exe",
    "RUST-NOTICES.txt",
    "MXC-LICENSE.md",
    "browser_sdk/node.exe",
    "browser_sdk/NODE-LICENSE.txt",
    "browser_sdk/electron.cjs",
    "browser_sdk/launch.cjs",
    "browser_sdk/schemas.json",
];

#[derive(Clone, Copy, PartialEq, Serialize, Deserialize)]
pub(super) enum Role {
    Legacy,
    Native,
}

#[derive(Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Bundle {
    role: Role,
    root: Value,
    receipt: String,
    inventory: String,
    caches: BTreeSet<String>,
}

impl Bundle {
    pub(super) fn digest(&self) -> Result<String> {
        Ok(hash(serde_json::to_vec(self)?))
    }
}

#[derive(Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Entry {
    bytes: u64,
    sha256: String,
}

fn root_of(program: &Resource, role: Role) -> Result<Option<&Path>> {
    let root = program.path.parent().ok_or_else(changed)?;
    let present = profile::plain(&root.join(RECEIPT), false)?;
    if !present
        && !root
            .file_name()
            .is_some_and(|s| s.eq_ignore_ascii_case("core-runtime"))
        && !(role == Role::Legacy && profile::plain(&root.join("studio_supervisor.py"), false)?)
    {
        // Development binaries can live in ordinary build directories. Do
        // not inspect a Python environment or an unrelated project tree.
        return Ok(None);
    }
    let name = match role {
        Role::Legacy => "python.exe",
        Role::Native => "zeekagent-server.exe",
    };
    if !present || program.path != root.join(name) {
        return Err(changed());
    }
    Ok(Some(root))
}

fn receipt(root: &Path, role: Role, pins: &mut Vec<File>) -> Result<(String, Value)> {
    let mut file = files::pinned(&root.join(RECEIPT))?;
    let mut raw = String::new();
    const LIMIT: u64 = 16 * 1024 * 1024;
    (&mut file)
        .take(LIMIT + 1)
        .read_to_string(&mut raw)
        .map_err(|_| changed())?;
    if raw.len() as u64 > LIMIT {
        return Err(changed());
    }
    let doc = super::super::parse(&raw)?;
    if doc["target"] != TARGET
        || !doc["sourceHash"]
            .as_str()
            .is_some_and(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()))
        || match role {
            Role::Legacy => {
                !doc["python"].as_str().is_some_and(|s| s.starts_with("3."))
                    || !doc["coreWheel"]
                        .as_str()
                        .is_some_and(|s| s.ends_with(".whl"))
                    || doc.get("files").is_some()
            }
            Role::Native => {
                doc["version"] != 1
                    || doc["operations"].as_u64().unwrap_or(0) == 0
                    || !doc["files"].is_object()
            }
        }
    {
        return Err(changed());
    }
    pins.push(file);
    Ok((hash(raw), doc))
}

/// A pinned directory can still receive new children. Compare the exact
/// names and types once after hashing while the directory and file handles
/// are still held. This needs no second reads of any file contents.
struct Listing {
    directory: PathBuf,
    entries: HashMap<OsString, fs::FileType>,
}

impl Listing {
    fn confirm(mut self) -> Result<()> {
        #[cfg(not(windows))]
        package::location(&self.directory, false)?;
        for entry in fs::read_dir(&self.directory).map_err(|_| changed())? {
            let entry = entry.map_err(|_| changed())?;
            let ty = entry.file_type().map_err(|_| changed())?;
            if self.entries.remove(&entry.file_name()) != Some(ty) {
                return Err(changed());
            }
        }
        if !self.entries.is_empty() {
            return Err(changed());
        }
        Ok(())
    }
}

fn paths(
    root: &Path,
    inventory: &mut files::Inventory<'_>,
    listings: &mut Vec<Listing>,
) -> Result<BTreeMap<String, PathBuf>> {
    let mut pending = vec![root.to_owned()];
    let mut names = BTreeSet::new();
    let mut result = BTreeMap::new();
    while let Some(directory) = pending.pop() {
        inventory.directory(&directory)?;
        let mut entries = HashMap::new();
        for entry in fs::read_dir(&directory).map_err(|_| changed())? {
            let entry = entry.map_err(|_| changed())?;
            let path = entry.path();
            package::local_name(&path)?;
            let key = path
                .strip_prefix(root)
                .ok()
                .and_then(Path::to_str)
                .ok_or_else(changed)?
                .replace('\\', "/");
            if !names.insert(key.to_lowercase()) {
                return Err(changed());
            }
            let ty = entry.file_type().map_err(|_| changed())?;
            entries.insert(entry.file_name(), ty);
            if ty.is_dir() {
                pending.push(path);
            } else if ty.is_file() {
                if key != RECEIPT {
                    result.insert(key, path);
                }
            } else {
                return Err(changed());
            }
        }
        listings.push(Listing { directory, entries });
    }
    Ok(result)
}

/// Only a version-tagged cache with its exact sibling source is derived
/// state. The interpreter can load bytecode, so an introduced or changed
/// cache must never be accepted. A cache deleted after review is harmless.
fn cache(name: &str, files: &BTreeMap<String, PathBuf>) -> Option<bool> {
    let (parent, file) = name.rsplit_once('/')?;
    let folder = parent.strip_suffix("__pycache__")?;
    if !folder.is_empty() && !folder.ends_with('/') {
        return None;
    }
    let (cache, temporary) = match file.rsplit_once('.') {
        Some((stem, tail)) if !tail.is_empty() && tail.bytes().all(|b| b.is_ascii_digit()) => {
            (stem, true)
        }
        _ => (file, false),
    };
    let (module, tag) = cache.strip_suffix(".pyc")?.rsplit_once(".cpython-")?;
    let tag = tag
        .strip_suffix(".opt-1")
        .or_else(|| tag.strip_suffix(".opt-2"))
        .unwrap_or(tag);
    if module.is_empty()
        || tag.is_empty()
        || !tag.bytes().all(|b| b.is_ascii_digit())
        || !files.contains_key(&format!("{folder}{module}.py"))
    {
        return None;
    }
    Some(temporary)
}

fn inventory(
    root: &Path,
    role: Role,
    pins: &mut Vec<File>,
) -> Result<(BTreeMap<String, Entry>, BTreeSet<String>)> {
    let mut inventory = files::Inventory::start(root, pins)?;
    let mut listings = Vec::new();
    let files = paths(root, &mut inventory, &mut listings)?;
    let mut content = BTreeMap::new();
    let mut caches = BTreeSet::new();
    for (name, path) in &files {
        let mut file = inventory.file(path)?;
        let derived = (role == Role::Legacy)
            .then(|| cache(name, &files))
            .flatten();
        if derived == Some(true) {
            continue;
        }
        let mut sha = Sha256::new();
        let bytes = std::io::copy(&mut file, &mut sha).map_err(|_| changed())?;
        if file.metadata().map_err(|_| changed())?.len() != bytes {
            return Err(changed());
        }
        let row = Entry {
            bytes,
            sha256: hex::encode(sha.finalize()),
        };
        if derived.is_some() {
            caches.insert(hash(serde_json::to_vec(&(name, row))?));
        } else {
            content.insert(name.clone(), row);
        }
        inventory.retain(file);
    }
    for listing in listings.into_iter().rev() {
        listing.confirm()?;
    }
    let required = if role == Role::Legacy { OLD } else { NEW };
    if required
        .iter()
        .any(|key| content.get(*key).is_none_or(|f| f.bytes == 0))
    {
        return Err(changed());
    }
    Ok((content, caches))
}

fn legacy_code(name: &str) -> bool {
    name.split('/').any(|part| {
        let part = part.to_ascii_lowercase();
        if matches!(part.as_str(), "langgraph" | "langchain" | "site-packages") {
            return true;
        }
        match part.rsplit_once('.') {
            Some((_, "pyd" | "pyc" | "whl" | "py")) => true,
            Some((stem, "dll" | "exe")) => stem.strip_prefix("python").is_some_and(|tail| {
                tail.strip_prefix('w')
                    .unwrap_or(tail)
                    .bytes()
                    .all(|b| b.is_ascii_digit())
            }),
            _ => false,
        }
    })
}

fn inspect(root: &Path, role: Role, pins: &mut Vec<File>) -> Result<Bundle> {
    let directory = Directory::inspect(root)?;
    let (receipt, mut doc) = receipt(root, role, pins)?;
    let (files, caches) = inventory(root, role, pins)?;
    if role == Role::Native {
        let expected: BTreeMap<String, Entry> = serde_json::from_value(doc["files"].take())?;
        if files != expected || files.keys().any(|path| legacy_code(path)) {
            return Err(changed());
        }
    }
    directory.verify()?;
    Ok(Bundle {
        role,
        root: directory.identity,
        receipt,
        inventory: hash(serde_json::to_vec(&files)?),
        caches,
    })
}

pub(super) fn bind(
    db: &Connection,
    program: &mut Resource,
    role: Role,
    private: &[PathBuf],
    pins: &mut Vec<File>,
) -> Result<()> {
    let bundle = root_of(program, role)?;
    workspaces::PrivatePaths::require_program(db, &program.path, bundle, private)?;
    projection::require_disjoint_roots(db, &[bundle.unwrap_or(&program.path)])?;
    if let Some(root) = bundle {
        program.bundle = Some(inspect(root, role, pins)?);
    }
    Ok(())
}

pub(super) fn verify(program: &Resource, role: Role, full: bool) -> Result<Vec<File>> {
    let (mut actual, pin) = Resource::inspect(&program.path)?;
    let mut pins = vec![pin];
    // Existing bindings without an inventory retain their exact executable
    // seal. Only offline preparation may create a bundle binding.
    if let Some(expected) = &program.bundle {
        let root = root_of(program, role)?.ok_or_else(changed)?;
        if expected.role != role {
            return Err(changed());
        }
        if full || role == Role::Native {
            let mut measured = inspect(root, role, &mut pins)?;
            if !measured.caches.is_subset(&expected.caches) {
                return Err(changed());
            }
            measured.caches.clone_from(&expected.caches);
            actual.bundle = Some(measured);
        } else {
            // The legacy executable is fenced. Avoid scanning an entire
            // Python installation on native startup. Recheck it before any
            // offline change of ownership or release of the original guard.
            if Directory::inspect(root)?.identity != expected.root
                || receipt(root, role, &mut pins)?.0 != expected.receipt
            {
                return Err(changed());
            }
            actual.bundle = Some(expected.clone());
        }
    }
    if actual != *program {
        return Err(changed());
    }
    Ok(pins)
}
