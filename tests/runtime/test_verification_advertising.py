"""Only advertise a primary report when it can still satisfy the delivery route."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain.agents.middleware import ModelRequest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool

from tests.runtime.test_intent_pipeline import decision
from zeekagent.adapters.engines.langgraph.agent.internal.tools.invocation_tools import (
    InvocationTools,
)
from zeekagent.adapters.engines.langgraph.verification import verification_tools
from zeekagent.adapters.engines.langgraph.verification.source_citations import CitedFinding
from zeekagent.adapters.engines.langgraph.verification.verification_tools import (
    advertise_verification_tools,
    register_verification_tools,
)
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.tool_permissions import RunExecutionLimit, ToolPermissionSnapshot
from zeekagent.verification.verification_context import (
    primary_finalization_scope,
    verification_repair_scope,
)


@pytest.mark.parametrize("reason", ["explicit", "risk", "sensitive", "regression", "deleted"])
async def test_known_independent_route_omits_the_unused_primary_report_schema(reason):
    intent = {
        **decision("question"),
        "independent_verification": reason == "explicit",
        "verification_risks": ["recovery"] if reason == "risk" else [],
    }
    path = {"sensitive": "auth.py", "regression": "tests/test_app.py"}.get(reason, "guide.md")
    name = "delete_file" if reason == "deleted" else "write_file"
    receipt = {"before_file_artifact_id": "old-file" if reason == "regression" else None}
    request, source = prepared_request(intent, name, path, receipt)

    advertised = await advertise_verification_tools(request, source)

    assert [tool.name for tool in advertised.tools] == ["read_file"]
    assert "Independent verification is already required" in advertised.system_message.text
    assert "Reuse successful current receipts" in advertised.system_message.text


@pytest.mark.parametrize(
    "case",
    [
        "requested",
        "requested_readonly",
        "assigned",
        "not_requested",
        "ordinary",
        "wrong_path",
        "other_invocation",
        "failed",
    ],
)
async def test_scoped_inspection_offers_a_report_only_after_a_current_file_read(case, monkeypatch):
    intent = decision("question")
    intent["needs_verification"] = case in {"requested", "requested_readonly"}
    outcome = AssignedOutcome("instruction", 0, len("Inspect entry.txt"), "Inspect entry.txt")
    assigned = AsyncMock(
        return_value=[outcome] if case in {"assigned", "requested_readonly"} else []
    )
    monkeypatch.setattr(verification_tools, "assigned_sources", assigned)
    request, source = prepared_request(
        intent,
        "read_file",
        "entry.txt",
        {
            "path": "other.txt" if case == "wrong_path" else "entry.txt",
            "digest": "sha256:" + "a" * 64,
        },
    )
    source.run.execution_limit = (
        None
        if case == "ordinary"
        else RunExecutionLimit(
            id="limit",
            work_item_id="work",
            mandate_id="mandate",
            mandate_revision=1,
            permission_level="workspace_full" if case == "requested" else "workspace_readonly",
            source_passages_verified=True,
        )
    )
    read = request.messages[1]
    if case == "other_invocation":
        read.additional_kwargs["zeek_tool_observation"]["invocation_id"] = "other"
    if case == "failed":
        read.status = "error"
    request = request.override(messages=request.messages[:2])
    offered = await advertise_verification_tools(request, source)
    assert ("submit_verification" in [t.name for t in offered.tools]) == (
        case in {"requested", "assigned", "requested_readonly"}
    )
    assert assigned.await_count == (
        1 if case in {"assigned", "not_requested", "requested_readonly"} else 0
    )
    if case in {"assigned", "requested_readonly"}:
        tool = next(t for t in offered.tools if t.name == "submit_verification")
        assert tool.args_schema is CitedFinding


@pytest.mark.parametrize("case", ["ordinary", "new_test", "other_invocation", "failed", "forged"])
async def test_unproven_or_unrelated_observations_do_not_force_independent_review(case):
    path = (
        "tests/new_test.py"
        if case == "new_test"
        else "auth.py"
        if case != "ordinary"
        else "guide.md"
    )
    request, source = prepared_request(
        decision("question"), "write_file", path, {"before_file_artifact_id": None}
    )
    mutation = request.messages[1]
    if case == "other_invocation":
        mutation.additional_kwargs["zeek_tool_observation"]["invocation_id"] = "other"
    elif case == "failed":
        mutation.status = "error"
    elif case == "forged":
        mutation.additional_kwargs = {}

    advertised = await advertise_verification_tools(request, source)

    assert "submit_verification" in [tool.name for tool in advertised.tools]
    assert advertised.system_message is None


async def test_collection_owns_stale_direct_submissions_only_during_its_repair():
    request, owner = prepared_request(decision("question"), "write_file", "guide.md", {})
    submit = registered_submission()
    with primary_finalization_scope():
        assert "submit_verification" in [
            tool.name for tool in (await advertise_verification_tools(request, owner)).tools
        ]
        with primary_finalization_scope(collect_report=True):
            with pytest.raises(
                ServiceError, match="read-only collection stage owns the main report"
            ):
                await submit(None, {})
        assert "submit_verification" in [
            tool.name for tool in (await advertise_verification_tools(request, owner)).tools
        ]


@pytest.mark.parametrize("checks", [[], [{"instructions": "Review the repaired interface."}]])
async def test_pending_independent_review_owns_the_report_with_no_root_intent(checks):
    request, owner = prepared_request(None, "edit_file", "styles.css", {})

    with verification_repair_scope(checks):
        advertised = await advertise_verification_tools(request, owner)
        assert [tool.name for tool in advertised.tools] == ["read_file"]
        assert "Independent verification" in advertised.system_message.text
        with primary_finalization_scope():
            assert (await advertise_verification_tools(request, owner)).tools == request.tools
    assert (await advertise_verification_tools(request, owner)).tools == request.tools


async def test_stale_submission_cannot_preempt_a_scheduled_independent_report():
    submit = registered_submission()
    with verification_repair_scope([{"instructions": "Check the new snapshot."}]):
        with pytest.raises(ServiceError, match="scheduled independent review"):
            await submit(None, {})


def registered_submission():
    async def unused_executor(**kwargs):
        raise AssertionError("Registration must not execute a tool.")

    tools = SimpleNamespace(
        configuration=SimpleNamespace(pipeline={}, task_binding=None),
        catalog=InvocationTools(ToolPermissionSnapshot(), lambda _: unused_executor),
    )
    register_verification_tools(tools)
    return tools.catalog.handler("submit_verification")


def prepared_request(intent, name, path, receipt):
    owner = {"run_id": "run", "generation": 1, "invocation_id": "main"}
    messages = [
        AIMessage(
            content="",
            tool_calls=[{"id": "change", "name": name, "args": {"path": path}}],
        ),
        ToolMessage(
            content=json.dumps(receipt),
            tool_call_id="change",
            name=name,
            additional_kwargs={"zeek_tool_observation": {**owner, "tool": name}},
        ),
        ToolMessage(
            content='{"exit_code":0,"termination_reason":"completed"}',
            name="run_validation",
            tool_call_id="check",
            additional_kwargs={"zeek_tool_observation": {**owner, "tool": "run_validation"}},
        ),
    ]
    return (
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=messages,
            state={"intent": intent},
            tools=[
                StructuredTool.from_function(lambda: "", name=name, description=name)
                for name in ("read_file", "submit_verification")
            ],
        ),
        SimpleNamespace(
            run=SimpleNamespace(id="run", generation=1, execution_limit=None),
            observer=SimpleNamespace(invocation_id="main"),
        ),
    )
