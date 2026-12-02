"""Unresolved coordination or ambiguous addresses do not grant a workspace new duties."""

import pytest

from zeekagent.domain.hyper_planning import HyperPlanningOutput, HyperSourceAssignment
from zeekagent.modules.hyperagent.api.plans import bind_addressed_audits


@pytest.mark.parametrize("case", ["duplicate_target", "joint", "coordination", "example", "shared"])
def test_only_unambiguous_independent_workspace_audits_can_be_bound(case):
    first, second = 'In "/data" audit totals.', 'In "/restore" check rows.'
    if case == "shared":
        first = 'In "/data" audit totals jointly with the recovery team.'
    text = "\n".join((first, second))
    if case == "coordination":
        text += "\nKeep this separate note for the coordinator."
    if case == "example":
        text = "~~~\n" + text + "\n~~~"
    plan = HyperPlanningOutput.model_validate(
        {
            "summary": "Review both projects",
            "proposals": [
                {"outcome": "Audit totals", "workspace_reference": "/data"},
                {
                    "outcome": "Check rows",
                    "workspace_reference": "/data" if case == "duplicate_target" else "/restore",
                },
            ],
            "dependencies": [],
            "source_assignments": [
                HyperSourceAssignment(
                    input_revision=1,
                    quote=first,
                    owner_index=None,
                    participant_indices=[0, 1] if case == "joint" else [],
                )
            ],
        }
    )
    assert bind_addressed_audits(plan, text) == plan
