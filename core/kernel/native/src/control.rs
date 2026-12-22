//! Every branch is deterministic. The owner obtains all facts in its write
//! transaction, applies the decision there and publishes after commit.
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::{Rejected, Status, validate};

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Phase {
    Context,
    Intent,
    Execute,
    Verify,
    Fix,
    Response,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PhaseState {
    Started,
    Completed,
    Skipped,
    Failed,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Outcome {
    Succeeded,
    Failed,
    Cancelled,
    RecoveryRequired,
}

/// Internal worker actions. These values are deliberately not accepted as
/// wire types. A user or model cannot manufacture a completion receipt.
#[derive(Clone, Debug, PartialEq)]
pub enum Action {
    Phase {
        phase: Phase,
        iteration: u32,
        status: PhaseState,
        details: Value,
        reason: Option<String>,
    },
    Ask {
        prompt: String,
        input_schema: Value,
        reason: String,
    },
    WaitApproval {
        approval_ids: Vec<String>,
    },
    WaitChildren,
    Pause {
        reason: String,
    },
    RejectInput {
        input_id: String,
        reason: String,
    },
    Finish {
        outcome: Outcome,
        reason: Option<String>,
    },
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum EffectState {
    Clear,
    Active,
    Unknown,
}

impl EffectState {
    fn settled(self) -> Result<(), Rejected> {
        match self {
            Self::Clear => Ok(()),
            Self::Active => Err(Rejected::ActiveEffect),
            Self::Unknown => Err(Rejected::UnknownEffect),
        }
    }
}

/// Facts are assembled from the live rows, never from execution arguments.
/// The run owns a session slot while suspended, but gives up the CPU slot.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Facts {
    pub status: Status,
    pub owns_session: bool,
    pub owns_worker: bool,
    pub awaiting_children: bool,
    pub active_children: bool,
    pub pending_input: bool,
    pub pending_question: bool,
    pub pending_approval: bool,
    pub effects: EffectState,
    pub verified_continuation: bool,
    pub verification_pending: bool,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Transition<'a> {
    Claim,
    Resume,
    YieldAssignment,
    AcceptAssignment,
    RequestCancel,
    SettleCancellation,
    AcceptInput { answer: bool },
    ApplyInputs,
    Interrupt,
    Worker(&'a Action),
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Decision {
    pub status: Status,
    pub owns_session: bool,
    pub owns_worker: bool,
    pub awaiting_children: bool,
}

impl Facts {
    fn worker_ready(self) -> Result<(), Rejected> {
        if !self.owns_session || !self.owns_worker || self.awaiting_children {
            return Err(Rejected::LostWorker);
        }
        if self.status != Status::Running {
            return Err(Rejected::InvalidTransition);
        }
        Ok(())
    }

    fn can_terminalize(self) -> Result<(), Rejected> {
        self.effects.settled()?;
        if self.active_children {
            return Err(Rejected::ActiveChild);
        }
        Ok(())
    }

    fn worker_target(self, action: &Action) -> Result<Status, Rejected> {
        use Status::*;
        if !self.owns_session || !self.owns_worker || self.awaiting_children {
            return Err(Rejected::LostWorker);
        }
        if let Action::Finish {
            outcome: Outcome::RecoveryRequired,
            ..
        } = action
        {
            validate(self.status, RecoveryRequired)?;
            return Ok(RecoveryRequired);
        }
        if let Action::Finish {
            outcome: Outcome::Cancelled,
            ..
        } = action
        {
            validate(self.status, Cancelled)?;
            self.can_terminalize()?;
            return Ok(Cancelled);
        }
        self.worker_ready()?;
        match action {
            Action::Phase { details, .. } if details.is_object() => Ok(Running),
            Action::RejectInput { input_id, reason }
                if self.pending_input && !input_id.is_empty() && !reason.trim().is_empty() =>
            {
                Ok(Running)
            }
            Action::WaitChildren if self.active_children => {
                self.effects.settled()?;
                Ok(Running)
            }
            Action::WaitApproval { approval_ids }
                if self.pending_approval
                    && !approval_ids.is_empty()
                    && approval_ids.iter().all(|id| !id.trim().is_empty()) =>
            {
                self.effects.settled()?;
                Ok(WaitingApproval)
            }
            Action::Ask {
                prompt,
                input_schema,
                reason,
            } if !prompt.trim().is_empty()
                && input_schema.is_object()
                && !reason.trim().is_empty() =>
            {
                self.effects.settled()?;
                if self.pending_question || self.pending_approval {
                    return Err(Rejected::PendingDecision);
                }
                Ok(WaitingInput)
            }
            Action::Pause { reason } if !reason.trim().is_empty() => {
                self.effects.settled()?;
                Ok(Paused)
            }
            Action::Finish {
                outcome: Outcome::Succeeded,
                ..
            } => {
                self.can_terminalize()?;
                if self.pending_input || self.pending_question || self.pending_approval {
                    return Err(Rejected::PendingDecision);
                }
                if self.verification_pending {
                    return Err(Rejected::VerificationRequired);
                }
                Ok(Succeeded)
            }
            Action::Finish {
                outcome: Outcome::Failed,
                ..
            } => {
                self.can_terminalize()?;
                Ok(Failed)
            }
            _ => Err(Rejected::InvalidAction),
        }
    }
}

pub fn decide(facts: Facts, event: Transition<'_>) -> Result<Decision, Rejected> {
    use Status::*;
    let mut plan = Decision {
        status: facts.status,
        owns_session: facts.owns_session,
        owns_worker: facts.owns_worker,
        awaiting_children: facts.awaiting_children,
    };
    match event {
        Transition::Claim => {
            if facts.status != Queued
                || facts.owns_session
                || facts.owns_worker
                || facts.awaiting_children
            {
                return Err(Rejected::InvalidTransition);
            }
            facts.effects.settled()?;
            plan.status = Running;
            plan.owns_worker = true;
            plan.owns_session = true;
        }
        Transition::YieldAssignment => {
            facts.worker_ready()?;
            facts.can_terminalize()?;
            if facts.pending_input || facts.pending_approval || facts.pending_question {
                return Err(Rejected::PendingDecision);
            }
            plan.owns_worker = false;
        }
        Transition::AcceptAssignment => {
            if !facts.verified_continuation
                || facts.status != Running
                || facts.owns_worker
                || !facts.owns_session
                || facts.awaiting_children
            {
                return Err(Rejected::InvalidContinuation);
            }
            facts.can_terminalize()?;
            if facts.pending_approval || facts.pending_question {
                return Err(Rejected::PendingDecision);
            }
            plan.owns_worker = true;
        }
        Transition::Resume => {
            if !facts.verified_continuation
                || facts.owns_worker
                || !facts.owns_session
                || !matches!(
                    facts.status,
                    WaitingInput | WaitingApproval | Paused | RecoveryRequired
                ) && !(facts.status == Running && facts.awaiting_children)
            {
                return Err(Rejected::InvalidContinuation);
            }
            facts.effects.settled()?;
            if facts.pending_approval || facts.pending_question {
                return Err(Rejected::PendingDecision);
            }
            if facts.active_children {
                return Err(Rejected::ActiveChild);
            }
            plan.status = Running;
            plan.owns_worker = true;
            plan.awaiting_children = false;
        }
        Transition::RequestCancel => {
            if !facts.status.terminal() {
                plan.status = Cancelling;
                plan.awaiting_children = false;
            }
        }
        Transition::SettleCancellation => {
            if facts.status != Cancelling || facts.owns_worker {
                return Err(Rejected::InvalidTransition);
            }
            facts.can_terminalize()?;
            plan.status = Cancelled;
        }
        Transition::AcceptInput { answer } => {
            if !matches!(
                facts.status,
                Running | Paused | WaitingInput | WaitingApproval
            ) {
                return Err(Rejected::InvalidTransition);
            }
            if answer && !facts.pending_question {
                return Err(Rejected::PendingDecision);
            }
        }
        Transition::ApplyInputs => {
            facts.worker_ready()?;
            facts.effects.settled()?;
        }
        Transition::Interrupt => {
            validate(facts.status, RecoveryRequired)?;
            plan.status = RecoveryRequired;
            plan.owns_worker = false;
            plan.awaiting_children = false;
        }
        Transition::Worker(action) => {
            plan.status = facts.worker_target(action)?;
            plan.awaiting_children = matches!(action, Action::WaitChildren);
            plan.owns_worker = plan.status == Running && !plan.awaiting_children;
        }
    }
    if facts.status != plan.status {
        validate(facts.status, plan.status)?;
    }
    if plan.status.terminal() {
        plan.owns_session = false;
        plan.owns_worker = false;
        plan.awaiting_children = false;
    }
    Ok(plan)
}
