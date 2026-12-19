"""Repeated review wording must not create contradictory closure obligations."""

from copy import deepcopy

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.modules.agent.internal.verification.behavior_coverage import DATA_REQUIREMENTS
from zeekagent.modules.agent.internal.verification.primary_requirements import primary_requirements


def test_rephrased_service_coverage_keeps_one_complete_contract_and_custom_requirements():
    reports = {
        "earlier": {
            "report": {
                "findings": ["A duplicate entity overwrites the saved record."],
                "acceptance_items": [
                    {
                        "coverage_id": "entity_identity",
                        "requirement": "Duplicate imported identities preserve existing state.",
                        "status": "failed",
                    },
                    {"requirement": "The documented offline entry works.", "status": "passed"},
                ],
            },
        },
        "later": {
            "report": {
                "acceptance_items": [
                    {
                        "coverage_id": "entity_identity",
                        "requirement": "Entity identifiers remain unique after importing.",
                        "status": "blocked",
                    },
                    {"requirement": "The mobile import button is reachable.", "status": "blocked"},
                ],
            },
        },
    }
    original = deepcopy(reports)
    required = primary_requirements(reports)
    identity = next(item for item in DATA_REQUIREMENTS if item.id == "entity_identity")
    assert set(required.values()) == {
        identity.requirement,
        "The documented offline entry works.",
        "The mobile import button is reachable.",
    }
    assert reports == original


def test_original_assignments_with_matching_prose_still_have_two_owners():
    from zeekagent.modules.agent.internal.verification.primary_requirements import (
        closure_requirements,
    )

    text = "Check the import."
    first = AssignedOutcome("input-1", 0, len(text), text)
    second = AssignedOutcome("input-2", 0, len(text), text)
    history = {"review": {"report": {"acceptance_items": [{"requirement": text}]}}}
    assert closure_requirements(history, [], [first, second]) == {
        first.criterion_id: text,
        second.criterion_id: text,
    }


def test_distinct_requirements_sharing_an_untrusted_criterion_id_are_not_overwritten():
    shared = "criterion:" + "a" * 64
    reports = {
        "first": {
            "report": {
                "acceptance_items": [
                    {"criterion_id": shared, "requirement": "The import entry is usable."},
                ]
            }
        },
        "second": {
            "report": {
                "acceptance_items": [
                    {"criterion_id": shared, "requirement": "Failed storage writes preserve data."},
                ]
            }
        },
    }
    assert set(primary_requirements(reports).values()) == {
        "The import entry is usable.",
        "Failed storage writes preserve data.",
    }


def test_final_repair_and_collection_use_the_frozen_outcome_identity():
    from zeekagent.domain.verification import VerificationCheck
    from zeekagent.modules.agent.internal.verification.outcome_coverage import outcome_requirements
    from zeekagent.modules.agent.internal.verification.primary_requirements import (
        closure_requirements,
    )

    frozen = outcome_requirements(
        {
            "acceptance_outcomes": [
                {
                    "requirement": "Filter saved orders.",
                    "kind": "behavior",
                    "viewports": ["desktop", "narrow"],
                    "persistent": False,
                }
            ]
        }
    )
    check = VerificationCheck(
        name="acceptance",
        stage="review",
        instructions="Verify filters.",
        outcome_requirements=frozen,
    )
    extra = {"requirement": "Reject an invalid restore."}
    history = {
        "review": {"report": {"acceptance_items": [{"requirement": frozen[0].requirement}, extra]}}
    }
    requirements = closure_requirements(history, [check.model_dump(mode="json")])
    assert {key: text for key, text in requirements.items() if text != extra["requirement"]} == {
        item.id: item.requirement for item in frozen
    }
    assert list(requirements.values()).count(extra["requirement"]) == 1
