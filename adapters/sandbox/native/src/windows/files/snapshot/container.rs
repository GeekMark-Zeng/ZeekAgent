//! Convert a complete, untrusted relative-path stream into exact mutations
//! against the tree captured for a single isolated process.
use super::command::PublishedFile;
use super::*;
use crate::windows::{guard::Binding as FileBinding, paths};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_security::PermissionLevel;

const CAPACITY: u64 = 256 * 1024 * 1024;
const FILE_LIMIT: usize = 64 * 1024 * 1024;

fn fold(path: &str) -> String {
    path.to_uppercase().to_lowercase()
}

fn validate(path: &str) -> Result<()> {
    PathTarget::file(path)?;
    if path.split('/').count() > 64
        || path.encode_utf16().count() > 4096
        || path.split('/').any(|name| {
            let stem = name.split('.').next().unwrap_or("");
            let short = stem
                .rsplit_once('~')
                .is_some_and(|(_, n)| !n.is_empty() && n.bytes().all(|c| c.is_ascii_digit()));
            short || name.encode_utf16().count() > 255 || name.eq_ignore_ascii_case(".codex")
        })
    {
        return Err(Error::FileScope);
    }
    // Pure lexical validation, including alternate streams, reserved devices
    // and components whose Win32 spelling would change during lookup.
    paths::inside(Path::new("C:/"), Path::new(path))?;
    Ok(())
}

fn manifest(files: &[(String, Vec<u8>)], directories: &[String]) -> Result<SnapshotManifest> {
    if files.len().saturating_add(directories.len()) > 100_000 {
        return Err(Error::FileLimit);
    }
    let mut names = BTreeSet::new();
    let mut dirs = BTreeSet::new();
    for folder in directories {
        validate(folder)?;
        if !names.insert(fold(folder)) || !dirs.insert(folder.as_str()) {
            return Err(Error::FileScope);
        }
    }
    let mut entries = Vec::with_capacity(files.len());
    let mut total = 0u64;
    for (path, bytes) in files {
        validate(path)?;
        if !names.insert(fold(path)) {
            return Err(Error::FileScope);
        }
        total = total
            .checked_add(bytes.len() as u64)
            .ok_or(Error::FileLimit)?;
        if bytes.len() > FILE_LIMIT || total > CAPACITY {
            return Err(Error::FileLimit);
        }
        entries.push(ManifestEntry {
            path: path.clone(),
            digest: text::digest(bytes),
            byte_length: bytes.len() as u64,
            executable: super::executable(path),
        });
    }
    for path in directories.iter().chain(files.iter().map(|(name, _)| name)) {
        if let Some((parent, _)) = path.rsplit_once('/')
            && !dirs.contains(parent)
        {
            return Err(Error::FileScope);
        }
    }
    entries.sort_unstable_by(|a, b| a.path.cmp(&b.path));
    Ok(SnapshotManifest {
        schema_version: 1,
        files: entries,
        directories: dirs.into_iter().map(str::to_owned).collect(),
    })
}

fn digest(manifest: &SnapshotManifest) -> Result<String> {
    Ok(text::digest(
        &serde_json::to_vec(manifest).map_err(io::Error::other)?,
    ))
}

fn bounds(manifest: &SnapshotManifest, settings: &CaptureSettings, limit: u64) -> Result<()> {
    if manifest.files.len() > settings.max_files || limit == 0 {
        return Err(Error::FileLimit);
    }
    let mut bytes = 0u64;
    for entry in &manifest.files {
        bytes = bytes
            .checked_add(entry.byte_length)
            .ok_or(Error::FileLimit)?;
        if bytes > limit.min(settings.max_total_bytes).min(CAPACITY)
            || entry.byte_length > settings.max_file_bytes.min(FILE_LIMIT) as u64
        {
            return Err(Error::FileLimit);
        }
    }
    Ok(())
}

fn authorized(owner: &Binding, current: Authority) -> Result<()> {
    if owner != &current.binding
        || current.automatic < PermissionLevel::WorkspaceFull
        || current.expires_at <= std::time::SystemTime::now()
        || current.limits.iter().any(|limit| {
            limit.permission < PermissionLevel::WorkspaceFull
                || limit
                    .allowed_tools
                    .as_ref()
                    .is_some_and(|names| !names.contains("run_shell"))
        })
    {
        return Err(Error::Denied(Denial::Changed));
    }
    Ok(())
}

/// Neither the caller nor a container supplies original file identities.
pub struct ContainerSeal {
    owner: Binding,
    root: Files,
    input: FrozenInputs,
    limit: u64,
    versions: BTreeMap<String, FileBinding>,
}

impl ContainerSeal {
    pub fn digest(files: &[(String, Vec<u8>)], directories: &[String]) -> Result<String> {
        digest(&manifest(files, directories)?)
    }

    pub fn bind(
        files: Files,
        input: FrozenInputs,
        owner: Binding,
        limit: u64,
        mut live: impl FnMut() -> io::Result<Authority>,
    ) -> Result<Self> {
        input.check_owner(&owner, "run_validation")?;
        authorized(&owner, live()?)?;
        if files.identity() != input.workspace_identity()
            || files.id != input.workspace_id()
            || files.external.is_some()
            || files.scope != FileScope::default()
            || input.0.settings.inputs.is_some()
        {
            return Err(Error::FileScope);
        }
        let before = input.manifest();
        bounds(before, &input.0.settings, limit)?;
        let start = Instant::now();
        let mut versions = BTreeMap::new();
        for name in before
            .directories
            .iter()
            .chain(before.files.iter().map(|f| &f.path))
        {
            if start.elapsed() >= input.0.settings.timeout {
                return Err(Error::FileLimit);
            }
            validate(name)?;
            authorized(&owner, live()?)?;
            let file = super::command::entry(before, name);
            let guard = Guard::open(
                &files.root,
                &files.denied,
                name,
                file.is_none(),
                OpenAs::Read,
            )?;
            if let Some(expected) = file
                && text::digest(&guard.bounded_bytes(FILE_LIMIT)?) != expected.digest
            {
                return Err(Error::FileConflict);
            }
            versions.insert(name.clone(), guard.binding);
        }
        Ok(Self {
            owner,
            root: files,
            input,
            limit,
            versions,
        })
    }

    pub fn reconcile(
        self,
        files: Vec<(String, Vec<u8>)>,
        directories: Vec<String>,
        confirmed_digest: &str,
        stop: &StopToken,
        mut live: impl FnMut() -> io::Result<Authority>,
    ) -> Result<ContainerOutput> {
        let start = Instant::now();
        let mut check = || {
            if stop.is_cancelled() {
                return Err(Error::Cancelled);
            }
            if start.elapsed() >= self.input.0.settings.timeout {
                return Err(Error::FileLimit);
            }
            authorized(&self.owner, live()?)
        };
        check()?;
        let after = manifest(&files, &directories)?;
        bounds(&after, &self.input.0.settings, self.limit)?;
        if digest(&after)? != confirmed_digest {
            return Err(Error::FileConflict);
        }
        let before = self.input.manifest();
        let old_dirs = before.directories.iter().collect::<BTreeSet<_>>();
        let new_dirs = after.directories.iter().collect::<BTreeSet<_>>();
        if !old_dirs.is_subset(&new_dirs) {
            return Err(Error::Invalid(
                "A container cannot remove or replace an existing directory.",
            ));
        }
        let mut original_names = BTreeMap::new();
        for (path, binding) in &self.versions {
            let directory = old_dirs.contains(path);
            if original_names
                .insert(fold(path), (path, directory))
                .is_some()
            {
                return Err(Error::FileScope);
            }
            if directory {
                check()?;
                Guard::open(
                    &self.root.root,
                    &self.root.denied,
                    path,
                    true,
                    OpenAs::Metadata,
                )?
                .ensure(binding)?;
            }
        }
        for path in directories
            .iter()
            .chain(after.files.iter().map(|f| &f.path))
        {
            if let Some(expected) = original_names.get(&fold(path))
                && *expected != (path, new_dirs.contains(path))
            {
                return Err(Error::FileScope);
            }
        }
        for name in new_dirs.difference(&old_dirs) {
            check()?;
            let prefix = format!("{name}/");
            let first = after.files.partition_point(|f| f.path < prefix);
            if !after
                .files
                .get(first)
                .is_some_and(|f| f.path.starts_with(&prefix))
            {
                return Err(Error::Invalid("A new directory requires a published file."));
            }
            // A directory omitted from the original capture is not a safe
            // parent even when the requested new leaf is currently absent.
            if Guard::open(
                &self.root.root,
                &self.root.denied,
                name,
                false,
                OpenAs::Metadata,
            )?
            .existing()
            .is_some()
            {
                return Err(Error::FileConflict);
            }
        }
        let names = before
            .files
            .iter()
            .chain(after.files.iter())
            .map(|f| f.path.as_str())
            .collect::<BTreeSet<_>>();
        let mut changes = Vec::new();
        let mut content = files.into_iter().collect::<BTreeMap<_, _>>();
        for path in names {
            check()?;
            let prior = super::command::entry(before, path);
            let next = super::command::entry(&after, path);
            let changed = prior != next;
            if changed
                && (changes.len() >= 256
                    || prior
                        .into_iter()
                        .chain(next)
                        .any(|e| e.byte_length > crate::MAX_FILE_BYTES as u64))
            {
                return Err(Error::FileLimit);
            }
            let mode = match (changed, next) {
                (false, _) => OpenAs::Read,
                (true, None) => OpenAs::Delete,
                (true, Some(_)) => OpenAs::Replace,
            };
            let guard = Guard::open(&self.root.root, &self.root.denied, path, false, mode)?;
            if let Some(prior) = prior {
                guard.ensure(self.versions.get(path).ok_or(Error::FileConflict)?)?;
                if text::digest(&guard.bounded_bytes(FILE_LIMIT)?) != prior.digest
                    || changed
                        && guard
                            .existing()
                            .ok_or(Error::FileConflict)?
                            .metadata()?
                            .permissions()
                            .readonly()
                {
                    return Err(Error::FileConflict);
                }
            } else if guard.existing().is_some() {
                return Err(Error::FileConflict);
            }
            if changed {
                changes.push(PublishedFile {
                    path: path.to_owned(),
                    binding: guard.binding,
                    owner: self.owner.clone(),
                    before: prior.map(|f| f.digest.clone()),
                    after: content.remove(path),
                });
            }
        }
        check()?;
        Ok(ContainerOutput {
            manifest: after,
            content,
            changes,
            root: self.root,
        })
    }
}

pub struct ContainerOutput {
    manifest: SnapshotManifest,
    content: BTreeMap<String, Vec<u8>>,
    changes: Vec<PublishedFile>,
    root: Files,
}

impl ContainerOutput {
    pub fn manifest(&self) -> &SnapshotManifest {
        &self.manifest
    }

    pub fn visit(&self, mut receive: impl FnMut(&str, &[u8]) -> io::Result<()>) -> Result<()> {
        let added = self
            .changes
            .iter()
            .filter_map(|f| f.after.as_ref().map(|v| (f.path.as_str(), v)))
            .collect::<BTreeMap<_, _>>();
        for item in &self.manifest.files {
            let data = self
                .content
                .get(&item.path)
                .or_else(|| added.get(item.path.as_str()).copied())
                .ok_or(Error::FileConflict)?;
            receive(&item.path, data)?;
        }
        Ok(())
    }

    pub fn into_files(self) -> (Files, Vec<PublishedFile>) {
        (self.root, self.changes)
    }
}
