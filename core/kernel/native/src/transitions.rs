use serde::{Deserialize, Serialize};

/// Wire spellings are part of the public Run contract.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Queued,
    Running,
    WaitingApproval,
    WaitingInput,
    Paused,
    Cancelling,
    Cancelled,
    Failed,
    Succeeded,
    RecoveryRequired,
}

impl Status {
    pub fn terminal(self) -> bool {
        matches!(self, Self::Cancelled | Self::Failed | Self::Succeeded)
    }
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Queued => "queued",
            Self::Running => "running",
            Self::WaitingApproval => "waiting_approval",
            Self::WaitingInput => "waiting_input",
            Self::Paused => "paused",
            Self::Cancelling => "cancelling",
            Self::Cancelled => "cancelled",
            Self::Failed => "failed",
            Self::Succeeded => "succeeded",
            Self::RecoveryRequired => "recovery_required",
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, thiserror::Error)]
pub enum Rejected {
    #[error("The requested run transition is invalid.")]
    InvalidTransition,
    #[error("A previous operation needs reconciliation.")]
    UnknownEffect,
    #[error("An operation or a process is still active.")]
    ActiveEffect,
    #[error("The run has a pending decision or input.")]
    PendingDecision,
    #[error("A delegated task has not yet settled.")]
    ActiveChild,
    #[error("A continuation requires a current, verified checkpoint.")]
    InvalidContinuation,
    #[error("The worker does not own this run.")]
    LostWorker,
    #[error("The current verification policy requires a recorded decision.")]
    VerificationRequired,
    #[error("Missing or invalid action details.")]
    InvalidAction,
}

/// Validate state changes separately from same-state journal events.
/// Only a dedicated, separately audited recovery procedure can revisit a
/// terminal record. Ordinary commands never resurrect a completed worker.
pub fn validate(from: Status, to: Status) -> Result<(), Rejected> {
    use Status::*;
    let allowed = match from {
        Queued => matches!(to, Running | Cancelling),
        Running => matches!(
            to,
            WaitingApproval
                | WaitingInput
                | Paused
                | Cancelling
                | Succeeded
                | Failed
                | RecoveryRequired
        ),
        WaitingApproval | WaitingInput | Paused => {
            matches!(to, Running | Cancelling | RecoveryRequired)
        }
        Cancelling => matches!(to, Cancelled | RecoveryRequired),
        RecoveryRequired => matches!(
            to,
            Running | Paused | WaitingInput | WaitingApproval | Cancelling
        ),
        Cancelled | Failed | Succeeded => false,
    };
    allowed.then_some(()).ok_or(Rejected::InvalidTransition)
}
