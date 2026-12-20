"""A missing-evidence recovery must add information before another independent review."""

import pytest
from langchain_core.messages import ToolMessage

from tests.runtime.test_goal_scheduler import PolicyBackend
from tests.runtime.test_verification_graph import execute, report
from zeekagent.adapters.engines.langgraph.verification.verification_graph import (
    build_verification_graph,
)


class EvidenceBackend(PolicyBackend):
    def __init__(self, change="none", strategy="goal", *, child_failure=False):
        async def check(backend, selected, state):
            status = "passed" if backend.recovered and change != "none" else "blocked"
            return {
                **report(status),
                "acceptance_items": [
                    {
                        "requirement": "A committed value survives restarting the application.",
                        "status": status,
                        "evidence": "The real entry-point check is missing."
                        if status == "blocked"
                        else "The new entry-point check retained the committed value.",
                        "dependency_paths": ["app.py"],
                        "process_ids": [],
                    }
                ],
            }

        super().__init__(check, strategy)
        self.change = change
        self.recovered = False
        self.observations = "initial-receipts"
        self.environment = "original-environment"
        self.child_failure = child_failure

    async def capture(self):
        return {**await super().capture(), "capture_config_digest": self.environment}

    async def evidence_revision(self):
        return self.observations

    async def check(self, check, state):
        value = await super().check(check, state)
        if self.child_failure:
            value["failure"] = {"error": {"code": "provider_unavailable"}}
        return value

    async def recover(self, state):
        self.recovered = True
        if self.change == "receipt":
            self.observations = "new-executed-receipt"
        elif self.change == "source":
            self.write("app.py", "corrected implementation")
        elif self.change == "environment":
            self.environment = "repaired-environment"
        return state["messages"]


@pytest.mark.parametrize("strategy", ["standard", "goal"])
async def test_unchanged_missing_evidence_preserves_blocker_without_repeating_review(strategy):
    backend = EvidenceBackend(strategy=strategy)
    state = await execute(backend, [("review", "review")])
    if state["status"] == "continuing":
        state = await build_verification_graph(backend).ainvoke(state)
    assert backend.recovered
    assert backend.calls == ["review"]
    assert state["status"] == "incomplete"
    assert backend.finalizations == 0
    assert state["reports"]["review"]["report"]["status"] == "blocked"
    assert state["reports"]["review"]["report"]["acceptance_items"][0]["status"] == "blocked"
    assert state["verification_selection"]["checks"]["review"] == "unchanged_recovery_evidence"


@pytest.mark.parametrize("new_read", [False, True])
async def test_unobserved_source_is_reviewed_again_only_after_recovery_adds_evidence(new_read):
    backend = EvidenceBackend(change="read" if new_read else "none", strategy="standard")
    check, recover = backend.check, backend.recover

    async def inspect(selected, state):
        entry = await check(selected, state)
        if entry["report"]["status"] == "blocked":
            entry["failure"] = {
                "error": {
                    "code": "verification_evidence_invalid",
                    "details": {"unobserved_source": True},
                }
            }
        return entry

    async def recover_source(state):
        messages = await recover(state)
        if new_read:
            return [
                *messages,
                ToolMessage(content="Current excerpt", name="read_file", tool_call_id="read-2"),
            ]
        return messages

    backend.check, backend.recover = inspect, recover_source
    state = await execute(backend, [("review", "review")])
    assert backend.calls == (["review", "review"] if new_read else ["review"])
    assert state["reports"]["review"]["report"]["status"] == ("passed" if new_read else "blocked")


@pytest.mark.parametrize("change", ["receipt", "source", "environment"])
async def test_new_recovery_information_still_requires_and_receives_independent_review(change):
    backend = EvidenceBackend(change)
    first = await execute(backend, [("review", "review")])
    assert first["status"] == "continuing"
    assert backend.calls == ["review"]
    state = await build_verification_graph(backend).ainvoke(first)
    assert backend.calls == ["review", "review"]
    assert state["status"] == "completed"
    assert backend.finalizations == 0


async def test_failed_specialist_can_retry_after_strategy_recovery_without_new_receipts():
    backend = EvidenceBackend(child_failure=True)
    first = await execute(backend, [("review", "review")])
    state = await build_verification_graph(backend).ainvoke(first)
    assert backend.calls == ["review", "review"]
    assert state["status"] == "incomplete"
    assert state["reports"]["review"]["failure"]["error"]["code"] == "provider_unavailable"


async def test_changed_requirement_is_reviewed_even_when_recovery_did_not_execute_a_check():
    backend = EvidenceBackend()
    first = await execute(backend, [("review", "review")])
    first["checks"][0]["instructions"] = "Verify recovery after a dependency becomes available."
    state = await build_verification_graph(backend).ainvoke(first)
    assert backend.calls == ["review", "review"]
    assert state["status"] != "completed"


async def test_rejected_follow_up_report_cannot_restart_source_repairs_for_a_retained_defect():
    backend = EvidenceBackend()
    base_check = backend.check
    recoveries = []

    async def check(selected, state):
        value = await base_check(selected, state)
        if len(backend.calls) == 1:
            value["report"]["status"] = "failed"
            value["report"]["findings"] = ["The saved value disappears on reload."]
            value["report"]["acceptance_items"][0]["status"] = "failed"
        else:
            value["report"] = report("blocked")
            value["failure"] = {"error": {"code": "verification_report_invalid"}}
        return value

    async def recover(state):
        recoveries.append(state["reports"]["review"]["failure"])
        return state["messages"]

    backend.check, backend.recover = check, recover
    state = await execute(backend, [("review", "review")])
    for _ in range(5):
        if state["status"] != "continuing":
            break
        state = await build_verification_graph(backend).ainvoke(state)
    assert backend.repairs == 1
    assert len(recoveries) == 1
    assert backend.calls == ["review", "review"]
    assert state["status"] == "incomplete"
    assert state["reports"]["review"]["report"]["acceptance_items"][0]["status"] == "failed"


@pytest.mark.parametrize("strategy", ["standard", "goal"])
@pytest.mark.parametrize("change", ["none", "report", "receipt", "environment", "source"])
async def test_rejected_pass_needs_new_inputs_before_another_independent_judgment(strategy, change):
    backend = EvidenceBackend(change, strategy)
    check, recover = backend.check, backend.recover

    async def rejected(selected, state):
        item = await check(selected, state)
        if item["report"]["status"] == "blocked":
            item["failure"] = {
                "structured_result": report(),
                "error": {
                    "code": "verification_evidence_invalid",
                    "details": {"reason": "unsupported_verdict", "process_ids": ["original"]},
                },
            }
        return item

    async def resolve(state):
        messages = await recover(state)
        if change == "report":
            return [
                *messages,
                ToolMessage(content="Sent.", name="report_to_coordinator", tool_call_id="notice"),
            ]
        return messages

    backend.check, backend.recover = rejected, resolve
    state = await execute(backend, [("review", "review")])
    if state["status"] == "continuing":
        state = await build_verification_graph(backend).ainvoke(state)
    changed = change in {"receipt", "environment", "source"}
    assert backend.calls == ["review"] * (2 if changed else 1)
    assert state["status"] == ("completed" if changed else "incomplete")
    assert backend.recovered
    assert backend.finalizations == backend.repairs == 0


@pytest.mark.parametrize("kind", ["failed_read", "report", "directory", "new_read"])
async def test_only_a_successful_read_can_change_an_unobserved_source_gap(kind):
    backend = EvidenceBackend(change="read", strategy="standard")
    check = backend.check

    async def rejected(selected, state):
        item = await check(selected, state)
        if item["report"]["status"] == "blocked":
            item["failure"] = {
                "error": {
                    "code": "verification_evidence_invalid",
                    "details": {"reason": "unsupported_verdict", "unobserved_source": True},
                }
            }
        return item

    async def recover(state):
        backend.recovered = True
        return [
            *state["messages"],
            ToolMessage(
                name={"report": "report_to_coordinator", "directory": "list_directory"}.get(
                    kind, "read_file"
                ),
                content="Unchanged file",
                status="error" if kind == "failed_read" else "success",
                tool_call_id="read-1",
            ),
        ]

    backend.check, backend.recover = rejected, recover
    state = await execute(backend, [("review", "review")])
    assert state["status"] == ("completed" if kind == "new_read" else "incomplete")
    assert len(backend.calls) == (2 if kind == "new_read" else 1)
