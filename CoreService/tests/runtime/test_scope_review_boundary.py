"""The running service retains security reviews even under a directory-scoped task."""

import pytest

from zeekagent.domain.task_constraints import TaskConstraintState
from zeekagent.modules.agent.internal.verification.verification_routes import (
    directory_restriction_only,
)

SOURCE = "Build the scheduler in room. Limit file operations to the room subdirectory."


def scope():
    return TaskConstraintState.model_validate(
        {
            "scope_id": "development",
            "sequence": 1,
            "processed": 1,
            "inputs": [{"kind": "turn", "id": "turn", "run_id": "run"}],
            "restrictions": [
                {
                    "id": 1,
                    "source_ids": ["turn"],
                    "evidence": "Limit file operations to the room subdirectory",
                    "write_scope": {
                        "allow": [
                            {"kind": "subtree", "path": "room", "operations": ["create", "write"]}
                        ],
                        "deny": [],
                    },
                }
            ],
        }
    )


def restricted(*, policy=None, delta=None, request=SOURCE, outcome="Book the room.", findings=()):
    return directory_restriction_only(
        policy or scope(),
        "run",
        [request],
        [outcome],
        ["room/main.py", "room/README.md"],
        ["room/README.md"] if delta is None else delta,
        findings,
    )


def test_completed_scope_with_only_a_reviewed_documentation_repair():
    assert restricted()


@pytest.mark.parametrize(
    "fault", ["pending", "missing_source", "wrong_owner", "different_path", "not_writable"]
)
def test_directory_scope_requires_verified_provenance(fault):
    current = scope()
    if fault == "pending":
        current.question = "Clarify directory."
    elif fault == "missing_source":
        current.restrictions[0].source_ids = []
    elif fault == "wrong_owner":
        current.inputs[0].run_id = "other-run"
    elif fault == "different_path":
        current.restrictions[0].write_scope.allow[0].path = "roo"
    else:
        current.restrictions[0].write_scope.allow[0].operations = ["create"]
    assert not restricted(policy=current)


@pytest.mark.parametrize(
    "change",
    [
        {"request": SOURCE + " Implement tenant isolation."},
        {"request": SOURCE + " Change authorization."},
        {"request": "Develop the room scheduler."},
        {"request": SOURCE + " \u4fee\u590d\u9694\u79bb\u673a\u5236"},
        {"outcome": "The sandbox must reject a traversal."},
        {"findings": ["A path escape is still reproducible."]},
        {"delta": ["room/main.py"]},
        {"delta": ["other/README.md"]},
        {"delta": ["room/AGENTS.md"]},
    ],
)
def test_security_behavior_or_an_unknown_delta_remains_independent(change):
    assert not restricted(**change)
