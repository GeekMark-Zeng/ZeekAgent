"""Repeated review wording must not create contradictory closure obligations."""

from copy import deepcopy

from zeekagent.modules.agent.internal.runtime.behavior_coverage import DATA_REQUIREMENTS
from zeekagent.modules.agent.internal.runtime.primary_requirements import primary_requirements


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
