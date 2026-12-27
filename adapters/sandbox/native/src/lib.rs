//! Workspace process isolation. Trusted adapters pin OS identities before admitting effects.
#![deny(unsafe_op_in_unsafe_fn)]

use std::io;
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use serde::{Deserialize, Serialize};
use thiserror::Error;
use zeekagent_security::Denial;

mod reservation;
mod text;
pub use reservation::RuntimeReservation;
#[cfg(windows)]
pub use reservation::register_runtime;
pub use text::{MAX_FILE_BYTES, TextEdit, TextPage};

#[cfg(windows)]
mod windows;
#[cfg(windows)]
pub use windows::{
    AuthorizedService, BrowserService, CaptureSettings, Change, CommandOutput, ContainerOutput,
    ContainerSeal, ContentHit, DirectoryEntry, DirectoryPin, ExternalTarget, FileRead, FileResult,
    Files, FrozenInputs, ManifestEntry, Mutation, PreparedCommand, PreparedMutation,
    PreparedPreview, PreparedRead, PreparedRemoval, PreparedSearch, PreparedSnapshot,
    PreparedStdio, PreviewResult, PublishedFile, RetiredCandidate, Sandbox, ScopedCommand,
    SearchQuery, SearchResult, SnapshotManifest, StdioSession, Workspace, WorkspaceIdentity,
    capture_git_package, git, remove_cutover_guard, remove_runtime_reservation,
};

/// Registered by the trusted host. An executable alone gives no read access to sibling files.
pub struct Toolchain {
    pub name: String,
    pub executable: PathBuf,
    pub installation: Option<PathBuf>,
}

#[derive(Clone, Copy, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Access {
    ReadOnly,
    WorkspaceWrite,
}

/// No arbitrary environment, network, raw policy fields or caller-supplied executable paths.
pub struct CommandRequest {
    pub program: String,
    pub arguments: Vec<String>,
    pub cwd: PathBuf,
    pub access: Access,
    pub timeout: Duration,
    pub output_limit: usize,
}

#[derive(Clone, Default)]
pub struct StopToken(Arc<AtomicBool>);

impl StopToken {
    pub fn cancel(&self) {
        self.0.store(true, Ordering::Release);
    }

    pub fn is_cancelled(&self) -> bool {
        self.0.load(Ordering::Acquire)
    }
}

#[derive(Clone, Debug, Eq, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ProcessIdentity {
    pub pid: u32,
    /// Windows creation FILETIME in 100 ns units. A PID alone is not evidence of ownership.
    pub created_at_ticks: u64,
}

#[derive(Clone, Debug, Eq, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct LaunchRecord {
    pub workspace_id: String,
    pub session_id: String,
    pub run_id: String,
    pub operation_id: String,
    pub database_generation: u64,
    pub run_generation: u64,
    pub permission_revision: u64,
    pub action_fingerprint: [u8; 32],
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub input_digest: Option<String>,
    pub process: ProcessIdentity,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Termination {
    Completed,
    Cancelled,
    Timeout,
    OutputLimit,
}

#[derive(Clone, Debug, Eq, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ExecutionReceipt {
    pub launch: LaunchRecord,
    pub termination: Termination,
    pub exit_code: u32,
    /// Includes the broker, workspace command and any descendants.
    pub owned_processes: u32,
}

impl ExecutionReceipt {
    pub fn success(&self) -> bool {
        self.termination == Termination::Completed && self.exit_code == 0
    }
}

impl LaunchRecord {
    /// Call only with a receipt read from the trusted journal. A missing or mismatched receipt
    /// requires reconciliation, even when no live process is visible. Never relaunch on that basis.
    pub fn reconcile<'a>(
        &self,
        receipt: Option<&'a ExecutionReceipt>,
    ) -> Result<&'a ExecutionReceipt> {
        match receipt {
            Some(found) if &found.launch == self && found.owned_processes != 0 => Ok(found),
            _ => Err(Error::Unknown(self.process.clone())),
        }
    }
}

/// Stream contents stay separate from the durable receipt.
#[derive(Debug)]
pub struct Execution {
    pub receipt: ExecutionReceipt,
    pub stdout: Vec<u8>,
    pub stderr: Vec<u8>,
    /// Completed native Python children of a verified read-only unittest
    /// runner. Only the relative script and stderr byte interval survive.
    pub launches: Vec<(String, usize, usize)>,
    /// Verified test-worker file and completed direct application child.
    /// Both paths are relative to the same frozen, read-only snapshot.
    pub node_launches: Vec<(String, String)>,
}

#[derive(Debug, Error)]
pub enum Error {
    #[error("{0}")]
    Invalid(&'static str),
    #[error("The required process isolation backend is unavailable.")]
    Unsupported,
    #[error("The tool was stopped before execution.")]
    Cancelled,
    #[error("The requested target is outside the admitted file scope.")]
    FileScope,
    #[error("The file or a parent directory differs from the approved version.")]
    FileConflict,
    #[error("Edit {index} matched {matches} locations.")]
    EditConflict { index: usize, matches: usize },
    #[error("The file or result exceeds the permitted limit.")]
    FileLimit,
    #[error("The operation may have changed files and requires reconciliation.")]
    FileRecoveryRequired,
    #[error("Authorization rejected: {0}")]
    Denied(#[from] Denial),
    #[error("The operation outcome is unknown and requires reconciliation for {0:?}.")]
    Unknown(ProcessIdentity),
    #[error("Unable to prepare the isolated operation: {0}")]
    Preparation(#[from] io::Error),
}

pub type Result<T> = std::result::Result<T, Error>;
