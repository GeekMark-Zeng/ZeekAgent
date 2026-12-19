"""Malformed execution calls cannot masquerade as completion or replay successful effects."""

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from zeekagent.adapters.engines.langgraph.verification.verification_output import ReportOutputFormat
from zeekagent.domain.task_reports import DeliveryReport


@tool
def read_file(path: str) -> str:
    """Read a relative source file."""
    raise AssertionError("The repair test must not execute any tool.")


def malformed():
    return AIMessage(
        content="",
        invalid_tool_calls=[
            {
                "name": "read_file",
                "args": '{"path">src/physics.js</parameter>',
                "id": "broken-read",
                "error": "invalid JSON",
            }
        ],
    )


@pytest.mark.parametrize("structured_exception", [False, True])
async def test_report_adapter_does_not_return_empty_completion_for_invalid_execution_call(
    structured_exception,
):
    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Continue the same assignment.")],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            if structured_exception:
                from langchain.agents.structured_output import StructuredOutputValidationError

                raise StructuredOutputValidationError(
                    "DeliveryReport", ValueError("JSON"), malformed()
                )
            return ModelResponse(result=[malformed()])
        assert calls == 2
        assert actual.tools == [read_file]
        assert "not executed" in str(actual.messages[-1].content)
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "read_file",
                            "args": {"path": "src/physics.js"},
                            "id": "corrected-read",
                        }
                    ],
                )
            ]
        )

    response = await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert calls == 2
    assert response.result[-1].tool_calls[0]["args"] == {"path": "src/physics.js"}
    assert response.structured_response is None


async def test_argument_repair_retains_long_pending_arguments_and_json_error_position():
    import json

    raw = '{"path": "' + "segment/" * 300 + 'target.js", "missing": }'
    with pytest.raises(json.JSONDecodeError) as original_error:
        json.loads(raw)
    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Continue the pending read.")],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(
                result=[
                    AIMessage(
                        content="",
                        invalid_tool_calls=[
                            {"name": "read_file", "args": raw, "id": "long-pending"}
                        ],
                    )
                ]
            )
        feedback = str(actual.messages[-1].content)
        (pending,) = json.loads(feedback.split("\n", 1)[1])
        assert pending["arguments"] == raw
        assert pending["parse_error"] == {
            "message": original_error.value.msg,
            "line": original_error.value.lineno,
            "column": original_error.value.colno,
        }
        assert actual.tools == [read_file]
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "read_file", "args": {"path": "target.js"}, "id": "corrected"}
                    ],
                )
            ]
        )

    response = await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert calls == 2
    assert response.result[-1].tool_calls[0]["args"] == {"path": "target.js"}


@pytest.mark.parametrize(
    "raw,reason",
    [
        ('{"path":"file.js"}', "provider marked this call invalid"),
        ("1" * 5000, "parser safety boundary"),
    ],
    ids=["provider_invalid_object", "parser_safety"],
)
async def test_unexpected_provider_arguments_still_reach_bounded_repair(raw, reason):
    import json

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Continue the pending read.")],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(
                result=[
                    AIMessage(content="", invalid_tool_calls=[{"name": "read_file", "args": raw}])
                ]
            )
        (pending,) = json.loads(str(actual.messages[-1].content).split("\n", 1)[1])
        assert pending["arguments"] == raw
        assert reason in pending["parse_error"]["message"]
        assert actual.tools == [read_file]
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "read_file", "args": {"path": "file.js"}, "id": "corrected"}
                    ],
                )
            ]
        )

    response = await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert calls == 2
    assert response.result[-1].tool_calls[0]["args"] == {"path": "file.js"}


async def test_repair_retains_completed_tool_receipts_without_reissuing_them():
    written = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "write_file",
                "args": {"path": "saved.js", "content": "saved"},
                "id": "done",
            }
        ],
    )
    receipt = ToolMessage(content="saved once", tool_call_id="done")
    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Continue."), written, receipt],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(result=[malformed()])
        assert receipt in actual.messages
        assert actual.messages.count(written) == 1
        assert "Do not repeat completed" in str(actual.messages[-1].content)
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "read_file",
                            "args": {"path": "saved.js"},
                            "id": "corrected-read",
                        }
                    ],
                )
            ]
        )

    response = await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert calls == 2
    assert [call["name"] for call in response.result[-1].tool_calls] == ["read_file"]


async def test_invalid_call_recovery_exhaustion_returns_actionable_bounded_failure():
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime import failure_diagnostics

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Continue.")],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        return ModelResponse(result=[malformed()])

    with pytest.raises(failure_diagnostics.StructuredStageFailure) as caught:
        await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert calls == 3
    assert caught.value.diagnostic.code == "model_tool_arguments_invalid"
    assert caught.value.diagnostic.details["argument_retries"] == 2
    assert caught.value.diagnostic.details["tools_executed"] is False


async def test_argument_repair_cannot_silently_drop_one_of_two_pending_calls():
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime import failure_diagnostics

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Inspect both pending files.")],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            output = malformed()
            output.invalid_tool_calls.append(
                {"name": "read_file", "args": '{"path":', "id": "second-pending"}
            )
            return ModelResponse(result=[output])
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "read_file", "args": {"path": "one.js"}, "id": "one"}],
                )
            ]
        )

    with pytest.raises(failure_diagnostics.StructuredStageFailure) as caught:
        await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert calls == 3
    assert caught.value.diagnostic.code == "model_tool_arguments_invalid"


async def test_mixed_valid_and_invalid_calls_do_not_regenerate_the_valid_write():
    output = malformed()
    output.tool_calls = [{"name": "write_file", "args": {"path": "a.py"}, "id": "write-once"}]
    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Continue.")],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        return ModelResponse(result=[output])

    response = await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert calls == 1
    assert response.result[-1].tool_calls == output.tool_calls


async def test_native_checkpoint_after_argument_repair_does_not_repeat_completed_write(tmp_path):
    from langchain.agents import create_agent
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command, interrupt

    from tests.runtime.test_repair_coordination import ObservedModel
    from tests.runtime.test_task_delivery import delivery

    writes = []

    @tool
    def write_file(path: str, content: str) -> str:
        """Write one owned file."""
        writes.append(path)
        (tmp_path / path).write_text(content, encoding="utf-8")
        return "saved once"

    @tool("read_file")
    def pending_read(path: str) -> str:
        """Read the saved file after a durable user answer."""
        interrupt({"kind": "test_confirmation"})
        return (tmp_path / path).read_text(encoding="utf-8")

    model = ObservedModel(
        profile={"tool_calling": True},
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "write_file",
                        "args": {"path": "saved.js", "content": "kept"},
                        "id": "saved",
                    }
                ],
            ),
            malformed(),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "read_file",
                        "args": {"path": "saved.js"},
                        "id": "pending-read",
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "DeliveryReport",
                        "args": delivery(),
                        "id": "completed-report",
                    }
                ],
            ),
        ],
    )
    graph = create_agent(
        model,
        tools=[write_file, pending_read],
        response_format=DeliveryReport,
        middleware=[ReportOutputFormat(DeliveryReport)],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "argument-recovery"}}
    paused = await graph.ainvoke({"messages": [HumanMessage(content="Save and inspect.")]}, config)
    assert paused["__interrupt__"]
    assert writes == ["saved.js"]
    completed = await graph.ainvoke(Command(resume=True), config)
    assert completed["structured_response"]["status"] == "ready"
    assert writes == ["saved.js"]
    assert (tmp_path / "saved.js").read_text(encoding="utf-8") == "kept"
    assert len(model.calls) == 4


async def test_argument_repair_does_not_retry_user_cancellation():
    import asyncio

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Continue.")],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert calls == 1


@pytest.mark.parametrize("repair_outcome", ["unrelated_write", "premature_report"])
async def test_argument_correction_cannot_introduce_an_unrelated_write_or_final_report(
    repair_outcome,
):
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime import failure_diagnostics

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Inspect the file.")],
        tools=[read_file],
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(result=[malformed()])
        assert actual.tools == [read_file]
        if repair_outcome == "premature_report":
            from tests.runtime.test_task_delivery import delivery

            return ModelResponse(
                result=[AIMessage(content="Done")],
                structured_response=DeliveryReport.model_validate(delivery()),
            )
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "write_file",
                            "args": {"path": "saved.js", "content": "overwrite"},
                            "id": "unrelated",
                        }
                    ],
                )
            ]
        )

    with pytest.raises(failure_diagnostics.StructuredStageFailure) as caught:
        await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert caught.value.diagnostic.code == "model_tool_arguments_invalid"
    assert calls == 3


def test_compact_task_feedback_exposes_protocol_failure_instead_of_report_length_guess():
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import task_view
    from zeekagent.domain.agent_tasks import AgentTask, AgentTaskContract

    task = AgentTask(
        id="child",
        development_id="dev",
        run_id="run",
        generation=1,
        logical_key="child",
        status="failed",
        contract=AgentTaskContract(
            task="Implement.",
            acceptance_criteria=["Works"],
            title="Focused task",
            purpose="analysis",
        ),
        result={
            "error": {
                "code": "model_tool_arguments_invalid",
                "message": "Arguments were not executed.",
                "details": {"failure_stage": "tool_arguments", "recovery": "resume_same_task"},
            }
        },
    )
    view = task_view(task)
    assert view["failure"] == {
        "code": "model_tool_arguments_invalid",
        "message": "Arguments were not executed.",
        "stage": "tool_arguments",
        "recovery": "resume_same_task",
    }
    assert "resume" in view["allowed_actions"]
