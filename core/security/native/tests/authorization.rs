use std::collections::BTreeSet;
use std::time::{Duration, SystemTime};

use zeekagent_security::{
    Authority, Binding, Decision, Denial, Effect, HardLimit, PermissionLevel, ProposedAction,
    Targets,
};

fn authority() -> Authority {
    Authority {
        binding: Binding {
            workspace_id: "workspace".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: "op".into(),
            database_generation: 1,
            run_generation: 3,
            permission_revision: 2,
            lease_token: "lease".into(),
        },
        expires_at: SystemTime::now() + Duration::from_secs(60),
        automatic: PermissionLevel::WorkspaceFull,
        limits: Vec::new(),
    }
}

fn action(effect: Effect) -> ProposedAction {
    ProposedAction {
        workspace_id: "workspace".into(),
        tool: "canonical_tool".into(),
        effect,
        targets: Targets::AllInside,
        high_risk: false,
        fingerprint: [9; 32],
    }
}

#[test]
fn full_workspace_file_access_keeps_high_risk_confirmation_exemption() {
    for effect in [Effect::FileRead, Effect::FileWrite, Effect::FileDelete] {
        let mut request = action(effect);
        request.high_risk = true;
        assert!(matches!(authority().decide(&request), Decision::Allow(_)));
    }
}

#[test]
fn a_readonly_session_cannot_promote_a_write_to_an_approval() {
    let mut live = authority();
    live.automatic = PermissionLevel::WorkspaceReadonly;
    assert!(matches!(
        live.decide(&action(Effect::FileWrite)),
        Decision::Deny(Denial::HardLimit(_))
    ));
}

#[test]
fn frozen_limits_take_priority_over_automatic_full_access() {
    let mut live = authority();
    live.automatic = PermissionLevel::Full;
    live.limits.push(HardLimit {
        source: "ancestor".into(),
        permission: PermissionLevel::WorkspaceReadonly,
        allowed_tools: None,
    });
    assert!(matches!(
        live.decide(&action(Effect::Shell { read_only: false })),
        Decision::Deny(Denial::HardLimit(source)) if source == "ancestor"
    ));
}

#[test]
fn a_rename_with_one_external_target_needs_approval() {
    let mut request = action(Effect::FileWrite);
    request.targets = Targets::IncludesExternal;
    assert!(matches!(authority().decide(&request), Decision::Ask(_)));
}

#[test]
fn a_missing_file_target_cannot_be_approved() {
    let mut request = action(Effect::FileRead);
    request.targets = Targets::None;
    assert!(matches!(
        authority().decide(&request),
        Decision::Deny(Denial::MissingTarget)
    ));
}

#[test]
fn git_mutation_requires_an_explicit_instruction_even_under_full_access() {
    let mut live = authority();
    live.automatic = PermissionLevel::Full;
    let request = action(Effect::Git {
        read_only: false,
        explicit_instruction: false,
    });
    assert!(matches!(
        live.decide(&request),
        Decision::Deny(Denial::GitInstructionRequired)
    ));
}

#[test]
fn activation_is_a_separate_decision_from_writing_configuration() {
    let mut live = authority();
    live.automatic = PermissionLevel::Full;
    assert!(matches!(
        live.decide(&action(Effect::Configuration)),
        Decision::Ask(_)
    ));
}

#[test]
fn network_and_mcp_do_not_inherit_target_permission_from_full_access() {
    let mut live = authority();
    live.automatic = PermissionLevel::Full;
    for effect in [
        Effect::Network {
            read_only: true,
            target_authorized: false,
        },
        Effect::Mcp {
            read_only: true,
            target_authorized: false,
        },
    ] {
        assert!(matches!(live.decide(&action(effect)), Decision::Ask(_)));
    }
}

#[test]
fn an_authorized_remote_target_cannot_override_the_tool_allowlist() {
    let mut live = authority();
    live.limits.push(HardLimit {
        source: "agent".into(),
        permission: PermissionLevel::Full,
        allowed_tools: Some(BTreeSet::new()),
    });
    let request = action(Effect::Network {
        read_only: true,
        target_authorized: true,
    });
    assert!(matches!(
        live.decide(&request),
        Decision::Deny(Denial::HardLimit(_))
    ));
}

#[test]
fn a_user_approval_cannot_be_redirected_to_different_arguments() {
    let live = authority();
    let mut request = action(Effect::System { read_only: false });
    request.high_risk = true;
    let Decision::Ask(challenge) = live.decide(&request) else {
        panic!("Expected a challenge")
    };
    assert!(challenge.high_risk());
    assert!(matches!(
        challenge.approve_once(&live.binding, [3; 32]),
        Err(Denial::Changed)
    ));
}

#[test]
fn the_executor_rejects_edited_arguments_after_approval() {
    let live = authority();
    let mut request = action(Effect::Shell { read_only: false });
    let Decision::Ask(challenge) = live.decide(&request) else {
        panic!("Expected a challenge")
    };
    let grant = challenge
        .approve_once(&live.binding, request.fingerprint)
        .unwrap();
    request.fingerprint = [8; 32];
    assert_eq!(grant.consume(&live, &request), Err(Denial::Changed));
}

#[test]
fn an_expired_live_lease_blocks_a_previously_authorized_operation() {
    let mut live = authority();
    let request = action(Effect::FileRead);
    let Decision::Allow(grant) = live.decide(&request) else {
        panic!("Expected automatic grant")
    };
    live.expires_at = SystemTime::UNIX_EPOCH;
    assert_eq!(grant.consume(&live, &request), Err(Denial::Expired));
}

#[test]
fn no_part_of_a_run_binding_can_be_substituted() {
    let request = action(Effect::FileRead);
    let mutations: &[fn(&mut Binding)] = &[
        |id| id.workspace_id.push('2'),
        |id| id.session_id.push('2'),
        |id| id.run_id.push('2'),
        |id| id.operation_id.push('2'),
        |id| id.database_generation += 1,
        |id| id.run_generation += 1,
        |id| id.permission_revision += 1,
        |id| id.lease_token.push('2'),
    ];
    for mutate in mutations {
        let mut live = authority();
        let Decision::Allow(grant) = live.decide(&request) else {
            panic!("Expected automatic grant")
        };
        mutate(&mut live.binding);
        assert_eq!(grant.consume(&live, &request), Err(Denial::Changed));
    }
}

#[test]
fn git_proposals_require_user_review_even_when_a_direct_request_is_allowed() {
    let mut live = authority();
    live.automatic = PermissionLevel::Full;
    let mut proposed = action(Effect::GitProposal);
    proposed.tool = "git_commit".into();
    let reviewed = action(Effect::Git {
        read_only: false,
        explicit_instruction: true,
    });
    assert!(matches!(live.decide(&reviewed), Decision::Allow(_)));
    assert!(matches!(live.decide(&proposed), Decision::Ask(_)));
}

#[test]
fn approved_git_proposals_cannot_be_retargeted_or_survive_a_downgrade() {
    let mut live = authority();
    let mut proposed = action(Effect::GitProposal);
    proposed.tool = "git_push".into();
    proposed.targets = Targets::GitOrigin;
    let Decision::Ask(question) = live.decide(&proposed) else {
        panic!()
    };
    let reviewed = question
        .approve_once(&live.binding, proposed.fingerprint)
        .unwrap();
    let mut altered = proposed.clone();
    altered.fingerprint = [8; 32];
    assert!(reviewed.verify(&live, &altered).is_err());
    live.automatic = PermissionLevel::WorkspaceReadonly;
    assert!(reviewed.consume(&live, &proposed).is_err());
    assert!(matches!(
        live.decide(&proposed),
        Decision::Deny(Denial::HardLimit(_))
    ));
}

#[test]
fn git_origin_is_inapplicable_to_other_effects_and_cannot_authorize_external_files() {
    let mut live = authority();
    let mut generic = action(Effect::FileWrite);
    generic.targets = Targets::GitOrigin;
    assert!(matches!(
        live.decide(&generic),
        Decision::Deny(Denial::MissingTarget)
    ));
    live.limits.push(HardLimit {
        source: "managed".into(),
        permission: PermissionLevel::WorkspaceFull,
        allowed_tools: None,
    });
    let mut git = action(Effect::GitProposal);
    git.tool = "git_pull".into();
    git.targets = Targets::IncludesExternal;
    assert!(matches!(
        live.decide(&git),
        Decision::Deny(Denial::HardLimit(_))
    ));
    git.targets = Targets::GitOrigin;
    assert!(matches!(live.decide(&git), Decision::Ask(_)));
}
