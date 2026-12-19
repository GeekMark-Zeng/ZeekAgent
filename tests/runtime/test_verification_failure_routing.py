"""Harness correction cannot consume source repairs or erase required failure evidence."""

import pytest
from pydantic import ValidationError

from tests.runtime.test_verification_graph import Backend, execute, report
from zeekagent.domain.verification import AcceptanceEvidence


def failed_evidence(origin):
    return {
        **report("failed"),
        "acceptance_items": [
            {
                "requirement": "Opening the task editor preserves the selected task.",
                "status": "failed",
                "evidence": "The fixture selected a duplicate locator before the assertion ran.",
                "dependency_paths": ["app.py"],
                "process_ids": [],
                **({"failure_origin": origin} if origin else {}),
            }
        ],
    }


@pytest.mark.parametrize("status", ["passed", "blocked"])
def test_failure_origin_cannot_label_nonfailed_evidence(status):
    item = failed_evidence("test_harness")["acceptance_items"][0]
    item["status"] = status
    with pytest.raises(ValidationError, match="Only failed acceptance items"):
        AcceptanceEvidence.model_validate(item)


async def test_harness_only_failure_corrects_evidence_without_a_source_repair():
    recovered = []

    async def check(backend, selected, state):
        return report() if recovered else failed_evidence("test_harness")

    backend = Backend(check)

    async def recover(state):
        recovered.append(state["reports"]["review"]["report"])
        assert backend.tree["app.py"] == "implemented"
        return state["messages"]

    backend.recover = recover
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "completed"
    assert backend.calls == ["review", "review"]
    assert backend.repairs == 0 and len(recovered) == 1
    assert recovered[0]["status"] == "failed"
    assert backend.tree["app.py"] == "implemented"


@pytest.mark.parametrize("origin", [None, "product"])
async def test_product_and_unclassified_failures_keep_the_source_repair_path(origin):
    async def check(backend, selected, state):
        return report() if backend.repairs else failed_evidence(origin)

    backend = Backend(check)
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "completed"
    assert backend.repairs == 1
    assert backend.calls == ["review", "review"]


async def test_mixed_product_failure_is_repaired_before_harness_recovery():
    calls = []

    async def check(backend, selected, state):
        if backend.repairs:
            return report() if calls else failed_evidence("test_harness")
        value = failed_evidence("test_harness")
        value["acceptance_items"].append(
            {
                "requirement": "Keyboard activation opens the editor.",
                "status": "failed",
                "evidence": "Enter is swallowed by the click suppression guard.",
                "dependency_paths": ["app.py"],
                "process_ids": [],
                "failure_origin": "product",
            }
        )
        return value

    backend = Backend(check)

    async def recover(state):
        calls.append(backend.repairs)
        return state["messages"]

    backend.recover = recover
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "completed"
    assert calls == [1] and backend.repairs == 1


async def test_unchanged_harness_failure_returns_a_specific_incomplete_result_once():
    recovered = []

    async def check(backend, selected, state):
        value = failed_evidence("test_harness")
        value["summary"] = f"The same invalid fixture, report revision {len(backend.calls)}."
        return value

    backend = Backend(check)

    async def recover(state):
        recovered.append(state["snapshot"]["digest"])
        return state["messages"]

    backend.recover = recover
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "incomplete"
    assert len(recovered) == 1 and backend.repairs == 0
    assert backend.calls == ["review", "review"]
    assert result["reports"]["review"]["report"]["status"] == "failed"
    assert "verification harness" in result["completion_reason"].lower()
