use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use thiserror::Error;

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Error)]
pub enum Error {
    #[error("An acceptance plan must identify its scope, immutable requirements and check policy.")]
    Plan,
    #[error("A verification record is missing, duplicated or has inconsistent ownership.")]
    Record,
    #[error("The proposed verification report does not meet its contract.")]
    Report,
    #[error("A correction may change unavailable citations only, never observations or outcomes.")]
    Patch,
    #[error("The quote cannot be resolved uniquely in the observed pages.")]
    Citation,
    #[error("The current receipt and report version does not authorize this export.")]
    Version,
    #[error("The bounded verification input exceeds its supported size.")]
    Limit,
}

pub fn bytes_digest(bytes: &[u8]) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(bytes)))
}

pub fn digest(value: &Value) -> String {
    let mut canonical = value.clone();
    canonical.sort_all_objects();
    bytes_digest(&serde_json::to_vec(&canonical).expect("serializing a JSON value"))
}

pub(crate) fn token(value: &str) -> bool {
    !value.trim().is_empty() && value.chars().count() <= 256 && !value.chars().any(char::is_control)
}

pub(crate) fn hex_id(value: &str, prefix: &str) -> bool {
    value.strip_prefix(prefix).is_some_and(|text| {
        text.len() == 64
            && text
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    })
}

pub(crate) fn path(value: &str) -> bool {
    value.chars().count() <= 4096
        && !value.contains(['\\', ':', '*', '?', '"', '<', '>', '|'])
        && !value.chars().any(char::is_control)
        && value.split('/').all(|part| {
            !part.is_empty() && !part.ends_with([' ', '.']) && !part.eq_ignore_ascii_case(".git")
        })
}

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct RunScope {
    pub workspace_id: String,
    pub session_id: String,
    pub working_copy_id: String,
    pub run_id: String,
    pub generation: u64,
    pub development_id: Option<String>,
    pub permission_revision: u64,
    pub policy_revision: u64,
}

impl RunScope {
    pub(crate) fn valid(&self) -> bool {
        [
            &self.workspace_id,
            &self.session_id,
            &self.working_copy_id,
            &self.run_id,
        ]
        .iter()
        .all(|s| token(s))
            && self.development_id.as_deref().is_none_or(token)
            && self.generation > 0
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    Developer,
    Reviewer,
    FinalReviewer,
}

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Actor {
    pub actor_id: String,
    pub invocation_id: String,
    pub role: Role,
    pub read_only: bool,
}

impl Actor {
    pub(crate) fn valid(&self) -> bool {
        token(&self.actor_id) && token(&self.invocation_id)
    }

    pub fn independent_of(&self, developer: &Self) -> bool {
        self.valid()
            && self.role != Role::Developer
            && self.read_only
            && self.actor_id != developer.actor_id
            && self.invocation_id != developer.invocation_id
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct FileVersion {
    pub digest: String,
    pub byte_length: u64,
    pub executable: bool,
}

impl FileVersion {
    pub fn new(data: &[u8], executable: bool) -> Self {
        Self {
            digest: bytes_digest(data),
            byte_length: data.len() as u64,
            executable,
        }
    }

    pub(crate) fn matches(&self, bytes: &[u8]) -> bool {
        bytes.len() as u64 == self.byte_length && bytes_digest(bytes) == self.digest
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Manifest {
    pub files: BTreeMap<String, FileVersion>,
    #[serde(default)]
    pub directories: BTreeSet<String>,
}

pub(crate) fn covers(target: &str, key: &str) -> bool {
    target == "."
        || target == key
        || key
            .strip_prefix(target)
            .is_some_and(|tail| tail.starts_with('/'))
}

impl Manifest {
    /// Wire-compatible FileManifest digest. Directory and file names are sorted separately.
    pub fn digest(&self) -> String {
        let files:Vec<_>=self.files.iter().map(|(path,file)|json!({
            "path":path,"digest":file.digest,"byte_length":file.byte_length,"executable":file.executable
        })).collect();
        digest(&json!({"schema_version":1,"directories":self.directories,"files":files}))
    }

    pub fn contains(&self, key: &str) -> bool {
        self.files.contains_key(key) || self.directories.contains(key)
    }

    pub fn project(&self, inputs: &[String]) -> Option<Self> {
        if inputs.is_empty()
            || inputs.iter().collect::<BTreeSet<_>>().len() != inputs.len()
            || inputs.iter().any(|p| p != "." && !self.contains(p))
        {
            return None;
        }
        let mut output = Self::default();
        for (key, version) in &self.files {
            if inputs.iter().any(|p| covers(p, key)) {
                output.files.insert(key.clone(), version.clone());
            }
        }
        for name in &self.directories {
            if inputs
                .iter()
                .any(|requested| covers(requested, name) || covers(name, requested))
            {
                output.directories.insert(name.clone());
            }
        }
        Some(output)
    }

    pub(crate) fn valid(&self) -> bool {
        self.files.len() <= 100_000
            && self.directories.len() <= 100_000
            && self
                .files
                .iter()
                .all(|(key, file)| path(key) && hex_id(&file.digest, "sha256:"))
            && self
                .directories
                .iter()
                .all(|d| path(d) && !self.files.contains_key(d))
            && self.files.keys().chain(self.directories.iter()).all(|p| {
                p.rsplit_once('/')
                    .is_none_or(|(parent, _)| self.directories.contains(parent))
            })
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Snapshot {
    pub snapshot_id: String,
    pub manifest: Manifest,
    pub capture_digest: String,
    pub policy_digest: String,
    pub environment_digest: String,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Strategy {
    Standard,
    Goal,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Behavior,
    /// Internal checks derived from a rendered deliverable and its assigned text.
    Rendered,
    Keyboard,
    Touch,
    Navigation,
    Editing,
    Transaction,
    DataSemantics,
    BackupRestore,
    Appearance,
    Documentation,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq, Default)]
#[serde(rename_all = "snake_case")]
pub enum Viewport {
    #[default]
    Any,
    Desktop,
    Narrow,
}

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Criterion {
    pub id: String,
    pub requirement: String,
    pub kind: Kind,
    #[serde(default)]
    pub viewport: Viewport,
    #[serde(default)]
    pub persistent: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Coverage {
    pub id: String,
    pub requirement: String,
    #[serde(default)]
    pub browser_required: bool,
    #[serde(default)]
    pub inspection_allowed: bool,
}

/// Offsets are Unicode character offsets in one original input, never UTF-16 offsets.
#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Passage {
    pub input_id: String,
    pub start: usize,
    pub end: usize,
    pub text: String,
    pub work_item_id: Option<String>,
    pub owner: String,
    pub requires_execution: bool,
}

impl Passage {
    pub fn criterion_id(&self) -> String {
        let mut data = json!([self.input_id, self.start, self.end, self.text]);
        if let Some(work) = &self.work_item_id {
            data.as_array_mut().unwrap().push(json!(work));
        }
        format!("criterion:{}", &digest(&data)[7..])
    }

    pub(crate) fn valid(&self, inputs: &BTreeMap<String, String>, owner: &str) -> bool {
        self.owner == owner
            && self.start < self.end
            && self.end - self.start == self.text.chars().count()
            && token(&self.input_id)
            && self.work_item_id.as_deref().is_none_or(token)
            && self.text.chars().any(char::is_alphanumeric)
            && inputs.get(&self.input_id).is_some_and(|s| {
                s.chars()
                    .skip(self.start)
                    .take(self.end - self.start)
                    .eq(self.text.chars())
            })
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    pub scope: RunScope,
    pub developer: Actor,
    pub observer: Actor,
    pub owner: String,
    pub strategy: Strategy,
    pub requires_independent: bool,
    pub requires_process: bool,
    pub isolated: bool,
    pub automatic: bool,
    pub max_repairs: u8,
    pub snapshot: Snapshot,
    pub readable: BTreeSet<String>,
    #[serde(default)]
    pub changed_paths: BTreeSet<String>,
    /// Digests before the first accepted change in this run. Absent
    /// entries are new files. These are service inputs, never proposals.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub previous_versions: BTreeMap<String, String>,
    #[serde(default)]
    pub original: BTreeMap<String, String>,
    #[serde(default)]
    pub passages: Vec<Passage>,
    #[serde(default)]
    pub criteria: Vec<Criterion>,
    #[serde(default)]
    pub coverage: Vec<Coverage>,
    pub cli_entry: Option<String>,
    /// Original obligations that require another saved change after restoring.
    #[serde(default)]
    pub post_recovery_write: BTreeSet<String>,
}

impl Plan {
    pub fn independent_required(&self) -> bool {
        self.strategy == Strategy::Goal || self.requires_independent || self.high_risk_changes()
    }

    pub fn validate(&self) -> Result<()> {
        let snap = &self.snapshot;
        if !self.scope.valid()
            || !self.developer.valid()
            || !self.observer.valid()
            || !token(&self.owner)
            || self.developer.role != Role::Developer
            || !token(&snap.snapshot_id)
            || !snap.manifest.valid()
            || [
                &snap.capture_digest,
                &snap.policy_digest,
                &snap.environment_digest,
            ]
            .iter()
            .any(|v| !hex_id(v, "sha256:"))
            || self.max_repairs > 3
            || self.passages.len() > 256
            || self.criteria.len() > 40
            || self.coverage.len() > 12
            || self.changed_paths.iter().any(|p| !path(p))
            || self
                .previous_versions
                .iter()
                .any(|(p, v)| !self.changed_paths.contains(p) || !hex_id(v, "sha256:"))
            || self.readable.iter().any(|p| !path(p))
            || self
                .cli_entry
                .as_ref()
                .is_some_and(|entry| !path(entry) || !crate::suite_language(entry))
        {
            return Err(Error::Plan);
        }
        let mut seen = BTreeSet::new();
        if self.passages.iter().any(|source| {
            !source.valid(&self.original, &self.owner) || !seen.insert(source.criterion_id())
        }) {
            return Err(Error::Plan);
        }
        seen.clear();
        if self.criteria.iter().any(|c| {
            !hex_id(&c.id, "criterion:")
                || !seen.insert(c.id.clone())
                || c.requirement.trim().is_empty()
                || c.requirement.chars().count() > 2048
        }) {
            return Err(Error::Plan);
        }
        if !self.post_recovery_write.is_subset(&seen)
            || self.coverage.iter().any(|c| {
                !seen.insert(c.id.clone())
                    || c.requirement.trim().is_empty()
                    || !matches!(
                        c.id.as_str(),
                        "input_types"
                            | "entity_identity"
                            | "relationship_integrity"
                            | "accepted_transition"
                            | "failure_recovery"
                            | "saved_backup_recovery"
                            | "independent_composition"
                    )
            })
        {
            return Err(Error::Plan);
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReadReceipt {
    pub operation_id: String,
    pub scope: RunScope,
    pub actor: Actor,
    pub snapshot_id: String,
    pub capture_digest: String,
    pub path: String,
    pub digest: String,
    pub start_line: usize,
    pub text: String,
    pub paired_success: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProcessReceipt {
    pub scope: RunScope,
    pub actor: Actor,
    pub operation_id: String,
    pub process_id: String,
    pub sequence: u64,
    pub command_digest: String,
    pub arguments: Value,
    pub before_snapshot_id: String,
    pub after_snapshot_id: String,
    pub input_paths: Vec<String>,
    pub input_digest: String,
    pub capture_digest: String,
    pub policy_digest: String,
    pub environment_digest: String,
    pub completed: bool,
    pub exit_code: Option<i32>,
    pub elapsed_ms: Option<u64>,
    pub reconciled: bool,
    pub output: ExecutionOutput,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "backend", rename_all = "snake_case", deny_unknown_fields)]
pub enum ExecutionOutput {
    Command {
        stderr: String,
        stderr_digest: String,
        stdout: String,
        stdout_digest: String,
        complete: bool,
        #[serde(default)]
        launch_refs: BTreeSet<String>,
    },
    Browser {
        report: Value,
        report_digest: String,
        #[serde(default)]
        artifact_digests: BTreeMap<String, String>,
    },
}

impl ProcessReceipt {
    /// Bind the native receipt to all execution parameters independently of
    /// the output bytes. Legacy adapters must validate their old digest first.
    pub fn action_digest(&self) -> String {
        digest(&json!([
            "verification-action/1",
            self.command_digest,
            self.operation_id,
            self.process_id,
            self.scope,
            self.actor,
            self.arguments,
            self.input_paths,
            self.input_digest,
            self.capture_digest,
            self.policy_digest,
            self.environment_digest
        ]))
    }

    pub fn successful(&self) -> bool {
        self.completed && self.exit_code == Some(0) && !self.reconciled
    }
}

/// Built by the journal adapter from trusted records. It is never parsed from
/// the model submission. Authorized and reusable IDs are determined separately.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Facts {
    pub authorized: BTreeSet<String>,
    /// Committed operation fingerprints, independent of the proposed report.
    #[serde(default)]
    pub action_digests: BTreeMap<String, String>,
    /// A closed view can have a different capture configuration than the full
    /// verification snapshot. Only server-resolved expected digests belong here.
    #[serde(default)]
    pub current_views: BTreeMap<String, String>,
    #[serde(default)]
    pub reusable: BTreeSet<String>,
    #[serde(default)]
    pub reads: Vec<ReadReceipt>,
    #[serde(default)]
    pub processes: Vec<ProcessReceipt>,
    #[serde(default)]
    pub sources: BTreeMap<String, String>,
    #[serde(default)]
    pub unresolved_failures: BTreeSet<String>,
}
