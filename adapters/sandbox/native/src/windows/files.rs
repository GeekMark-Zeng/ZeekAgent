//! File tools over the same verified workspace boundary as process containers.
//! Capture action identity before asking for authority. Reopen through pinned directory
//! handles and recheck the live lease before exposing bytes or publishing a change.

use std::fs;
use std::io;
use std::os::windows::fs::MetadataExt;
use std::path::{Path, PathBuf};

use base64::{Engine as _, engine::general_purpose::STANDARD};
use serde::{Serialize, Serializer};
use sha2::{Digest, Sha256};
use windows_sys::Win32::Storage::FileSystem::FILE_ATTRIBUTE_REPARSE_POINT;
use zeekagent_security::{
    Authority, AuthorizedAction, Effect, FileEffect, FileScope, ProposedAction, Targets,
};

use super::WorkspaceIdentity;
use super::guard::{Binding, Guard, OpenAs};
use super::paths::{Pins, Target};
use super::{Workspace, atomic};
use crate::{Error, MAX_FILE_BYTES, Result, TextEdit, TextPage, text};

mod external;
pub use external::ExternalTarget;
mod removal;
mod search;
pub use removal::PreparedRemoval;
mod preview;
pub use preview::{PreparedPreview, PreviewResult};
mod snapshot;
mod tree;
pub use search::{ContentHit, PreparedSearch, SearchQuery, SearchResult};
pub use snapshot::{
    CaptureSettings, CommandOutput, ContainerOutput, ContainerSeal, FrozenInputs, ManifestEntry,
    PreparedSnapshot, PublishedFile, ScopedCommand, SnapshotManifest,
};

#[derive(Clone)]
pub struct Files {
    id: String,
    root: Target,
    denied: Vec<Target>,
    scope: FileScope,
    external: Option<bool>,
}

#[derive(Serialize)]
pub enum FileRead {
    Text {
        start_line: usize,
        max_lines: Option<usize>,
    },
    Bytes {
        offset: usize,
        max_bytes: usize,
        expected_digest: Option<String>,
    },
    Directory {
        limit: usize,
    },
}

#[derive(Debug, Serialize)]
pub struct DirectoryEntry {
    pub path: String,
    pub kind: &'static str,
    #[serde(skip)]
    size: u64,
}

fn serialize_bytes<S: Serializer>(
    bytes: &[u8],
    serializer: S,
) -> std::result::Result<S::Ok, S::Error> {
    serializer.serialize_str(&STANDARD.encode(bytes))
}

#[derive(Debug, Serialize)]
#[serde(untagged)]
pub enum FileResult {
    Text(TextPage),
    Bytes {
        path: String,
        digest: String,
        encoding: &'static str,
        offset: usize,
        #[serde(rename = "content", serialize_with = "serialize_bytes")]
        bytes: Vec<u8>,
        #[serde(rename = "byte_length")]
        total_bytes: usize,
        next_offset: Option<usize>,
    },
    Directory {
        path: String,
        entries: Vec<DirectoryEntry>,
        truncated: bool,
    },
}

pub enum Mutation {
    Write {
        content: Vec<u8>,
        expected_digest: Option<String>,
    },
    Copy {
        source_path: String,
        source_digest: String,
        expected_digest: Option<String>,
        max_bytes: usize,
    },
    Edit {
        edits: Vec<TextEdit>,
        expected_digest: String,
    },
    Delete {
        expected_digest: String,
    },
}

impl Mutation {
    /// Strict canonical Base64 for binary file writes. No whitespace, padding variants
    /// or nonzero discarded bits are accepted.
    pub fn base64(value: &str, expected_digest: Option<String>) -> Result<Self> {
        if value.len() > MAX_FILE_BYTES.div_ceil(3) * 4 {
            return Err(Error::FileLimit);
        }
        let content = STANDARD
            .decode(value)
            .map_err(|_| Error::Invalid("Expected canonical standard Base64."))?;
        if content.len() > MAX_FILE_BYTES {
            return Err(Error::FileLimit);
        }
        Ok(Self::Write {
            content,
            expected_digest,
        })
    }
}

/// Written to the operation journal before the first change. The success of the
/// publication is recorded separately, only after the executor has returned.
#[derive(Debug, Eq, PartialEq, Serialize)]
pub struct Change {
    pub operation_id: String,
    pub action_fingerprint: [u8; 32],
    pub path: String,
    pub before_digest: Option<String>,
    pub after_digest: Option<String>,
    pub created_parents: Vec<String>,
    pub staging_path: Option<String>,
}

struct Prepared {
    files: Files,
    path: String,
    binding: Binding,
    action: ProposedAction,
}

pub struct PreparedRead {
    target: Prepared,
    read: FileRead,
}

pub struct PreparedMutation {
    target: Prepared,
    mutation: Mutation,
    source_binding: Option<Box<Binding>>,
}

fn valid_digest(value: &str) -> bool {
    value.strip_prefix("sha256:").is_some_and(|hex| {
        hex.len() == 64
            && hex
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    })
}

impl Workspace {
    pub fn files(&self, scope: FileScope) -> Files {
        Files {
            id: self.id.clone(),
            root: self.root.clone(),
            denied: self.denied.clone(),
            scope,
            external: None,
        }
    }
}

impl Files {
    pub fn identity(&self) -> WorkspaceIdentity {
        self.root.identity.directory_id()
    }

    pub fn require_identity(self, expected: WorkspaceIdentity) -> Result<Self> {
        if self.identity() != expected {
            return Err(Error::FileConflict);
        }
        Ok(self)
    }

    /// Open a trusted worktree for file-only use. Tool availability does not depend
    /// on the presence of an interpreter or a runnable process isolation backend.
    pub fn open(id: &str, root: &Path, denied: &[PathBuf], scope: FileScope) -> Result<Self> {
        if id.trim().is_empty() {
            return Err(Error::FileScope);
        }
        let mut pins = Pins::default();
        let root = pins.directory(root)?;
        let denied = denied
            .iter()
            .map(|p| pins.directory(p))
            .collect::<Result<Vec<_>>>()?;
        if denied.iter().any(|p| root.path.starts_with(&p.path)) {
            return Err(Error::FileScope);
        }
        Ok(Self {
            id: id.to_owned(),
            root,
            denied,
            scope,
            external: None,
        })
    }

    fn prepare(
        &self,
        path: &str,
        guard: Guard,
        tool: &str,
        effect: Effect,
        inputs: impl Serialize,
    ) -> Result<Prepared> {
        // A durable user grant can span unbound conversations. The live
        // action and one-use permit still bind the exact session subject.
        let (domain, scope) = if self.external.is_some() {
            ("external-files-v1", "local")
        } else {
            ("workspace-files-v1", self.id.as_str())
        };
        let fixed = serde_json::to_vec(&(
            domain,
            scope,
            &self.root,
            &self.denied,
            &self.scope,
            path,
            &guard.binding,
            tool,
            inputs,
        ))
        .map_err(io::Error::other)?;
        Ok(Prepared {
            files: self.clone(),
            path: path.to_owned(),
            binding: guard.binding,
            action: ProposedAction {
                workspace_id: self.id.clone(),
                tool: tool.to_owned(),
                effect,
                targets: if self.external.is_some() {
                    Targets::IncludesExternal
                } else {
                    Targets::AllInside
                },
                high_risk: self.external.unwrap_or(false),
                fingerprint: Sha256::digest(fixed).into(),
            },
        })
    }

    /// Only the fixed configuration filename is admissible here. The same
    /// inherited read scope, pinned parents and single-file identity apply.
    pub fn instruction(&self, path: &str) -> Result<Option<Vec<u8>>> {
        if self.external.is_some()
            || !self.scope.readable(path)
            || path.rsplit('/').next() != Some("AGENTS.md")
        {
            return Err(Error::FileScope);
        }
        let guard = Guard::open(&self.root, &self.denied, path, false, OpenAs::Read)?;
        if guard.existing().is_none() {
            return Ok(None);
        }
        let bytes = guard.bounded_bytes(4 * 1024 * 1024)?;
        guard.verify_replacement()?;
        Ok(Some(bytes))
    }

    pub fn prepare_read(&self, path: &str, read: FileRead) -> Result<PreparedRead> {
        let directory = matches!(read, FileRead::Directory { .. });
        if !(if directory {
            self.scope.visible_directory(path)
        } else {
            self.scope.readable(path)
        }) {
            return Err(Error::FileScope);
        }
        match &read {
            FileRead::Text {
                start_line,
                max_lines,
            } => text::validate_range(*start_line, *max_lines)?,
            FileRead::Bytes {
                max_bytes,
                expected_digest,
                ..
            } => {
                if !(1..=32768).contains(max_bytes)
                    || expected_digest.as_deref().is_some_and(|d| !valid_digest(d))
                {
                    return Err(Error::Invalid("Invalid binary pagination."));
                }
            }
            FileRead::Directory { limit } => {
                if !(1..=1000).contains(limit) {
                    return Err(Error::FileLimit);
                }
            }
        }
        let guard = Guard::open(&self.root, &self.denied, path, directory, OpenAs::Metadata)?;
        if !directory && guard.existing().is_none() {
            return Err(io::Error::from(io::ErrorKind::NotFound).into());
        }
        let tool = if directory {
            "list_directory"
        } else {
            "read_file"
        };
        let target = self.prepare(path, guard, tool, Effect::FileRead, &read)?;
        Ok(PreparedRead { target, read })
    }

    pub fn prepare_mutation(&self, path: &str, mutation: Mutation) -> Result<PreparedMutation> {
        let (tool, step, effect, expected) = match &mutation {
            Mutation::Write {
                expected_digest, ..
            }
            | Mutation::Copy {
                expected_digest, ..
            } => {
                if matches!(&mutation,Mutation::Write{content,..} if content.len() > MAX_FILE_BYTES)
                {
                    return Err(Error::FileLimit);
                }
                let step = if expected_digest.is_some() {
                    FileEffect::Write
                } else {
                    FileEffect::Create
                };
                (
                    "write_file",
                    step,
                    Effect::FileWrite,
                    expected_digest.as_deref(),
                )
            }
            Mutation::Edit {
                edits,
                expected_digest,
            } => {
                text::validate_edits(edits)?;
                if !self.scope.readable(path) {
                    return Err(Error::FileScope);
                }
                (
                    "edit_file",
                    FileEffect::Write,
                    Effect::FileWrite,
                    Some(expected_digest.as_str()),
                )
            }
            Mutation::Delete { expected_digest } => (
                "delete_file",
                FileEffect::Delete,
                Effect::FileDelete,
                Some(expected_digest.as_str()),
            ),
        };
        if !self.scope.writable(path, step, false) {
            return Err(Error::FileScope);
        }
        if expected.is_some_and(|d| !valid_digest(d)) {
            return Err(Error::Invalid("Invalid expected file digest."));
        }
        let guard = Guard::open(&self.root, &self.denied, path, false, OpenAs::Metadata)?;
        if guard.existing().is_some() != expected.is_some() {
            return Err(Error::FileConflict);
        }
        let mut source_binding = None;
        let inputs = match &mutation {
            Mutation::Write { content, .. } => text::digest(content),
            Mutation::Copy {
                source_path,
                source_digest,
                max_bytes,
                ..
            } => {
                if self.external.is_some()
                    || source_path.eq_ignore_ascii_case(path)
                    || !self.scope.readable(source_path)
                    || !valid_digest(source_digest)
                {
                    return Err(Error::FileScope);
                }
                let input =
                    Guard::open(&self.root, &self.denied, source_path, false, OpenAs::Read)?;
                let bytes = input.bounded_bytes((*max_bytes).min(MAX_FILE_BYTES))?;
                if text::digest(&bytes) != *source_digest {
                    return Err(Error::FileConflict);
                }
                let binding = Box::new(input.binding);
                let key = text::digest(
                    &serde_json::to_vec(&(
                        "copy-from/1",
                        source_path,
                        source_digest,
                        max_bytes,
                        &binding,
                    ))
                    .map_err(io::Error::other)?,
                );
                source_binding = Some(binding);
                key
            }
            Mutation::Edit { edits, .. } => {
                text::digest(&serde_json::to_vec(edits).map_err(io::Error::other)?)
            }
            Mutation::Delete { .. } => String::new(),
        };
        let target = self.prepare(path, guard, tool, effect, (step, expected, inputs))?;
        Ok(PreparedMutation {
            target,
            mutation,
            source_binding,
        })
    }
}

impl Prepared {
    fn reopen(&self, directory: bool, mode: OpenAs) -> Result<Guard> {
        let guard = Guard::open(
            &self.files.root,
            &self.files.denied,
            &self.path,
            directory,
            mode,
        )?;
        guard.ensure(&self.binding)?;
        Ok(guard)
    }

    fn directory(&self, guard: &Guard, limit: usize) -> Result<FileResult> {
        let mut entries = self.files.entries(&self.path, guard, &mut 0)?;
        let truncated = entries.len() > limit;
        entries.truncate(limit);
        Ok(FileResult::Directory {
            path: self.path.clone(),
            entries,
            truncated,
        })
    }
}

impl Files {
    fn entries(
        &self,
        folder: &str,
        guard: &Guard,
        count: &mut usize,
    ) -> Result<Vec<DirectoryEntry>> {
        let mut entries = Vec::new();
        for entry in fs::read_dir(&guard.path)? {
            *count += 1;
            if *count > 100_000 {
                return Err(Error::FileLimit);
            }
            let item = entry?;
            let name = item
                .file_name()
                .into_string()
                .map_err(|_| Error::FileScope)?;
            if self.external.is_some() && external::reserved(name.as_ref()) {
                continue;
            }
            let path = if folder == "." {
                name
            } else {
                format!("{folder}/{name}")
            };
            if self.denied.iter().any(|t| item.path().starts_with(&t.path))
                || !(self.scope.readable(&path) || self.scope.visible_directory(&path))
            {
                continue;
            }
            let metadata = item.metadata()?;
            let kind = if metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
                "link"
            } else if metadata.is_dir() {
                "directory"
            } else if metadata.is_file() {
                "file"
            } else {
                "unsupported"
            };
            let visible = if kind == "directory" {
                self.scope.visible_directory(&path)
            } else {
                self.scope.readable(&path)
            };
            if visible {
                entries.push(DirectoryEntry {
                    path,
                    kind,
                    size: metadata.len(),
                });
            }
        }
        entries.sort_unstable_by(|a, b| a.path.cmp(&b.path));
        Ok(entries)
    }
}

impl PreparedRead {
    pub fn action(&self) -> &ProposedAction {
        &self.target.action
    }

    pub fn read(
        self,
        grant: AuthorizedAction,
        live: impl FnOnce() -> io::Result<Authority>,
    ) -> Result<FileResult> {
        grant.check_proposal(self.action())?;
        let directory = matches!(self.read, FileRead::Directory { .. });
        let guard = self.target.reopen(directory, OpenAs::Read)?;
        grant.consume(&live()?, self.action())?;
        match self.read {
            FileRead::Directory { limit } => self.target.directory(&guard, limit),
            FileRead::Text {
                start_line,
                max_lines,
            } => Ok(FileResult::Text(text::page(
                &self.target.path,
                &guard.bytes()?,
                start_line,
                max_lines,
            )?)),
            FileRead::Bytes {
                offset,
                max_bytes,
                expected_digest,
            } => {
                let data = guard.bytes()?;
                let digest = text::digest(&data);
                if expected_digest.is_some_and(|value| value != digest) {
                    return Err(Error::FileConflict);
                }
                if offset > data.len() {
                    return Err(Error::Invalid("The byte offset exceeds the file size."));
                }
                let end = offset.saturating_add(max_bytes).min(data.len());
                Ok(FileResult::Bytes {
                    path: self.target.path,
                    digest,
                    encoding: "base64",
                    offset,
                    bytes: data[offset..end].to_vec(),
                    total_bytes: data.len(),
                    next_offset: (end < data.len()).then_some(end),
                })
            }
        }
    }
}

impl PreparedMutation {
    pub fn action(&self) -> &ProposedAction {
        &self.target.action
    }

    /// Persist immutable before/after images before the first effect. A successful return
    /// still needs its own durable receipt. Missing receipts cannot be inferred from file bytes.
    pub fn apply(
        self,
        grant: AuthorizedAction,
        mut live: impl FnMut() -> io::Result<Authority>,
        register: impl FnOnce(&Change, Option<&[u8]>, Option<&[u8]>) -> io::Result<()>,
    ) -> Result<Change> {
        grant.verify(&live()?, self.action())?;
        let deleting = matches!(self.mutation, Mutation::Delete { .. });
        let mut guard = self.target.reopen(
            false,
            if deleting {
                OpenAs::Delete
            } else {
                OpenAs::Replace
            },
        )?;
        let before = guard.existing().map(|_| guard.bytes()).transpose()?;
        let before_digest = before.as_deref().map(text::digest);
        let expected = match &self.mutation {
            Mutation::Write {
                expected_digest, ..
            }
            | Mutation::Copy {
                expected_digest, ..
            } => expected_digest.as_ref(),
            Mutation::Edit {
                expected_digest, ..
            }
            | Mutation::Delete { expected_digest } => Some(expected_digest),
        };
        if before_digest.as_ref() != expected {
            return Err(Error::FileConflict);
        }
        // Reopen the exact source after admission. Hold its no-write/no-delete
        // handle and parent pins until the destination is atomically published.
        let mut source_guard = None;
        let after = match self.mutation {
            Mutation::Write { content, .. } => Some(content),
            Mutation::Copy {
                source_path,
                source_digest,
                max_bytes,
                ..
            } => {
                let files = &self.target.files;
                let input = Guard::open(
                    &files.root,
                    &files.denied,
                    &source_path,
                    false,
                    OpenAs::Read,
                )?;
                input.ensure(self.source_binding.as_deref().ok_or(Error::FileConflict)?)?;
                let bytes = input.bounded_bytes(max_bytes.min(MAX_FILE_BYTES))?;
                if text::digest(&bytes) != source_digest {
                    return Err(Error::FileConflict);
                }
                grant.verify(&live()?, &self.target.action)?;
                source_guard = Some(input);
                Some(bytes)
            }
            Mutation::Edit { edits, .. } => Some(text::apply(
                before.as_deref().ok_or(Error::FileConflict)?,
                &edits,
            )?),
            Mutation::Delete { .. } => None,
        };
        let unchanged = self.target.files.external.is_some() && before.is_some() && before == after;
        let root = &self.target.files.root.path;
        let stage = guard
            .path
            .with_file_name(format!(".zeek-stage-{}.tmp", uuid::Uuid::new_v4().simple()));
        let plan = Change {
            operation_id: grant.binding().operation_id.clone(),
            action_fingerprint: self.target.action.fingerprint,
            path: if self.target.files.external.is_some() {
                guard.path.to_str().ok_or(Error::FileScope)?.to_owned()
            } else {
                self.target.path.clone()
            },
            before_digest,
            after_digest: after.as_deref().map(text::digest),
            created_parents: guard.parent_changes(root)?,
            staging_path: if after.is_some() && !unchanged {
                let relative = stage.strip_prefix(root).map_err(|_| Error::FileScope)?;
                Some(
                    relative
                        .to_str()
                        .ok_or(Error::FileScope)?
                        .replace('\\', "/"),
                )
            } else {
                None
            },
        };
        register(&plan, before.as_deref(), after.as_deref())?;
        if unchanged {
            // Preserve the verified file identity on an exact repeat. A
            // replacement with identical bytes must still need a new grant.
            grant.consume(&live()?, &self.target.action)?;
            guard.verify_replacement()?;
            return Ok(plan);
        }
        if let Some(bytes) = after {
            grant.verify(&live()?, &self.target.action)?;
            guard.create_parents()?;
            let changed = atomic::write(&guard.path, &stage, &bytes, before.is_some(), || {
                grant.consume(&live()?, &self.target.action)?;
                if let Some(pin) = &source_guard {
                    pin.verify_replacement()?;
                }
                guard.verify_replacement()
            });
            if changed.is_err() && !plan.created_parents.is_empty() {
                return Err(Error::FileRecoveryRequired);
            }
            changed?;
        } else {
            grant.consume(&live()?, &self.target.action)?;
            atomic::remove(guard.existing().ok_or(Error::FileConflict)?)?;
        }
        Ok(plan)
    }
}
