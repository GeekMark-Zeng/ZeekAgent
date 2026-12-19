"""Repair recovery keeps formal verification unique without changing native replay."""

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.types import Command, interrupt

from tests.runtime.test_repair_coordination import ObservedModel, runner_graph, tool_call
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.agent.internal.verification.verification_context import (
    ensure_verification_dispatch_allowed,
    verification_repair_scope,
)

CHECKS = [
    {"name": "review", "instructions": "Inspect the changed behavior.", "enabled": True},
    {"name": "tests", "instructions": "Execute the focused tests.", "enabled": True},
]


def assignment(title, purpose="verification", task=CHECKS[0]["instructions"]):
    return AgentTaskContract(
        title=title,
        purpose=purpose,
        task=task,
        acceptance_criteria=["Return supported findings."],
        writable_paths=["app.py"] if purpose == "implementation" else [],
    )


@pytest.mark.parametrize("agent", ["builtin:code-reviewer", "tester"])
def test_repair_rejects_another_consultation_for_a_formal_verifier(agent):
    with verification_repair_scope(CHECKS), pytest.raises(ServiceError) as caught:
        ensure_verification_dispatch_allowed(assignment(agent), logical_key="model-tool-call")
    assert caught.value.code == ErrorCode.PERMISSION_DENIED
    assert caught.value.details["reason"] == "verification_followup_owned"
    assert "return existing evidence" in caught.value.message
    assert "new version" in caught.value.message


@pytest.mark.parametrize(
    "agent", ["builtin:developer", "builtin:architect", "builtin:researcher", "custom-linter"]
)
def test_repair_preserves_implementation_and_unowned_specialist_dispatch(agent):
    with verification_repair_scope(CHECKS):
        ensure_verification_dispatch_allowed(assignment(agent, "analysis"))


@pytest.mark.parametrize(
    "ownership",
    [
        {"managed_by": "verification", "logical_key": "verify:captured-check"},
        {"managed_by": "verification", "logical_key": "module-check:captured-delivery"},
    ],
)
def test_pipeline_can_dispatch_its_own_fixed_snapshot_check(ownership):
    with verification_repair_scope(CHECKS):
        ensure_verification_dispatch_allowed(assignment("Check behavior"), **ownership)


def test_resolved_role_cannot_bypass_the_formal_verifier_boundary():
    with verification_repair_scope(CHECKS), pytest.raises(ServiceError):
        ensure_verification_dispatch_allowed(assignment("Unrelated title"))


def test_repair_allows_a_different_specific_verification_question():
    with verification_repair_scope(CHECKS):
        ensure_verification_dispatch_allowed(
            assignment("Inspect keyboard cleanup", task="Check cleanup after a lost focus event.")
        )


def test_nested_scope_restores_only_its_own_obligations_after_an_error():
    with verification_repair_scope(CHECKS[:1]):
        with pytest.raises(RuntimeError), verification_repair_scope(CHECKS[1:]):
            with pytest.raises(ServiceError):
                ensure_verification_dispatch_allowed(assignment("Check behavior"))
            raise RuntimeError("A repair failed.")
        ensure_verification_dispatch_allowed(
            assignment("Run tests", task=CHECKS[1]["instructions"])
        )
        with pytest.raises(ServiceError):
            ensure_verification_dispatch_allowed(assignment("Review changes"))
    ensure_verification_dispatch_allowed(assignment("Review changes"))


def test_disabled_check_does_not_reserve_a_specialist():
    with verification_repair_scope([{**CHECKS[0], "enabled": False}]):
        ensure_verification_dispatch_allowed(assignment("Review changes"))


async def test_overlapping_runs_keep_independent_verification_scopes():
    entered = asyncio.Event()
    inspected = asyncio.Event()

    async def repairing():
        with verification_repair_scope(CHECKS):
            entered.set()
            await inspected.wait()
            with pytest.raises(ServiceError):
                ensure_verification_dispatch_allowed(assignment("Check behavior"))

    async def implementing():
        await entered.wait()
        try:
            ensure_verification_dispatch_allowed(assignment("Check behavior"))
        finally:
            inspected.set()

    await asyncio.gather(repairing(), implementing())
    ensure_verification_dispatch_allowed(assignment("Check behavior"))


async def test_native_repair_resume_rejects_extra_review_without_repeating_a_write():
    effects = []
    consultations = []

    async def write_file():
        """Save the actual repair once."""
        effects.append("repaired")
        return "Repair saved."

    async def ask_user():
        """Await a decision about the remaining dependency."""
        answer = interrupt({"kind": "dependency_question"})
        return str(answer)

    async def start_agent_task():
        """Request another reviewer after the repair."""
        try:
            ensure_verification_dispatch_allowed(assignment("Review changes"))
        except ServiceError as error:
            return error.message
        consultations.append("duplicate review")
        return "Started another review."

    model = ObservedModel(
        responses=[
            tool_call("write_file", "saved-write"),
            tool_call("ask_user", "saved-question"),
            tool_call("start_agent_task", "duplicate-review"),
            AIMessage(content="Repair and evidence are ready for the pipeline."),
        ]
    )
    graph = runner_graph(
        model,
        None,
        [
            StructuredTool.from_function(coroutine=tool)
            for tool in (write_file, ask_user, start_agent_task)
        ],
    )
    config = {"configurable": {"thread_id": "repair-verification-scope"}}
    paused = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Repair the reported defect.")],
            "reports": {},
            "checks": CHECKS,
        },
        config,
    )
    assert paused["__interrupt__"][0].value == {"kind": "dependency_question"}
    assert effects == ["repaired"]
    ensure_verification_dispatch_allowed(assignment("Review changes"))
    resumed = await graph.ainvoke(
        Command(resume={paused["__interrupt__"][0].id: "Use the existing dependency."}), config
    )
    assert not resumed.get("__interrupt__")
    assert effects == ["repaired"]
    assert consultations == []
    assert "return existing evidence" in str(model.calls[-1])
    assert len(model.calls) == 4
    ensure_verification_dispatch_allowed(assignment("Review changes"))
