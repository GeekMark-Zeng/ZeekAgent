//! Bounded, scope-projected validation inputs. Only generated private copies enter PSEC.
//! A scan of the source after capture checks every digest again, not just timestamps.

use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use ignore::gitignore::{Gitignore, GitignoreBuilder};
use serde::Serialize;
use sha2::{Digest, Sha256};
use zeekagent_security::{
    Authority, AuthorizedAction, Binding, Denial, Effect, FileScope, PathTarget, ProposedAction,
};

use super::{Files, Guard, OpenAs, Pins, Prepared, WorkspaceIdentity, tree};
use crate::{Access, CommandRequest, Error, PreparedCommand, Result, Sandbox, StopToken, text};
mod command;
pub use command::{CommandOutput, PublishedFile, ScopedCommand};
mod container;
pub use container::{ContainerOutput, ContainerSeal};

const CACHE_DIRECTORIES: &[&str] = &[
    "/.zeek/.config-*.tmp",
    "node_modules/",
    ".venv/",
    "venv/",
    "__pycache__/",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
    ".uv-cache/",
    ".cache/",
];
const PRIVATE: &[&str] = &[
    ".env",
    ".env.*",
    "!.env.example",
    "!.env.sample",
    ".ssh/",
    ".aws/",
    ".azure/",
    ".gnupg/",
    "id_rsa*",
    "id_ed25519*",
    "*.key",
    "*.p12",
    "*.pfx",
    "credentials.json",
    "credentials.yaml",
];

fn defaults() -> impl Iterator<Item = &'static str> {
    CACHE_DIRECTORIES.iter().chain(PRIVATE).copied()
}

#[derive(Clone, Serialize)]
pub struct CaptureSettings {
    pub max_file_bytes: usize,
    pub max_files: usize,
    pub max_total_bytes: u64,
    pub timeout: Duration,
    pub attempts: u32,
    /// Trusted configuration only. A request to inspect a file cannot add an inclusion.
    pub include: Vec<String>,
    pub exclude: Vec<String>,
    /// None means the complete authorized view. Some([]) is an empty
    /// validation directory. Missing named targets always fail closed.
    pub inputs: Option<Vec<PathTarget>>,
}

impl Default for CaptureSettings {
    fn default() -> Self {
        Self {
            max_file_bytes: 64 * 1024 * 1024,
            max_files: 100_000,
            max_total_bytes: 2 * 1024 * 1024 * 1024,
            timeout: Duration::from_secs(300),
            attempts: 3,
            include: Vec::new(),
            exclude: Vec::new(),
            inputs: None,
        }
    }
}

// Field order is part of the current-26 canonical JSON digest. Keep keys sorted.
#[derive(Debug, Eq, PartialEq, Serialize)]
pub struct ManifestEntry {
    pub byte_length: u64,
    pub digest: String,
    pub executable: bool,
    pub path: String,
}

#[derive(Debug, Eq, PartialEq, Serialize)]
pub struct SnapshotManifest {
    pub directories: Vec<String>,
    pub files: Vec<ManifestEntry>,
    pub schema_version: u8,
}

fn match_patterns<'a>(rules: impl IntoIterator<Item = &'a str>) -> Result<Gitignore> {
    let mut builder = GitignoreBuilder::new(".");
    builder
        .case_insensitive(true)
        .map_err(|_| Error::Invalid("Invalid file exclusion."))?;
    for rule in rules {
        builder
            .add_line(None, rule)
            .map_err(|_| Error::Invalid("Invalid file exclusion."))?;
    }
    builder
        .build()
        .map_err(|_| Error::Invalid("Invalid file exclusions."))
}

pub(super) struct InputFilter {
    defaults: Gitignore,
    exclude: Gitignore,
    include: Vec<String>,
    declared: Vec<String>,
    excluded: std::collections::BTreeSet<String>,
}

impl InputFilter {
    fn new(settings: &CaptureSettings) -> Result<Self> {
        if settings.exclude.iter().any(|line| {
            line.is_empty() || line.starts_with('!') || line.contains(['\r', '\n', '\0'])
        }) {
            return Err(Error::Invalid("File exclusions can only remove paths."));
        }
        for path in &settings.include {
            PathTarget::file(path)?;
        }
        Ok(Self {
            defaults: match_patterns(defaults())?,
            exclude: match_patterns(settings.exclude.iter().map(String::as_str))?,
            include: settings.include.clone(),
            declared: Vec::new(),
            excluded: Default::default(),
        })
    }

    pub(super) fn skip(&self, path: &str, folder: bool, ignored: bool) -> bool {
        let forced = self.include.iter().any(|file| {
            if folder {
                tree::relative(file, path).is_some()
            } else {
                file == path
            }
        });
        let output = self.declared.iter().any(|file| {
            if folder {
                tree::relative(file, path).is_some()
            } else {
                file == path
            }
        });
        // A declared output can require traversing an otherwise ignored
        // directory. This never makes its siblings or private names visible.
        let cached_parent = output
            && folder
            && CACHE_DIRECTORIES.iter().any(|name| {
                name.trim_end_matches('/')
                    .eq_ignore_ascii_case(path.rsplit('/').next().unwrap_or(""))
            });
        let default_skip = if !output && !self.declared.is_empty() {
            self.defaults
                .matched_path_or_any_parents(path, folder)
                .is_ignore()
        } else {
            !cached_parent && self.defaults.matched(path, folder).is_ignore()
        };
        self.excluded.contains(&path.to_lowercase())
            || self.exclude.matched(path, folder).is_ignore()
            || (!forced && (ignored && !output || default_skip))
    }

    pub(super) fn excluded(&self, path: &str) -> bool {
        self.excluded.contains(&path.to_lowercase())
    }
}

pub struct PreparedSnapshot {
    request: Prepared,
    settings: CaptureSettings,
    filter: InputFilter,
}

impl Files {
    /// Determine whether a named input is a leaf or a directory using only
    /// pinned, authorized metadata. A partial subtree grant never becomes
    /// a full directory grant. Root denotes the caller's existing scope.
    pub fn input_targets(&self, paths: &[String]) -> Result<Option<Vec<PathTarget>>> {
        if paths.len() > 256 {
            return Err(Error::FileScope);
        }
        if paths.iter().any(|s| s == ".") {
            return if paths.len() == 1 {
                Ok(None)
            } else {
                Err(Error::FileScope)
            };
        }
        let mut targets = Vec::with_capacity(paths.len());
        for path in paths {
            if !self.scope.readable(path) {
                return Err(Error::FileScope);
            }
            let target = if Guard::open(&self.root, &self.denied, path, true, OpenAs::Metadata)
                .is_ok()
            {
                PathTarget::subtree(path)?
            } else {
                let item = Guard::open(&self.root, &self.denied, path, false, OpenAs::Metadata)?;
                if item.existing().is_none() {
                    return Err(Error::FileScope);
                }
                PathTarget::file(path)?
            };
            if !self.scope.allows_input(&target) {
                return Err(Error::FileScope);
            }
            targets.push(target);
        }
        Ok(Some(targets))
    }

    pub fn prepare_snapshot(&self, settings: CaptureSettings) -> Result<PreparedSnapshot> {
        self.prepare_inputs("run_validation", settings)
    }

    pub fn prepare_browser_snapshot(&self, settings: CaptureSettings) -> Result<PreparedSnapshot> {
        self.prepare_inputs("run_browser", settings)
    }

    fn prepare_inputs(&self, tool: &str, settings: CaptureSettings) -> Result<PreparedSnapshot> {
        if settings.max_files == 0
            || settings.max_total_bytes == 0
            || settings.max_file_bytes == 0
            || settings.timeout.is_zero()
            || settings.attempts == 0
        {
            return Err(Error::FileLimit);
        }
        let mut source = self.clone();
        if let Some(targets) = &settings.inputs {
            if (targets.is_empty() && tool != "run_validation")
                || targets
                    .iter()
                    .any(|target| !source.scope.allows_input(target))
            {
                return Err(Error::FileScope);
            }
            source.scope = source.scope.restrict_read(targets.clone());
        }
        let filter = InputFilter::new(&settings)?;
        let guard = Guard::open(&source.root, &source.denied, ".", true, OpenAs::Metadata)?;
        let request = source.prepare(
            ".",
            guard,
            tool,
            Effect::FileRead,
            (
                "closed-inputs-v1",
                defaults().collect::<Vec<_>>(),
                &settings,
            ),
        )?;
        Ok(PreparedSnapshot {
            request,
            settings,
            filter,
        })
    }
}

fn executable(path: &str) -> bool {
    path.rsplit_once('.').is_some_and(|(_, suffix)| {
        ["exe", "bat", "cmd", "com"]
            .iter()
            .any(|extension| suffix.eq_ignore_ascii_case(extension))
    })
}

fn project(
    files: &Files,
    plan: &CaptureSettings,
    filter: tree::Walk<'_>,
    destination: Option<&Path>,
    mut check: impl FnMut() -> Result<()>,
) -> Result<SnapshotManifest> {
    // An environment check needs the registered executable but no project
    // entries. The private copy must still be scanned during verification.
    if matches!(filter, tree::Walk::Inputs(_)) && plan.inputs.as_ref().is_some_and(Vec::is_empty) {
        check()?;
        return Ok(SnapshotManifest {
            directories: Vec::new(),
            files: Vec::new(),
            schema_version: 1,
        });
    }
    let mut inventory = tree::scan(files, ".", filter, &mut check)?;
    if inventory.files.len() > plan.max_files {
        return Err(Error::FileLimit);
    }
    inventory.files.sort_unstable_by(|a, b| a.path.cmp(&b.path));
    let mut total = 0u64;
    for file in &inventory.files {
        total = total.checked_add(file.size).ok_or(Error::FileLimit)?;
        if total > plan.max_total_bytes || file.size > plan.max_file_bytes as u64 {
            return Err(Error::FileLimit);
        }
    }
    if let Some(required) = &plan.inputs {
        for target in required {
            let present = if target.is_subtree() {
                inventory
                    .directories
                    .binary_search_by(|s| s.as_str().cmp(target.path()))
                    .is_ok()
            } else {
                inventory
                    .files
                    .binary_search_by(|s| s.path.as_str().cmp(target.path()))
                    .is_ok()
            };
            if !present {
                return Err(Error::FileScope);
            }
        }
    }
    let mut result = SnapshotManifest {
        directories: inventory.directories,
        files: Vec::with_capacity(inventory.files.len()),
        schema_version: 1,
    };
    let mut pins = Pins::default();
    if let Some(root) = destination {
        pins.directory(root)?;
        for path in &result.directories {
            check()?;
            let target = root.join(path);
            fs::create_dir(&target)?;
            pins.pin_directory(&target)?;
        }
    }
    for entry in inventory.files {
        check()?;
        let guard = Guard::open(&files.root, &files.denied, &entry.path, false, OpenAs::Read)?;
        let bytes = guard.bounded_bytes(plan.max_file_bytes)?;
        if entry.size != bytes.len() as u64 {
            return Err(Error::FileConflict);
        }
        if let Some(root) = destination {
            let mut file = OpenOptions::new()
                .create_new(true)
                .write(true)
                .open(root.join(&entry.path))?;
            file.write_all(&bytes)?;
        }
        let executable = executable(&entry.path);
        result.files.push(ManifestEntry {
            byte_length: entry.size,
            digest: text::digest(&bytes),
            executable,
            path: entry.path,
        });
    }
    Ok(result)
}

impl PreparedSnapshot {
    pub fn action(&self) -> &ProposedAction {
        &self.request.action
    }

    pub fn capture(
        self,
        grant: AuthorizedAction,
        stop: &StopToken,
        mut live: impl FnMut() -> io::Result<Authority>,
    ) -> Result<FrozenInputs> {
        let started = Instant::now();
        let mut check = || -> Result<()> {
            if stop.is_cancelled() {
                return Err(Error::Cancelled);
            }
            if started.elapsed() >= self.settings.timeout {
                return Err(Error::FileLimit);
            }
            grant.verify(&live()?, self.action())?;
            Ok(())
        };
        check()?;
        let source = &self.request.files;
        let _root = self.request.reopen(true, OpenAs::Metadata)?;
        let protected: Vec<PathBuf> = std::iter::once(&source.root)
            .chain(source.denied.iter())
            .map(|t| t.path.clone())
            .collect();
        let mut pins = Pins::default();
        let temp = pins.directory(&std::env::temp_dir())?;
        if protected.iter().any(|path| temp.path.starts_with(path)) {
            return Err(Error::FileScope);
        }
        let mode = tree::Walk::Inputs(&self.filter);
        for _ in 0..self.settings.attempts {
            check()?;
            let copy = tempfile::Builder::new()
                .prefix("zeek-input-")
                .tempdir_in(&temp.path)?;
            let manifest = project(source, &self.settings, mode, Some(copy.path()), &mut check)?;
            let after = project(source, &self.settings, mode, None, &mut check)?;
            if manifest != after {
                continue;
            }
            let private = Files::open(&source.id, copy.path(), &protected, FileScope::default())?;
            let digest = text::digest(&serde_json::to_vec(&manifest).map_err(io::Error::other)?);
            let writes = if self.action().tool == "run_shell" {
                command::targets(source, &manifest, &self.filter.declared, &mut check)?
            } else {
                Vec::new()
            };
            let owner = SnapshotOwner::from(grant.binding());
            grant.consume(&live()?, self.action())?;
            return Ok(FrozenInputs(Arc::new(Materialized {
                private,
                protected,
                manifest,
                digest,
                owner,
                tool: self.action().tool.clone(),
                original: source.identity(),
                settings: self.settings,
                writes,
                _owner: copy,
            })));
        }
        Err(Error::FileConflict)
    }
}

/// Snapshot reuse may span operations in the same run, but never a different
/// owner, restored generation, or permission revision. Retain no lease secret.
#[derive(Eq, PartialEq)]
struct SnapshotOwner {
    session: String,
    run: String,
    database_generation: u64,
    run_generation: u64,
    revision: u64,
}

impl From<&Binding> for SnapshotOwner {
    fn from(current: &Binding) -> Self {
        Self {
            session: current.session_id.clone(),
            run: current.run_id.clone(),
            database_generation: current.database_generation,
            run_generation: current.run_generation,
            revision: current.permission_revision,
        }
    }
}

struct Materialized {
    private: Files,
    protected: Vec<PathBuf>,
    manifest: SnapshotManifest,
    digest: String,
    owner: SnapshotOwner,
    tool: String,
    original: WorkspaceIdentity,
    settings: CaptureSettings,
    writes: Vec<command::Target>,
    _owner: tempfile::TempDir,
}

/// A private immutable worktree. No public method hands out its path or writable access.
/// A pending command retains this owner until all native process handles are settled.
#[derive(Clone)]
pub struct FrozenInputs(Arc<Materialized>);

impl FrozenInputs {
    pub fn manifest(&self) -> &SnapshotManifest {
        &self.0.manifest
    }
    pub fn digest(&self) -> &str {
        &self.0.digest
    }

    pub fn workspace_id(&self) -> &str {
        &self.0.private.id
    }

    pub fn workspace_identity(&self) -> WorkspaceIdentity {
        self.0.original
    }

    pub fn check_owner(&self, binding: &Binding, tool: &str) -> Result<()> {
        if self.workspace_id() != binding.workspace_id
            || self.0.tool != tool
            || self.0.owner != SnapshotOwner::from(binding)
        {
            return Err(Error::Denied(Denial::Changed));
        }
        Ok(())
    }

    /// Return only declared snapshot bytes to the owning paired browser. Never
    /// resolve a missing dependency against the live worktree or its aliases.
    pub fn browser_resource(&self, binding: &Binding, path: &str) -> Result<Vec<u8>> {
        self.check_owner(binding, "run_browser")?;
        let files = &self.0.manifest.files;
        let index = files
            .binary_search_by(|file| file.path.as_str().cmp(path))
            .map_err(|_| Error::FileScope)?;
        self.read_manifest_file(&files[index], 16 * 1024 * 1024)
    }

    /// Return a single captured file to the container input channel.
    /// Membership and owner checks precede each read. Recheck the bytes too.
    pub fn container_resource(&self, owner: &Binding, path: &str) -> Result<Vec<u8>> {
        self.check_owner(owner, "run_validation")?;
        let entries = &self.0.manifest.files;
        let index = entries
            .binary_search_by(|f| f.path.as_str().cmp(path))
            .map_err(|_| Error::FileScope)?;
        self.read_manifest_file(
            &entries[index],
            self.0.settings.max_file_bytes.min(64 * 1024 * 1024),
        )
    }

    fn read_manifest_file(&self, expected: &ManifestEntry, limit: usize) -> Result<Vec<u8>> {
        let copy = &self.0.private;
        let guard = Guard::open(
            &copy.root,
            &copy.denied,
            &expected.path,
            false,
            OpenAs::Read,
        )?;
        let bytes = guard.bounded_bytes(limit)?;
        if bytes.len() as u64 != expected.byte_length || text::digest(&bytes) != expected.digest {
            return Err(Error::FileConflict);
        }
        Ok(bytes)
    }

    /// Stream verified bytes into immutable blob storage outside the writer
    /// transaction. The publisher must recheck live authority before committing.
    pub fn visit_files(
        &self,
        owner: &Binding,
        mut publish: impl FnMut(&ManifestEntry, &[u8]) -> io::Result<()>,
    ) -> Result<()> {
        if !matches!(self.0.tool.as_str(), "run_validation" | "run_shell") {
            return Err(Error::FileScope);
        }
        self.check_owner(owner, &self.0.tool)?;
        let limit = self.0.settings.max_file_bytes.min(64 * 1024 * 1024);
        for expected in &self.0.manifest.files {
            let bytes = self.read_manifest_file(expected, limit)?;
            publish(expected, &bytes)?;
        }
        Ok(())
    }

    pub(in crate::windows) fn browser_workspace(
        &self,
        sandbox: &Sandbox,
    ) -> Result<crate::Workspace> {
        if self.0.tool != "run_browser" {
            return Err(Error::FileScope);
        }
        let copy = &self.0.private;
        sandbox
            .workspace(&copy.id, &copy.root.path, &self.0.protected)?
            .require_identity(copy.identity())
    }

    pub fn prepare_validation(
        &self,
        sandbox: &Sandbox,
        request: CommandRequest,
    ) -> Result<PreparedCommand> {
        if request.access != Access::ReadOnly || self.0.tool != "run_validation" {
            return Err(Error::FileScope);
        }
        let copy = &self.0.private;
        let view = sandbox
            .workspace(&copy.id, &copy.root.path, &self.0.protected)?
            .require_identity(copy.identity())?;
        let mut command = view.prepare(request)?;
        let binding = serde_json::to_vec(&(
            "validation-v1",
            command.proposed.fingerprint,
            &self.0.original,
            self.digest(),
        ))
        .map_err(io::Error::other)?;
        command.proposed.fingerprint = Sha256::digest(binding).into();
        command.snapshot = Some(self.clone());
        Ok(command)
    }

    pub(in crate::windows) fn verify(&self, stop: &StopToken) -> Result<()> {
        let captured = Instant::now();
        let current = project(
            &self.0.private,
            &self.0.settings,
            tree::Walk::Private,
            None,
            || {
                if stop.is_cancelled() {
                    return Err(Error::Cancelled);
                }
                if captured.elapsed() >= self.0.settings.timeout {
                    return Err(Error::FileLimit);
                }
                Ok(())
            },
        )?;
        if current != self.0.manifest {
            return Err(Error::FileConflict);
        }
        Ok(())
    }
}
