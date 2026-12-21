//! Bounded capture only. No archive entry is ever interpreted as a host path
//! until its complete portable name and all of its ancestors have been checked.
use super::*;
use std::{
    fs,
    io::{Cursor, Read, Write},
    time::Instant,
};
use unicode_casefold::UnicodeCaseFold;
use unicode_normalization::UnicodeNormalization;
use zip::{ZipArchive, ZipWriter, write::SimpleFileOptions};

#[derive(Clone, serde::Serialize, serde::Deserialize)]
pub(super) struct Limits {
    pub max_files: usize,
    pub max_file_bytes: u64,
    pub max_package_bytes: u64,
    pub max_archive_bytes: u64,
    pub source_timeout_seconds: u64,
    pub install_timeout_seconds: u64,
    pub plan_ttl_seconds: u64,
}

impl Limits {
    pub fn get(db: &Connection) -> Result<Self> {
        let raw = crate::settings::read(db)?;
        let limits: Self = serde_json::from_value(raw["installations"].clone())?;
        if limits.max_files == 0
            || limits.max_file_bytes == 0
            || limits.max_package_bytes == 0
            || limits.max_archive_bytes == 0
            || limits.source_timeout_seconds == 0
            || limits.install_timeout_seconds == 0
            || limits.plan_ttl_seconds == 0
        {
            return Err(conflict());
        }
        Ok(limits)
    }
    pub fn restrict(&mut self, live: &Self) {
        self.max_files = self.max_files.min(live.max_files);
        self.max_file_bytes = self.max_file_bytes.min(live.max_file_bytes);
        self.max_package_bytes = self.max_package_bytes.min(live.max_package_bytes);
        self.max_archive_bytes = self.max_archive_bytes.min(live.max_archive_bytes);
        self.install_timeout_seconds = self
            .install_timeout_seconds
            .min(live.install_timeout_seconds);
        self.source_timeout_seconds = self.source_timeout_seconds.min(live.source_timeout_seconds);
    }
    fn deadline(&self) -> Result<Instant> {
        Instant::now()
            .checked_add(std::time::Duration::from_secs(self.source_timeout_seconds))
            .ok_or_else(too_large)
    }
}

pub(super) fn normal(path: &str) -> Result<()> {
    if path.len() > 4096 || path.split('/').count() > 32 {
        return Err(too_large());
    }
    for part in path.split('/') {
        if part.eq_ignore_ascii_case(".git")
            || part.is_empty()
            || part == "."
            || part == ".."
            || part.len() > 255
        {
            return Err(bad());
        }
        files::normal(part).map_err(|_| bad())?;
    }
    Ok(())
}

fn bad() -> Error {
    invalid("The package contains invalid, duplicate or unsupported files.")
}

#[derive(Default)]
pub(super) struct Archive {
    pub files: BTreeMap<String, Vec<u8>>,
    pub executable: BTreeSet<String>,
    names: BTreeMap<String, (String, bool)>,
    size: u64,
}

fn read(mut reader: impl Read, limit: u64) -> Result<Vec<u8>> {
    let mut output = Vec::new();
    reader
        .by_ref()
        .take(limit.saturating_add(1))
        .read_to_end(&mut output)
        .map_err(|_| bad())?;
    if output.len() as u64 > limit {
        return Err(too_large());
    }
    Ok(output)
}

fn source(path: &Path) -> Result<Scope> {
    if !path.is_absolute()
        || path
            .components()
            .any(|p| matches!(p, std::path::Component::ParentDir))
    {
        return Err(bad());
    }
    let mut scope = Scope {
        id: None,
        root: path.to_path_buf(),
        identity: Value::Null,
        location_epoch: 0,
    };
    scope.pin_identity()?;
    Ok(scope)
}

impl Archive {
    fn check_name(&mut self, path: &str, directory: bool) -> Result<()> {
        normal(path)?;
        let mut prefix = String::new();
        for part in path.split('/') {
            if !prefix.is_empty() {
                prefix.push('/')
            }
            prefix.push_str(part);
            let folder = prefix.len() < path.len() || directory;
            let key = prefix.nfc().case_fold().collect::<String>();
            if let Some((prior, was_folder)) = self.names.get(&key) {
                if *prior != prefix || !*was_folder || !folder {
                    return Err(bad());
                }
            } else {
                self.names.insert(key, (prefix.clone(), folder));
            }
        }
        Ok(())
    }
    fn add(&mut self, name: &str, data: Vec<u8>, executable: bool, limits: &Limits) -> Result<()> {
        self.check_name(name, false)?;
        self.size = self
            .size
            .checked_add(data.len() as u64)
            .ok_or_else(too_large)?;
        if data.len() as u64 > limits.max_file_bytes
            || self.size > limits.max_package_bytes
            || self.files.len() >= limits.max_files
        {
            return Err(too_large());
        }
        self.files.insert(name.into(), data);
        if executable {
            self.executable.insert(name.into());
        }
        Ok(())
    }
    pub fn local(path: &Path, limits: &Limits) -> Result<Self> {
        let parent = path.parent().ok_or_else(bad)?;
        let root = source(parent)?;
        let name = path.file_name().and_then(|x| x.to_str()).ok_or_else(bad)?;
        normal(name)?;
        if root.directory(name)? {
            return Self::capture(path, limits, false);
        }
        let _held = root.pin_root()?;
        let file = files::open_regular(path)?.ok_or_else(Error::missing)?;
        if name == "SKILL.md" {
            let mut result = Self::default();
            result.add(name, read(file, limits.max_file_bytes)?, false, limits)?;
            Ok(result)
        } else {
            Self::decode(&read(file, limits.max_archive_bytes)?, limits)
        }
    }
    pub fn capture(path: &Path, limits: &Limits, installed: bool) -> Result<Self> {
        let root = source(path)?;
        let until = limits.deadline()?;
        let mut bag = Self::default();
        let mut pending = vec![String::new()];
        let mut count = 0usize;
        while let Some(folder) = pending.pop() {
            let marker = if folder.is_empty() {
                ".index".to_owned()
            } else {
                format!("{folder}/.index")
            };
            let (target, _pins) = root.parent(&marker, false)?.ok_or_else(conflict)?;
            let here = target.parent().ok_or_else(conflict)?;
            let before = fs::metadata(here)
                .and_then(|m| m.modified())
                .map_err(|_| forbidden())?;
            for entry in fs::read_dir(here).map_err(|_| forbidden())? {
                count += 1;
                if count > limits.max_files.saturating_mul(2) || Instant::now() > until {
                    return Err(too_large());
                }
                let entry = entry.map_err(|_| forbidden())?;
                let part = entry.file_name().into_string().map_err(|_| bad())?;
                if part == ".git" && !installed {
                    continue;
                }
                let relative = if folder.is_empty() {
                    part
                } else {
                    format!("{folder}/{part}")
                };
                normal(&relative)?;
                if root.directory(&relative)? {
                    bag.check_name(&relative, true)?;
                    pending.push(relative);
                } else {
                    let file = files::open_regular(&entry.path())?.ok_or_else(conflict)?;
                    let meta = file.metadata().map_err(|_| forbidden())?;
                    if meta.len() > limits.max_file_bytes {
                        return Err(too_large());
                    }
                    #[cfg(unix)]
                    let exec = {
                        use std::os::unix::fs::MetadataExt;
                        meta.mode() & 0o111 != 0
                    };
                    #[cfg(not(unix))]
                    let exec = false;
                    let data = read(file, limits.max_file_bytes)?;
                    if data.len() as u64 != meta.len() {
                        return Err(conflict());
                    }
                    bag.add(&relative, data, exec, limits)?;
                }
            }
            if before
                != fs::metadata(here)
                    .and_then(|m| m.modified())
                    .map_err(|_| forbidden())?
            {
                return Err(conflict());
            }
        }
        Ok(bag)
    }
    pub fn decode(raw: &[u8], limits: &Limits) -> Result<Self> {
        if raw.len() as u64 > limits.max_archive_bytes {
            return Err(too_large());
        }
        let mut zip = ZipArchive::new(Cursor::new(raw)).map_err(|_| bad())?;
        if zip.len() > limits.max_files.saturating_mul(2) {
            return Err(too_large());
        }
        let mut out = Self::default();
        let deadline = limits.deadline()?;
        for index in 0..zip.len() {
            if Instant::now() > deadline {
                return Err(too_large());
            }
            let entry = zip.by_index(index).map_err(|_| bad())?;
            let mode = entry.unix_mode().unwrap_or_default();
            let name = entry.name().to_owned();
            if name.as_bytes() != entry.name_raw()
                || entry.encrypted()
                || !matches!(mode & 0o170000, 0 | 0o100000 | 0o040000)
            {
                return Err(bad());
            }
            if let Some(folder) = name.strip_suffix('/') {
                if entry.size() != 0 || mode & 0o170000 == 0o100000 {
                    return Err(bad());
                }
                out.check_name(folder, true)?;
            } else {
                if entry.is_dir() || mode & 0o170000 == 0o040000 {
                    return Err(bad());
                }
                let length = entry.size();
                if length > limits.max_file_bytes
                    || out.size.saturating_add(length) > limits.max_package_bytes
                {
                    return Err(too_large());
                }
                let data = read(entry, length)?;
                if data.len() as u64 != length {
                    return Err(bad());
                }
                out.add(&name, data, mode & 0o111 != 0, limits)?;
            }
        }
        Ok(out)
    }
    pub fn unwrap_directory(&mut self, kind: &str) -> Result<()> {
        if self.files.is_empty() {
            return Err(bad());
        }
        if (kind == "skill" && self.files.contains_key("SKILL.md"))
            || (kind == "plugin"
                && (self.files.contains_key("plugin.yaml")
                    || self.files.contains_key("plugin.json")))
        {
            return Ok(());
        }
        let prefix = self
            .files
            .keys()
            .next()
            .and_then(|v| v.split_once('/'))
            .ok_or_else(bad)?
            .0
            .to_owned()
            + "/";
        if !self.files.keys().all(|s| s.starts_with(&prefix)) {
            return Err(bad());
        }
        self.files = std::mem::take(&mut self.files)
            .into_iter()
            .map(|(name, bytes)| (name[prefix.len()..].to_string(), bytes))
            .collect();
        self.executable = std::mem::take(&mut self.executable)
            .into_iter()
            .map(|s| s[prefix.len()..].into())
            .collect();
        Ok(())
    }
    pub fn encode(&self, limits: &Limits) -> Result<Vec<u8>> {
        let mut raw = Cursor::new(Vec::new());
        let mut out = ZipWriter::new(&mut raw);
        let mut size = 0u64;
        for (name, bytes) in &self.files {
            size = size.checked_add(bytes.len() as u64).ok_or_else(too_large)?;
            if bytes.len() as u64 > limits.max_file_bytes || size > limits.max_package_bytes {
                return Err(too_large());
            }
            let mode = if self.executable.contains(name) {
                0o755
            } else {
                0o644
            };
            let options = SimpleFileOptions::default()
                .compression_method(zip::CompressionMethod::Deflated)
                .last_modified_time(zip::DateTime::default())
                .unix_permissions(mode);
            out.start_file(name, options).map_err(|_| bad())?;
            out.write_all(bytes).map_err(|_| bad())?;
        }
        out.finish().map_err(|_| bad())?;
        if raw.get_ref().len() as u64 > limits.max_archive_bytes {
            return Err(too_large());
        }
        Ok(raw.into_inner())
    }
    pub fn digest(&self) -> Result<String> {
        let mut tree = json!({});
        for (path, data) in &self.files {
            tree[path] = json!({"digest":files::hash(Some(data)),"executable":self.executable.contains(path)});
        }
        digest(&tree)
    }
}
