"""Keep independent evidence while follow-up checks stay inside acceptance requirements."""

from tests.runtime.test_verification_graph import Backend, execute, report
from zeekagent.adapters.engines.langgraph.verification.verification_delta import (
    evidence_instructions,
)
from zeekagent.domain.verification import VerificationCheck


async def test_unrelated_repair_keeps_a_passed_scoped_process_report():
    async def check(backend, selected, state):
        if selected.name == "local":
            return {**report(dependencies=["other.py"]), "process_ids": ["process-other"]}
        return report("failed" if not backend.repairs else "passed")

    backend = Backend(check)
    result = await execute(backend, [("local", "test"), ("acceptance", "review")])
    assert result["status"] == "completed"
    assert backend.calls == ["local", "acceptance", "acceptance"]
    assert result["reports"]["local"]["report"]["process_ids"] == ["process-other"]


def test_executable_acceptance_uses_sufficient_behavior_evidence_without_inventing_a_browser_gate():
    instructions = evidence_instructions(
        VerificationCheck(
            name="acceptance",
            stage="review",
            requires_process=True,
            instructions="Check the requested game behavior and actual page entry point.",
        ),
        [],
    )
    assert "actual entry point" in instructions
    assert "Do not invent" in instructions
    assert "required behavior" in instructions


async def test_environment_only_blocker_does_not_start_another_source_repair():
    async def check(backend, selected, state):
        return {
            **report("blocked"),
            "summary": "Required browser rendering is unavailable in isolation.",
        }

    backend = Backend(check)
    recoveries = []

    async def inspect_environment(state):
        recoveries.append(state["snapshot"])
        return state["messages"]

    backend.recover = inspect_environment
    result = await execute(backend, [("acceptance", "review")])
    assert result["status"] == "incomplete"
    assert backend.repairs == 0
    assert len(recoveries) == 1
    assert backend.calls == ["acceptance", "acceptance"]
    assert "browser rendering" in backend.limitations[0]
