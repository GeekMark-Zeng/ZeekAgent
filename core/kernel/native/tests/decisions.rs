use serde_json::json;
use zeekagent_kernel::{
    Action, EffectState, Facts, Outcome, Phase, PhaseState, Rejected, Status, Transition, decide,
    validate,
};

fn running() -> Facts {
    Facts {
        status: Status::Running,
        owns_session: true,
        owns_worker: true,
        awaiting_children: false,
        active_children: false,
        pending_input: false,
        pending_question: false,
        pending_approval: false,
        effects: EffectState::Clear,
        verified_continuation: false,
        verification_pending: false,
    }
}

fn end(outcome: Outcome) -> Action {
    Action::Finish {
        outcome,
        reason: None,
    }
}

#[test]
fn exact_legacy_transition_rows() {
    use Status::*;
    let statuses = [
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
    ];
    let matrix: [&[usize]; 10] = [
        &[1, 5],
        &[2, 3, 4, 5, 7, 8, 9],
        &[1, 5, 9],
        &[1, 5, 9],
        &[1, 5, 9],
        &[6, 9],
        &[],
        &[],
        &[],
        &[1, 2, 3, 4, 5],
    ];
    for (i, from) in statuses.into_iter().enumerate() {
        for (j, to) in statuses.into_iter().enumerate() {
            assert_eq!(
                validate(from, to).is_ok(),
                matrix[i].contains(&j),
                "{from:?} => {to:?}"
            );
        }
        let wire = serde_json::to_value(from).unwrap();
        assert_eq!(wire, from.as_str());
        assert_eq!(serde_json::from_value::<Status>(wire).unwrap(), from);
    }
}

#[test]
fn claim_takes_the_slot_once() {
    let queued = Facts {
        status: Status::Queued,
        owns_session: false,
        owns_worker: false,
        ..running()
    };
    let plan = decide(queued, Transition::Claim).unwrap();
    assert!(plan.owns_session && plan.owns_worker);
    assert!(decide(running(), Transition::Claim).is_err());
}

#[test]
fn same_state_phase_does_not_reacquire_a_lost_worker() {
    let action = Action::Phase {
        phase: Phase::Execute,
        status: PhaseState::Started,
        iteration: 0,
        details: json!({}),
        reason: None,
    };
    let plan = decide(running(), Transition::Worker(&action)).unwrap();
    assert_eq!(plan.status, Status::Running);
    let abandoned = Facts {
        owns_worker: false,
        ..running()
    };
    assert_eq!(
        decide(abandoned, Transition::Worker(&action)),
        Err(Rejected::LostWorker)
    );
}

#[test]
fn waiting_keeps_the_exclusive_session_but_frees_capacity() {
    let question = Action::Ask {
        prompt: "Choose a branch.".into(),
        input_schema: json!({}),
        reason: "user".into(),
    };
    let first = decide(running(), Transition::Worker(&question)).unwrap();
    let second = decide(running(), Transition::Worker(&question)).unwrap();
    assert_eq!(first, second);
    assert!(first.owns_session && !first.owns_worker);
    assert_eq!(first.status, Status::WaitingInput);
}

#[test]
fn suspended_parent_cannot_reclaim_the_last_child_slot() {
    let parent = Facts {
        active_children: true,
        ..running()
    };
    let wait = decide(parent, Transition::Worker(&Action::WaitChildren)).unwrap();
    assert!(wait.owns_session && !wait.owns_worker && wait.awaiting_children);
    let due = Facts {
        owns_worker: false,
        awaiting_children: true,
        verified_continuation: true,
        ..parent
    };
    assert_eq!(decide(due, Transition::Resume), Err(Rejected::ActiveChild));
    let ready = decide(
        Facts {
            active_children: false,
            ..due
        },
        Transition::Resume,
    )
    .unwrap();
    assert!(ready.owns_worker && !ready.awaiting_children);
}

#[test]
fn cancellation_is_monotonic_and_requires_exit_evidence() {
    let plan = decide(running(), Transition::RequestCancel).unwrap();
    let cancelling = Facts {
        status: plan.status,
        effects: EffectState::Active,
        ..running()
    };
    assert_eq!(decide(cancelling, Transition::RequestCancel).unwrap(), plan);
    assert_eq!(
        decide(cancelling, Transition::Worker(&end(Outcome::Cancelled))),
        Err(Rejected::ActiveEffect)
    );
    assert_eq!(
        decide(cancelling, Transition::SettleCancellation),
        Err(Rejected::InvalidTransition)
    );
    let stopped = Facts {
        effects: EffectState::Clear,
        ..cancelling
    };
    let done = decide(stopped, Transition::Worker(&end(Outcome::Cancelled))).unwrap();
    assert!(!done.owns_worker && !done.owns_session);
    assert_eq!(done.status, Status::Cancelled);
}

#[test]
fn unknown_effect_must_not_release_ownership() {
    let active = Facts {
        effects: EffectState::Unknown,
        ..running()
    };
    assert_eq!(
        decide(active, Transition::Worker(&end(Outcome::Failed))),
        Err(Rejected::UnknownEffect)
    );
    let stop = decide(active, Transition::Interrupt).unwrap();
    assert!(!stop.owns_worker && stop.owns_session);
    assert_eq!(stop.status, Status::RecoveryRequired);
    let retry = Facts {
        status: stop.status,
        owns_worker: false,
        verified_continuation: true,
        ..active
    };
    assert_eq!(
        decide(retry, Transition::Resume),
        Err(Rejected::UnknownEffect)
    );
}

#[test]
fn paused_runs_need_an_explicit_verified_resume() {
    let paused = Facts {
        status: Status::Paused,
        owns_worker: false,
        ..running()
    };
    assert_eq!(
        decide(paused, Transition::Resume),
        Err(Rejected::InvalidContinuation)
    );
    assert!(decide(paused, Transition::Claim).is_err());
    let allowed = decide(
        Facts {
            verified_continuation: true,
            ..paused
        },
        Transition::Resume,
    )
    .unwrap();
    assert!(allowed.owns_worker);
}

#[test]
fn successful_execution_must_not_bypass_verification() {
    let execution = Facts {
        verification_pending: true,
        ..running()
    };
    assert_eq!(
        decide(execution, Transition::Worker(&end(Outcome::Succeeded))),
        Err(Rejected::VerificationRequired)
    );
}

#[test]
fn new_input_or_decisions_block_publication() {
    for pending in [
        Facts {
            pending_input: true,
            ..running()
        },
        Facts {
            pending_approval: true,
            ..running()
        },
        Facts {
            pending_question: true,
            ..running()
        },
    ] {
        assert_eq!(
            decide(pending, Transition::Worker(&end(Outcome::Succeeded))),
            Err(Rejected::PendingDecision)
        );
    }
    assert_eq!(
        decide(running(), Transition::AcceptInput { answer: true }),
        Err(Rejected::PendingDecision)
    );
}

#[test]
fn a_transferred_execution_keeps_its_session_until_a_verified_worker_accepts_it() {
    let yielded = decide(running(), Transition::YieldAssignment).unwrap();
    assert_eq!(yielded.status, Status::Running);
    assert!(!yielded.owns_worker && yielded.owns_session && !yielded.awaiting_children);
    let idle = Facts {
        owns_worker: false,
        ..running()
    };
    assert_eq!(
        decide(idle, Transition::AcceptAssignment),
        Err(Rejected::InvalidContinuation)
    );
    assert!(
        decide(
            Facts {
                verified_continuation: true,
                ..idle
            },
            Transition::AcceptAssignment
        )
        .unwrap()
        .owns_worker
    );
}

#[test]
fn a_running_external_effect_cannot_be_transferred() {
    assert!(
        decide(
            Facts {
                effects: EffectState::Active,
                ..running()
            },
            Transition::YieldAssignment
        )
        .is_err()
    );
}
