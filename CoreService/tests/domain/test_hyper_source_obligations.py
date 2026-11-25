"""Preserve unassigned requests while keeping separators out of the checklist."""

import pytest

from zeekagent.domain.hyper_document_review import document_review
from zeekagent.domain.hyper_planning import HyperSourceAssignment
from zeekagent.domain.hyper_reference_data import outcome_passages


@pytest.mark.parametrize("assigned_connector", (False, True))
def test_separators_between_assigned_passages_do_not_become_requirements(assigned_connector):
    original = "Check layout\u3001check contrast and check navigation, then verify keyboard access."
    subjects = ("Check layout", "check contrast", "check navigation")
    quotes = (*subjects, "and") if assigned_connector else subjects
    claims = [
        HyperSourceAssignment(input_revision=1, quote=quote, owner_index=0, participant_indices=[0])
        for quote in quotes
    ]

    parts = [
        (original[start:end], claim) for start, end, claim in outcome_passages(original, claims)
    ]

    assert [text for text, claim in parts if claim is not None] == list(subjects)
    assert [text for text, claim in parts if claim is None] == [", then verify keyboard access."]


@pytest.mark.parametrize(
    "original",
    [
        "Check the rollback command, based on Harbor's upgrade.md, confirm the upgrade version.",
        "Based on Harbor's upgrade.md, check the version and then execute the upgrade.",
        "Based on Harbor's ../upgrade.md, confirm the upgrade version.",
    ],
)
def test_text_only_review_does_not_absorb_separate_deliverables_or_host_paths(original):
    assert document_review(original) is None
