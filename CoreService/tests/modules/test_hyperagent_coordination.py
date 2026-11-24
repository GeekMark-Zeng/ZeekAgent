"""Global coordination consumes authorized summaries and never becomes a project executor."""

from dataclasses import replace

import pytest


def test_delegated_instructions_keep_the_original_user_input_and_the_issuing_authority():
    from zeekagent.modules.contracts.api.coordination import CoordinationInput, DelegationBinding
    from zeekagent.modules.hyperagent.api.instructions import delegate_instruction

    original = CoordinationInput("goal-1", "input-1", 2, "Reconcile the invoices.")
    binding = DelegationBinding(
        "goal-1", "item-1", "workspace-1", "mandate-1", 4, 3, "database-epoch"
    )
    instruction = delegate_instruction(original, binding, "Check the totals.")
    assert original.issuer == "user" and instruction.issuer == "coordinator"
    assert original.text == "Reconcile the invoices."
    assert instruction.text == "Check the totals."
    assert instruction.source == original.reference and instruction.binding == binding
    assert delegate_instruction(original, binding, instruction.text) == instruction
    different_text = delegate_instruction(original, binding, "Check refunds.")
    assert different_text.logical_key == instruction.logical_key
    assert different_text.payload_digest != instruction.payload_digest
    for updated in (replace(binding, mandate_revision=5), replace(binding, control_epoch=4)):
        reply = delegate_instruction(original, updated, instruction.text)
        assert reply.payload_digest != instruction.payload_digest
    assert (
        delegate_instruction(replace(original, revision=3), binding, instruction.text).logical_key
        != instruction.logical_key
    )
    assert (
        delegate_instruction(
            original, replace(binding, work_item_id="item-2"), instruction.text
        ).logical_key
        != instruction.logical_key
    )
    with pytest.raises(ValueError):
        delegate_instruction(original, replace(binding, objective_id="other"), instruction.text)


def test_each_model_route_rechecks_every_source_of_a_required_summary():
    from zeekagent.domain.errors import ServiceError
    from zeekagent.modules.context.api.coordination import prepare_coordination_context
    from zeekagent.modules.contracts.api.coordination import (
        CoordinationJobIdentity,
        CoordinationMaterial,
        CoordinationRoute,
        MaterialSource,
        ProcessingPolicy,
    )

    job = CoordinationJobIdentity("goal-1", "job-2", 3, 1)
    local = CoordinationRoute("desktop-model", "route-local", local_processing=True)
    cloud = CoordinationRoute("service-a", "route-one")
    private = MaterialSource(
        "goal-1", "workspace_report", "report-a", 4, ProcessingPolicy(2, allow_local=True)
    )
    public = MaterialSource(
        "goal-1",
        "workspace_report",
        "report-b",
        7,
        ProcessingPolicy(
            1,
            allow_local=True,
            allowed_endpoints=frozenset(
                {
                    ("service-a", "route-one"),
                }
            ),
        ),
    )
    combined = CoordinationMaterial("Combined findings", (private, public))
    remote = CoordinationMaterial("Public findings", (public,))
    context = prepare_coordination_context(job, local, "coordinate", (combined, remote))
    assert context.fragments == ("Combined findings", "Public findings")
    assert context.sources[0].references == (private.reference, public.reference)
    assert "Combined findings" not in repr(context.sources)
    with pytest.raises(ServiceError) as blocked:
        prepare_coordination_context(job, cloud, "coordinate", (combined, remote))
    assert blocked.value.details["reason"] == "required_source_route_denied"
    assert "Combined findings" not in blocked.value.message
    approved = prepare_coordination_context(
        job, cloud, "coordinate", (replace(combined, required=False), remote)
    )
    assert approved.fragments == ("Public findings",)
    assert [entry.included for entry in approved.sources] == [False, True]
    delegated = prepare_coordination_context(
        job, local, "coordinate", (replace(combined, required=False), remote), dependencies=(cloud,)
    )
    assert delegated.fragments == ("Public findings",)
    assert [entry.included for entry in delegated.sources] == [False, True]
    with pytest.raises(ServiceError) as delegated_block:
        prepare_coordination_context(job, local, "coordinate", (combined,), dependencies=(cloud,))
    assert delegated_block.value.details["reason"] == "required_source_route_denied"
    for route, purpose in [
        (replace(cloud, endpoint_ref="other"), "coordinate"),
        (cloud, "memory_extraction"),
    ]:
        with pytest.raises(ServiceError):
            prepare_coordination_context(job, route, purpose, (remote,))
    with pytest.raises(ServiceError):
        prepare_coordination_context(
            replace(job, objective_id="goal-2"), local, "coordinate", (remote,)
        )


def test_only_exact_authoritative_targets_can_skip_user_clarification(tmp_path):
    from zeekagent.modules.hyperagent.api.targets import WorkspaceCandidate, resolve_workspace

    primary = WorkspaceCandidate(
        "w1", 3, "project", str(tmp_path / "main" / "project"), ("Payments main",)
    )
    lab = WorkspaceCandidate(
        "w2", 1, "project", str(tmp_path / "lab" / "project"), ("Payments lab",)
    )
    assert resolve_workspace("Payments main", (lab, primary)).selected == primary
    assert resolve_workspace(primary.root_path, (lab, primary)).selected == primary
    ambiguous = resolve_workspace("project", (primary, lab))
    assert ambiguous.selected is None
    assert {candidate.id for candidate in ambiguous.candidates} == {"w1", "w2"}
    # A display name, even a unique one, is a search hint, not delegation authority.
    assert resolve_workspace("project", (primary,)).selected is None
    assert resolve_workspace("w2", (primary,), bound_workspace_id="w1").selected is None
    assert resolve_workspace(None, (primary, lab), bound_workspace_id="w1").selected == primary
    assert resolve_workspace("Payments", (lab, primary)).selected is None


def test_frozen_candidate_answer_cannot_select_a_new_or_changed_workspace():
    from zeekagent.domain.errors import ServiceError
    from zeekagent.modules.hyperagent.api.targets import (
        WorkspaceCandidate,
        answer_workspace_choice,
        resolve_workspace,
    )

    a = WorkspaceCandidate("w1", 3, "project", "/main/project", ("Payments main",))
    b = WorkspaceCandidate("w2", 5, "project", "/lab/project", ("Payments lab",))
    choice = resolve_workspace("project", (a, b))
    assert answer_workspace_choice("Payments lab", choice.candidates, (a, b)) == b
    assert answer_workspace_choice("project", choice.candidates, (a, b)) is None
    outsider = replace(a, id="w3", aliases=("Another",))
    assert answer_workspace_choice("Another", choice.candidates, (outsider, a, b)) is None
    with pytest.raises(ServiceError) as stale:
        answer_workspace_choice("Payments main", choice.candidates, (replace(a, version=4), b))
    assert stale.value.status_code == 409
    with pytest.raises(ServiceError):
        answer_workspace_choice("Payments main", choice.candidates, (b,))


def test_an_ordinal_addresses_the_displayed_position_even_if_another_workspace_has_that_name():
    from zeekagent.modules.hyperagent.api.targets import WorkspaceCandidate, answer_workspace_choice

    numeric = WorkspaceCandidate("w-a", 1, "2", "/work/2")
    other = WorkspaceCandidate("w-b", 1, "Ledger", "/work/Ledger")
    offered = (numeric, other)
    assert answer_workspace_choice("2", offered, offered) == other
    assert answer_workspace_choice(numeric.root_path, offered, offered) == numeric


@pytest.mark.parametrize(
    "reply,expected",
    [
        ("Ledger one", "lab"),
        ("I meant the 'Ledger one' workspace", "lab"),
        ("I mean 'Ledger one'.", "lab"),
        ("Select Ledger one", None),
        ("Don't select Ledger", None),
        ("Use Ledger to prepare another report", None),
        ("\u7b2c2\u4e2a", "lab"),
        ("\u7b2c\u4e09\u4e2a", None),
        ("the former", "main"),
    ],
)
def test_workspace_choices_require_a_single_complete_reference(reply, expected):
    from zeekagent.modules.hyperagent.api.targets import WorkspaceCandidate, answer_workspace_choice

    offered = (
        WorkspaceCandidate("main", 1, "Ledger", "/main/ledger"),
        WorkspaceCandidate("lab", 1, "Ledger one", "/lab/ledger"),
    )
    choice = answer_workspace_choice(reply, offered, offered)
    assert (choice.id if choice else None) == expected


def test_two_valid_readings_of_a_reply_can_identify_the_same_workspace():
    from zeekagent.modules.hyperagent.api.targets import WorkspaceCandidate, answer_workspace_choice

    main = WorkspaceCandidate("main", 1, "Ledger one", "/main/ledger", ("Ledger",))
    other = WorkspaceCandidate("lab", 1, "Prototype", "/lab/project")
    assert answer_workspace_choice("Please choose Ledger one", (main, other), (main, other)) == main
