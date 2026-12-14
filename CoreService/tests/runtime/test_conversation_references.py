"""Reduce repetition only inside an already admitted coordinator view."""

from copy import deepcopy

from zeekagent.modules.service.internal.application.hyper_conversation import (
    conversation_references,
)

INSTRUCTION = "Review the evidence, preserve limits and report actual observations. " * 20


def test_one_copy_of_an_exact_long_assignment_keeps_route_selection_and_history_positions():
    facts = {
        "objective": {
            "instruction": INSTRUCTION,
            "workspace_selections": [
                {"outcome": INSTRUCTION, "workspace": "Ledger"},
                {"outcome": INSTRUCTION + " One extra check.", "workspace": "Web"},
            ],
        },
        "conversation": [
            {"kind": "delegated", "user": INSTRUCTION, "reply": "Assigned."},
            {"kind": "reply", "user": "Why?", "reply": "The evidence is in that workspace."},
        ],
        "quoted_message": "One extra check.",
    }
    original = deepcopy(facts)
    value = conversation_references(facts)
    assert value["objective"]["instruction"] == INSTRUCTION
    assert value["conversation"][0] == {
        "kind": "delegated",
        "user_ref": "objective.instruction",
        "reply": "Assigned.",
    }
    first, second = value["objective"]["workspace_selections"]
    assert first == {"outcome_ref": "objective.instruction", "workspace": "Ledger"}
    assert second == original["objective"]["workspace_selections"][1]
    assert value["quoted_message"] == original["quoted_message"]
    assert facts == original


def test_no_reference_to_unavailable_objectives_or_discussion_history():
    history = [{"kind": "delegated", "user": INSTRUCTION, "reply": "Assigned."}]
    for facts in (
        {"objective": {}, "conversation": history},
        {
            "objective": {"instruction": INSTRUCTION},
            "conversation": [dict(history[0], kind="reply")],
        },
    ):
        assert conversation_references(facts) == facts
