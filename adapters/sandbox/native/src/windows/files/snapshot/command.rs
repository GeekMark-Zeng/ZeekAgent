//! An offline foreground command owns one mutable, disposable snapshot.
//! Its complete output is inspected only after every child has exited.
use super::*;
use crate::windows::{guard::Binding as FileBinding, policy};
use crate::{Execution, LaunchRecord, Mutation, PreparedMutation};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_security::FileEffect;

#[derive(Serialize)]
pub(super) struct Target {
    path: String,
    binding: FileBinding,
}

pub(super) fn entry<'a>(manifest: &'a SnapshotManifest, path: &str) -> Option<&'a ManifestEntry> {
    manifest
        .files
        .binary_search_by(|item| item.path.as_str().cmp(path))
        .ok()
        .map(|i| &manifest.files[i])
}

pub(super) fn targets(
    files: &Files,
    manifest: &SnapshotManifest,
    paths: &[String],
    check: &mut impl FnMut() -> Result<()>,
) -> Result<Vec<Target>> {
    paths
        .iter()
        .map(|path| {
            check()?;
            let guard = Guard::open(&files.root, &files.denied, path, false, OpenAs::Metadata)?;
            let existing = guard.existing().is_some();
            if existing != entry(manifest, path).is_some()
                || existing
                    && ![FileEffect::Write, FileEffect::Delete]
                        .into_iter()
                        .any(|effect| files.scope.writable(path, effect, false))
                || !existing && !files.scope.writable(path, FileEffect::Create, false)
            {
                return Err(Error::FileScope);
            }
            Ok(Target {
                path: path.clone(),
                binding: guard.binding,
            })
        })
        .collect()
}

impl Files {
    /// Include exact outputs previously committed by this run. Keep the
    /// normal read-only snapshot and current service exclusions in force.
    pub fn prepare_observed_snapshot(
        &self,
        settings: CaptureSettings,
        published: &[String],
    ) -> Result<PreparedSnapshot> {
        if published.len() > settings.max_files || published.iter().any(|p| !self.scope.readable(p))
        {
            return Err(Error::FileScope);
        }
        let mut plan = self.prepare_snapshot(settings)?;
        plan.filter.declared = published.to_owned();
        plan.request.action.fingerprint = Sha256::digest(
            serde_json::to_vec(&(
                "published-inputs-v1",
                plan.request.action.fingerprint,
                published,
            ))
            .map_err(io::Error::other)?,
        )
        .into();
        Ok(plan)
    }

    /// Include an ignored output's original bytes but never override the
    /// service exclusions or grant access to another actor's private files.
    pub fn prepare_scoped_snapshot(
        &self,
        settings: CaptureSettings,
        writes: &[String],
        excluded: &BTreeSet<String>,
    ) -> Result<PreparedSnapshot> {
        let mut names = BTreeSet::new();
        if settings.inputs.is_some()
            || writes.len() > 256
            || writes.iter().any(|path| {
                path.contains(['[', ']'])
                    || !self.scope.readable(path)
                    || !names.insert(path.to_lowercase())
                    || excluded.contains(&path.to_lowercase())
            })
        {
            return Err(Error::FileScope);
        }
        let mut plan = self.prepare_inputs("run_shell", settings)?;
        plan.filter.declared = writes.to_vec();
        plan.filter.excluded.clone_from(excluded);
        let fingerprint = serde_json::to_vec(&(
            "scoped-inputs-v1",
            plan.request.action.fingerprint,
            writes,
            excluded,
        ))
        .map_err(io::Error::other)?;
        plan.request.action.fingerprint = Sha256::digest(fingerprint).into();
        Ok(plan)
    }
}

pub struct ScopedCommand {
    command: PreparedCommand,
    inputs: FrozenInputs,
}

impl FrozenInputs {
    pub fn prepare_scoped(
        self,
        sandbox: &Sandbox,
        request: CommandRequest,
        script: bool,
    ) -> Result<ScopedCommand> {
        if self.0.tool != "run_shell"
            || request.access != Access::WorkspaceWrite
            || Arc::strong_count(&self.0) != 1
        {
            return Err(Error::FileScope);
        }
        let copy = &self.0.private;
        let view = sandbox
            .workspace(&copy.id, &copy.root.path, &self.0.protected)?
            .require_identity(copy.identity())?;
        let mut command = view.prepare_shell(request, script, false)?;
        let request = &command.request;
        let image = command.workspace.image(request, command.script.as_ref())?;
        // The disposable folder name changes on review. Bind the original
        // root, declared leaves, actual executable and immutable inputs.
        let fingerprint = serde_json::to_vec(&(
            "scoped-command-v1",
            policy::MXC_SHA256,
            policy::NODE_STARTUP,
            &command.workspace.backend.windows,
            &copy.id,
            &self.0.original,
            &self.0.writes,
            self.digest(),
            &request.program,
            image,
            &request.arguments,
            &request.cwd,
            script,
            request.timeout,
            request.output_limit,
        ))
        .map_err(io::Error::other)?;
        command.proposed.fingerprint = Sha256::digest(fingerprint).into();
        command.snapshot = Some(self.clone());
        Ok(ScopedCommand {
            command,
            inputs: self,
        })
    }
}

impl ScopedCommand {
    pub fn action(&self) -> &ProposedAction {
        self.command.action()
    }

    pub fn run(
        self,
        grant: AuthorizedAction,
        stop: &StopToken,
        register: impl FnOnce(&LaunchRecord) -> io::Result<()>,
        live: impl FnOnce() -> io::Result<Authority>,
    ) -> Result<(Execution, CommandOutput)> {
        let owner = grant.binding().clone();
        let execution = self.command.run(grant, stop, register, live)?;
        Ok((
            execution,
            CommandOutput {
                inputs: self.inputs,
                owner,
            },
        ))
    }
}

pub struct CommandOutput {
    inputs: FrozenInputs,
    owner: Binding,
}

/// Only the exact bytes read back from an admitted command become a
/// mutation. Publication still requires a fresh per-file authorization.
pub struct PublishedFile {
    pub(super) path: String,
    pub(super) binding: FileBinding,
    pub(super) before: Option<String>,
    pub(super) after: Option<Vec<u8>>,
    pub(super) owner: Binding,
}

impl PublishedFile {
    pub fn belongs_to(&self, owner: &Binding) -> bool {
        self.owner == *owner
    }
    pub fn path(&self) -> &str {
        &self.path
    }
    pub fn before(&self) -> Option<&str> {
        self.before.as_deref()
    }
    pub fn after(&self) -> Option<String> {
        self.after.as_deref().map(text::digest)
    }
    pub fn prepare(self, files: &Files) -> Result<PreparedMutation> {
        let mutation = match self.after {
            Some(content) => Mutation::Write {
                content,
                expected_digest: self.before,
            },
            None => Mutation::Delete {
                expected_digest: self.before.ok_or(Error::FileConflict)?,
            },
        };
        let prepared = files.prepare_mutation(&self.path, mutation)?;
        prepared.target.binding.check_publication(&self.binding)?;
        Ok(prepared)
    }
}

impl CommandOutput {
    fn check(&self, current: Authority, stop: &StopToken) -> Result<()> {
        if stop.is_cancelled() {
            return Err(Error::Cancelled);
        }
        if self.owner != current.binding {
            return Err(Error::Denied(Denial::Changed));
        }
        self.inputs.check_owner(&self.owner, "run_shell")
    }

    /// Never apply ignore patterns to generated content. Unknown or
    /// unsupported paths prevent publication of the entire batch.
    pub fn capture(
        &self,
        stop: &StopToken,
        mut live: impl FnMut() -> io::Result<Authority>,
    ) -> Result<SnapshotManifest> {
        let private = &self.inputs.0;
        let start = Instant::now();
        project(
            &private.private,
            &private.settings,
            tree::Walk::Private,
            None,
            || {
                if start.elapsed() >= private.settings.timeout {
                    return Err(Error::FileLimit);
                }
                self.check(live()?, stop)
            },
        )
    }

    pub fn visit(
        &self,
        manifest: &SnapshotManifest,
        stop: &StopToken,
        mut live: impl FnMut() -> io::Result<Authority>,
        mut publish: impl FnMut(&ManifestEntry, &[u8]) -> io::Result<()>,
    ) -> Result<()> {
        for item in &manifest.files {
            self.check(live()?, stop)?;
            let bytes = self
                .inputs
                .read_manifest_file(item, self.inputs.0.settings.max_file_bytes)?;
            publish(item, &bytes)?;
        }
        Ok(())
    }

    pub fn publication(
        &self,
        files: &Files,
        output: &SnapshotManifest,
        stop: &StopToken,
        mut live: impl FnMut() -> io::Result<Authority>,
    ) -> Result<Vec<PublishedFile>> {
        let base = &self.inputs.0;
        self.check(live()?, stop)?;
        if base.writes.is_empty() {
            return Ok(Vec::new());
        }
        if files.identity() != base.original || files.id != base.private.id {
            return Err(Error::FileConflict);
        }
        let before = &base.manifest;
        let allowed = base
            .writes
            .iter()
            .map(|t| (t.path.as_str(), &t.binding))
            .collect::<BTreeMap<_, _>>();
        let outside = || {
            Error::Invalid("The private command changed a path outside its declared write_paths.")
        };
        let paths = before
            .files
            .iter()
            .chain(output.files.iter())
            .map(|f| f.path.as_str())
            .collect::<BTreeSet<_>>();
        let mut changed = Vec::new();
        for path in paths {
            let old = entry(before, path);
            let new = entry(output, path);
            if old == new {
                continue;
            }
            let binding = allowed.get(path).ok_or_else(outside)?;
            let effect = match (old, new) {
                (None, Some(_)) => FileEffect::Create,
                (Some(_), None) => FileEffect::Delete,
                _ => FileEffect::Write,
            };
            if !files.scope.writable(path, effect, false) || !files.scope.readable(path) {
                return Err(Error::FileScope);
            }
            self.check(live()?, stop)?;
            let mode = if new.is_none() {
                OpenAs::Delete
            } else {
                OpenAs::Replace
            };
            let guard = Guard::open(&files.root, &files.denied, path, false, mode)?;
            guard.ensure(binding)?;
            if let Some(file) = guard.existing()
                && file.metadata()?.permissions().readonly()
            {
                return Err(Error::FileConflict);
            }
            let prior = guard.existing().map(|_| guard.bytes()).transpose()?;
            let expected = old.map(|f| f.digest.clone());
            if prior.as_deref().map(text::digest) != expected {
                return Err(Error::FileConflict);
            }
            let bytes = new
                .map(|f| self.inputs.read_manifest_file(f, crate::MAX_FILE_BYTES))
                .transpose()?;
            changed.push(PublishedFile {
                path: path.into(),
                binding: guard.binding,
                owner: self.owner.clone(),
                before: expected,
                after: bytes,
            });
        }
        if before
            .directories
            .iter()
            .any(|path| output.directories.binary_search(path).is_err())
            || output.directories.iter().any(|dir| {
                before.directories.binary_search(dir).is_err()
                    && !changed.iter().any(|file| {
                        file.before.is_none()
                            && tree::relative(&file.path, dir).is_some_and(|s| !s.is_empty())
                    })
            })
        {
            return Err(outside());
        }
        self.check(live()?, stop)?;
        Ok(changed)
    }
}
