//! Trusted action decisions. Neither raw model arguments nor persisted JSON are execution grants.
#![forbid(unsafe_code)]

use std::collections::BTreeSet;
use std::time::SystemTime;

use serde::{Deserialize, Serialize};
use thiserror::Error;

mod scope;
pub use scope::{FileEffect, FileScope, PathTarget, WriteAllowance};

#[derive(Clone, Copy, Debug, Deserialize, Eq, Ord, PartialEq, PartialOrd, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum PermissionLevel {
    WorkspaceReadonly,
    WorkspaceFull,
    Full,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct HardLimit {
    pub source: String,
    pub permission: PermissionLevel,
    /// Canonical tool names, after resolving aliases. An empty set excludes every tool.
    pub allowed_tools: Option<BTreeSet<String>>,
}

/// Produced by the trusted executor from resolved targets, never from the model's claims.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Targets {
    None,
    AllInside,
    IncludesExternal,
    /// The Git adapter pinned a configured HTTPS origin and excluded local paths.
    GitOrigin,
}

/// Read-only execution requires an enforcing adapter, not a classification of shell text.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Effect {
    FileRead,
    FileWrite,
    FileDelete,
    Network {
        read_only: bool,
        target_authorized: bool,
    },
    Shell {
        read_only: bool,
    },
    /// Native process container, without host network or external writes.
    WorkspaceCommand {
        read_only: bool,
    },
    /// A materialized Linux input tree. Any egress is approved per destination.
    ContainerCommand,
    Git {
        read_only: bool,
        explicit_instruction: bool,
    },
    /// A mutation proposed by a model. Only a decision on this exact
    /// operation may supply the required explicit instruction.
    GitProposal,
    Mcp {
        read_only: bool,
        target_authorized: bool,
    },
    Configuration,
    System {
        read_only: bool,
    },
}

impl Effect {
    fn read_only(self) -> bool {
        match self {
            Self::FileRead => true,
            Self::FileWrite
            | Self::FileDelete
            | Self::Configuration
            | Self::GitProposal
            | Self::ContainerCommand => false,
            Self::Network { read_only, .. }
            | Self::Shell { read_only }
            | Self::WorkspaceCommand { read_only }
            | Self::Git { read_only, .. }
            | Self::Mcp { read_only, .. }
            | Self::System { read_only } => read_only,
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ProposedAction {
    pub workspace_id: String,
    pub tool: String,
    pub effect: Effect,
    pub targets: Targets,
    pub high_risk: bool,
    /// Digest of versioned canonical inputs including resource identities and resolved parameters.
    pub fingerprint: [u8; 32],
}

/// All identifiers come from the service's current durable operation and active lease.
#[derive(Clone, Eq, PartialEq)]
pub struct Binding {
    pub workspace_id: String,
    pub session_id: String,
    pub run_id: String,
    pub operation_id: String,
    pub database_generation: u64,
    pub run_generation: u64,
    pub permission_revision: u64,
    pub lease_token: String,
}

impl Binding {
    fn valid(&self) -> bool {
        [
            &self.workspace_id,
            &self.session_id,
            &self.run_id,
            &self.operation_id,
            &self.lease_token,
        ]
        .iter()
        .all(|s| !s.trim().is_empty())
    }
}

#[derive(Clone, Eq, PartialEq)]
pub struct Authority {
    pub binding: Binding,
    pub expires_at: SystemTime,
    pub automatic: PermissionLevel,
    /// Include frozen run ceilings and all current service, parent and tool restrictions.
    pub limits: Vec<HardLimit>,
}

#[derive(Clone, Debug, Eq, PartialEq, Error)]
pub enum Denial {
    #[error("The operation, lease or workspace binding is invalid.")]
    Unbound,
    #[error("The target is not concrete.")]
    MissingTarget,
    #[error("The current authority has expired.")]
    Expired,
    #[error("The resolved request or its authority changed.")]
    Changed,
    #[error("This action exceeds the limit from {0}.")]
    HardLimit(String),
    #[error("Git mutation requires an explicit user instruction.")]
    GitInstructionRequired,
}

/// This value cannot be cloned or deserialized. Consume it at the last effect boundary.
pub struct AuthorizedAction {
    issued: Box<Authority>,
    action: ProposedAction,
}

pub struct Challenge(AuthorizedAction);

#[must_use]
pub enum Decision {
    Allow(AuthorizedAction),
    Ask(Challenge),
    Deny(Denial),
}

impl Challenge {
    pub fn high_risk(&self) -> bool {
        self.0.action.high_risk
    }

    /// Only the trusted approval handler can supply an accepted operation and its exact digest.
    /// The caller consumes the persisted approval in the same transaction as operation admission.
    pub fn approve_once(
        self,
        confirmed: &Binding,
        digest: [u8; 32],
    ) -> Result<AuthorizedAction, Denial> {
        if self.0.issued.binding != *confirmed || self.0.action.fingerprint != digest {
            return Err(Denial::Changed);
        }
        Ok(self.0)
    }
}

impl AuthorizedAction {
    pub fn binding(&self) -> &Binding {
        &self.issued.binding
    }

    /// Reject substitution before registering a suspended executor. This check alone
    /// does not admit an effect and must not replace consuming the grant.
    pub fn check_proposal(&self, resolved: &ProposedAction) -> Result<(), Denial> {
        if self.action != *resolved {
            return Err(Denial::Changed);
        }
        if self.issued.expires_at <= SystemTime::now() {
            return Err(Denial::Expired);
        }
        Ok(())
    }

    /// Recheck both the originally approved lifetime and the live lease. Renewal of a lease
    /// extends no existing grant. Use this before preparing a private before-image.
    pub fn verify(&self, current: &Authority, resolved: &ProposedAction) -> Result<(), Denial> {
        self.check_proposal(resolved)?;
        if current.expires_at <= SystemTime::now() {
            return Err(Denial::Expired);
        }
        if self.issued.binding != current.binding
            || self.issued.automatic != current.automatic
            || self.issued.limits != current.limits
        {
            return Err(Denial::Changed);
        }
        current.check_limits(resolved)
    }

    /// Consume once at the last execution boundary, even after durable registration.
    pub fn consume(self, current: &Authority, resolved: &ProposedAction) -> Result<(), Denial> {
        self.verify(current, resolved)
    }
}

impl Authority {
    fn check_limits(&self, action: &ProposedAction) -> Result<(), Denial> {
        if !self.binding.valid()
            || self.binding.workspace_id != action.workspace_id
            || action.tool.trim().is_empty()
        {
            return Err(Denial::Unbound);
        }
        if action.targets == Targets::GitOrigin
            && !matches!(
                action.effect,
                Effect::GitProposal
                    | Effect::Git {
                        read_only: false,
                        ..
                    }
            )
        {
            return Err(Denial::MissingTarget);
        }
        if matches!(
            action.effect,
            Effect::WorkspaceCommand { .. } | Effect::ContainerCommand
        ) && action.targets != Targets::AllInside
        {
            return Err(Denial::MissingTarget);
        }
        if action.targets == Targets::None
            && matches!(
                action.effect,
                Effect::FileRead | Effect::FileWrite | Effect::FileDelete | Effect::GitProposal
            )
        {
            return Err(Denial::MissingTarget);
        }
        // A read-only session is itself a hard ceiling, including when there are no child limits.
        if self.automatic == PermissionLevel::WorkspaceReadonly
            && (!action.effect.read_only() || action.targets == Targets::IncludesExternal)
        {
            return Err(Denial::HardLimit("session".into()));
        }
        for bound in &self.limits {
            if bound
                .allowed_tools
                .as_ref()
                .is_some_and(|tools| !tools.contains(&action.tool))
                || (bound.permission != PermissionLevel::Full
                    && action.targets == Targets::IncludesExternal)
                || (bound.permission == PermissionLevel::WorkspaceReadonly
                    && !action.effect.read_only())
            {
                return Err(Denial::HardLimit(bound.source.clone()));
            }
        }
        if matches!(
            action.effect,
            Effect::Git {
                read_only: false,
                explicit_instruction: false
            }
        ) {
            return Err(Denial::GitInstructionRequired);
        }
        Ok(())
    }

    pub fn decide(&self, proposed: &ProposedAction) -> Decision {
        if self.expires_at <= SystemTime::now() {
            return Decision::Deny(Denial::Expired);
        }
        if let Err(reason) = self.check_limits(proposed) {
            return Decision::Deny(reason);
        }
        let grant = AuthorizedAction {
            issued: Box::new(self.clone()),
            action: proposed.clone(),
        };
        let inside = proposed.targets == Targets::AllInside;
        let full = self.automatic == PermissionLevel::Full;
        let automatic = match proposed.effect {
            // D47 allows workspace file content without an extra high-risk prompt.
            Effect::FileRead | Effect::FileWrite | Effect::FileDelete
                if inside && self.automatic >= PermissionLevel::WorkspaceFull =>
            {
                true
            }
            _ if proposed.high_risk => false,
            Effect::WorkspaceCommand { .. } | Effect::ContainerCommand => true,
            Effect::Configuration | Effect::GitProposal => false,
            Effect::Network {
                target_authorized, ..
            }
            | Effect::Mcp {
                target_authorized, ..
            } => target_authorized,
            _ => full || (inside && proposed.effect.read_only()),
        };
        if automatic {
            Decision::Allow(grant)
        } else {
            Decision::Ask(Challenge(grant))
        }
    }
}
