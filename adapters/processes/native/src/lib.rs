//! Typed workspace effects over pre-authorized native adapters.
#![forbid(unsafe_code)]

pub use zeekagent_sandbox::{
    Access, CommandRequest, Error, Execution, LaunchRecord, Result, StopToken, Termination,
    TextEdit, Toolchain,
};
pub use zeekagent_security::{
    Authority, AuthorizedAction, Binding, Decision, FileEffect, FileScope, HardLimit, PathTarget,
    PermissionLevel, ProposedAction, WriteAllowance,
};

#[cfg(windows)]
pub mod git;
#[cfg(windows)]
mod windows;
#[cfg(windows)]
pub use windows::*;
#[cfg(windows)]
pub use zeekagent_sandbox::{
    CaptureSettings, Change, CommandOutput, ContainerOutput, ContainerSeal, ExternalTarget,
    FileRead, FileResult, Files, FrozenInputs, Mutation, PreparedMutation, PreparedRemoval,
    PreparedSnapshot, PublishedFile, Sandbox, ScopedCommand, SearchQuery, SearchResult,
    SnapshotManifest, WorkspaceIdentity,
};
