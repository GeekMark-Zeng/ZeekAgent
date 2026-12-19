"""Review loops synthesize retained evidence instead of indefinitely rereading sources."""

import json

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import AgentState, ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.graph import END, START, StateGraph

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_repair_coordination import ObservedModel
from tests.runtime.test_skills import system_text
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_failures import TaskModelFailure
from zeekagent.adapters.engines.langgraph.verification.review_progress import (
    REVIEW_REPEATED_CYCLES,
    ReviewProgressMiddleware,
    review_facts,
)
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.output_rates import ModelOutputPerformance
from zeekagent.domain.runs import Usage
from zeekagent.domain.serialization import content_digest


async def test_formal_reviewer_can_complete_supported_report_at_synthesis_boundary(
    execution, tmp_path
):
    execution[1].settings.working_copies.include = ["file.txt", "guide.md"]
    session = await configure(execution, tmp_path)
    calls = 0
    boundaries = []
    implemented = False
    requirement = "Deliver a reviewed guide."
    supported_report = report(dependencies=["guide.md"])
    supported_report["acceptance_items"] = [
        {
            "requirement": requirement,
            "status": "passed",
            "evidence_kind": "inspection",
            "evidence": "The guide was read and contains the requested reviewed instructions.",
            "dependency_paths": ["guide.md"],
            "process_ids": [],
        }
    ]

    async def respond(payload):
        nonlocal calls, implemented
        if schema_name(payload) == "IntentDecision":
            return json_stream(
                {
                    **decision(),
                    "acceptance_outcomes": [
                        {
                            "requirement": requirement,
                            "kind": "documentation",
                            "viewports": [],
                            "persistent": False,
                        }
                    ],
                }
            )
        if schema_name(payload) == "VerificationReport":
            calls += 1
            if "Review synthesis boundary" in system_text(payload):
                boundaries.append(payload)
                assert {tool["function"]["name"] for tool in payload.get("tools", [])} <= {
                    "VerificationReport"
                }
                return tool_stream([("VerificationReport", supported_report)])
            if calls > 16:
                return tool_stream([("VerificationReport", supported_report)])
            return tool_stream([("read_file", {"path": "guide.md", "max_lines": 20 + calls})])
        if not implemented:
            implemented = True
            return tool_stream([("write_file", {"path": "guide.md", "content": "Reviewed guide."})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert len(boundaries) == 1
    assert calls == REVIEW_REPEATED_CYCLES + 1
    evidence = next(phase for phase in run.phases if phase.phase == "verify").details["reports"][
        "review"
    ]
    assert evidence["report"]["status"] == "passed"
    assert evidence["report"]["dependency_paths"] == ["guide.md"]


async def reviewer_journal(execution):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("review-facts")
    invocation = await driver.journal.begin_invocation(
        run.id, run.generation, "fixed-review", kind="subagent", agent_ref="builtin:code-reviewer"
    )
    return runs, driver, invocation


async def record_output(driver, invocation, key, output_tokens=1, *, failed=False):
    attempt = await driver.journal.begin_attempt(invocation.id, key, kind="model")
    await ContextService(driver.journal.database).capture(
        attempt.id,
        model_ref=None,
        message_sources=[],
        memory_sources=[],
        input_digest=content_digest({"attempt": key}),
        estimated_tokens=1,
        diagnostics=[],
    )
    await driver.journal.finish_attempt(
        attempt.id,
        "failed" if failed else "succeeded",
        usage=Usage(output_tokens=output_tokens, source="provider"),
        output_performance=ModelOutputPerformance(
            duration_ms=1, output_tokens=output_tokens, source="provider"
        ),
    )


async def test_large_token_usage_does_not_close_a_productive_review(execution):
    runs, driver, invocation = await reviewer_journal(execution)
    messages = [HumanMessage(content="Check the implementation and affected caller.")]
    for index in range(18):
        await record_output(driver, invocation, f"productive-evidence-{index}", 200_000)
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": str(index),
                            "name": "read_file",
                            "args": {"path": "caller.py", "max_lines": index + 1},
                        }
                    ],
                ),
                ToolMessage(
                    content=f"New source evidence through line {index + 1}.",
                    tool_call_id=str(index),
                ),
            ]
        )
    tools = [{"name": "read_file"}]
    middleware = ReviewProgressMiddleware(runs.database, invocation.id)

    async def handler(request):
        assert request.tools == tools
        assert "Review synthesis boundary" not in str(request.system_message)
        return ModelResponse(result=[AIMessage(content="Continue checking the affected caller.")])

    result = await middleware.awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=messages,
            tools=tools,
        ),
        handler,
    )
    assert result.result[0].text == "Continue checking the affected caller."


def repeated_read_messages():
    messages = [HumanMessage(content="Review the fixed input.")]
    for index in range(REVIEW_REPEATED_CYCLES):
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {"id": str(index), "name": "read_file", "args": {"path": "source.py"}}
                    ],
                ),
                ToolMessage(content="Unchanged source.", tool_call_id=str(index)),
            ]
        )
    return messages


def validation_messages(tool, *, changed=None, truncated=False, exit_code=0):
    messages = [HumanMessage(content="Verify the fixed input and preserve existing evidence.")]
    for index in range(REVIEW_REPEATED_CYCLES):
        result = {
            "process_id": f"process-{index}",
            "operation_id": f"operation-{index}",
            "created_at": f"time-{index}",
            "status": "exited",
            "exit_code": exit_code,
            "termination_reason": "completed",
            "validation_snapshot_id": f"snapshot-{index}",
            "validation_snapshot_digest": "sha256:" + "1" * 64,
            "stdout_artifact_id": f"stdout-{index}",
            "stdout": "Check failed." if exit_code else "All checks passed.",
            "stdout_truncated": truncated,
            "stderr_artifact_id": None,
        }
        if tool == "run_browser":
            result["browser"] = {
                "backend": "playwright_sdk",
                "steps": [
                    {"tool": "browser_verify_expression", "status": "success", "text": "true"}
                ],
                "assertions": 1,
                "security": {"all_appcontainer": True},
            }
        if changed == "inputs":
            result["validation_snapshot_digest"] = "sha256:" + str(index) * 64
        elif changed == "output":
            result["stdout"] = f"Observed state {index}."
        elif changed == "browser":
            result["browser"]["steps"][0]["text"] = f"Observed state {index}."
        elif changed == "image":
            result["browser"]["steps"][0]["artifacts"] = [
                {"artifact_id": f"image-{index}", "digest": "sha256:" + str(index) * 64}
            ]
        arguments = {"program": "node", "argv": ["--test", "src/check.js"], "input_paths": ["src"]}
        if tool == "run_browser":
            arguments = {
                "entry_path": "src/index.html",
                "input_paths": ["src"],
                "calls": [
                    {"tool": "browser_verify_expression", "arguments": {"function": "() => true"}}
                ],
            }
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[{"id": str(index), "name": tool, "args": arguments}],
                ),
                ToolMessage(
                    content=json.dumps(result),
                    tool_call_id=str(index),
                    name=tool,
                    status="error" if exit_code else "success",
                ),
            ]
        )
    return messages


@pytest.mark.parametrize("tool", ["run_validation", "run_browser"])
@pytest.mark.parametrize("exit_code", [0, 1])
async def test_only_unchanged_failed_checks_converge_while_fresh_successful_trials_stay_open(
    execution, tool, exit_code
):
    runs, driver, invocation = await reviewer_journal(execution)
    await record_output(driver, invocation, "retained-validation")
    original = validation_messages(tool, exit_code=exit_code)

    async def handler(request):
        assert request.tools == ([] if exit_code else [{"name": tool}])
        assert ("Review synthesis boundary" in str(request.system_message)) is bool(exit_code)
        assert request.messages == original
        return ModelResponse(result=[AIMessage(content="Conclude from the retained evidence.")])

    await ReviewProgressMiddleware(runs.database, invocation.id).awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]), messages=original, tools=[{"name": tool}]
        ),
        handler,
    )


@pytest.mark.parametrize(
    "tool,changed,truncated",
    [
        ("run_validation", "inputs", False),
        ("run_validation", "output", False),
        ("run_browser", "browser", False),
        ("run_browser", "image", False),
        ("run_validation", None, True),
    ],
)
async def test_new_or_incompletely_observed_validation_evidence_keeps_review_open(
    execution, tool, changed, truncated
):
    runs, driver, invocation = await reviewer_journal(execution)
    await record_output(driver, invocation, "new-validation")
    tools = [{"name": tool}]

    async def handler(request):
        assert request.tools == tools
        assert "Review synthesis boundary" not in str(request.system_message)
        return ModelResponse(result=[AIMessage(content="Inspect the new evidence.")])

    await ReviewProgressMiddleware(runs.database, invocation.id).awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=validation_messages(tool, changed=changed, truncated=truncated, exit_code=1),
            tools=tools,
        ),
        handler,
    )


@pytest.mark.parametrize("changing_reason", [False, True])
async def test_repeated_pre_dispatch_schema_failures_converge_without_limiting_new_evidence(
    execution, changing_reason
):
    runs, driver, invocation = await reviewer_journal(execution)
    await record_output(driver, invocation, "invalid-browser-envelope")
    messages = []
    for index in range(REVIEW_REPEATED_CYCLES):
        field = f"field_{index}" if changing_reason else "tool"
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": str(index),
                            "name": "run_browser",
                            "args": {"calls": [{"arguments": {"function": f"() => {index}"}}]},
                        }
                    ],
                ),
                ToolMessage(
                    content=f"Invalid tool arguments:\n- calls.{index}: Value error, Missing "
                    f"required field {field}. No action was executed.\n"
                    "Correct the arguments and retry.",
                    tool_call_id=str(index),
                    name="run_browser",
                    status="error",
                ),
            ]
        )

    async def handler(request):
        assert request.tools == ([{"name": "run_browser"}] if changing_reason else [])
        assert request.messages == messages
        return ModelResponse(result=[AIMessage(content="The browser check remains incomplete.")])

    await ReviewProgressMiddleware(runs.database, invocation.id).awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=messages,
            tools=[{"name": "run_browser"}],
        ),
        handler,
    )


async def test_native_checkpoint_recovery_does_not_restart_stalled_review_synthesis(execution):
    runs, driver, invocation = await reviewer_journal(execution)
    await record_output(driver, invocation, "retained-evidence")
    attempts = 0

    def build():
        middleware = ReviewProgressMiddleware(runs.database, invocation.id)

        async def conclude(state):
            async def handler(request):
                nonlocal attempts
                attempts += 1
                await record_output(driver, invocation, "interrupted-report", failed=True)
                raise TaskModelFailure(
                    Diagnostic(
                        code="model_stream_failed",
                        severity="error",
                        message="Interrupted report stream.",
                    )
                )

            await middleware.awrap_model_call(
                ModelRequest(
                    model=FakeListChatModel(responses=[]), messages=state["messages"], state=state
                ),
                handler,
            )

        graph = StateGraph(AgentState)
        graph.add_node("conclude", conclude)
        graph.add_edge(START, "conclude")
        graph.add_edge("conclude", END)
        return graph.compile(checkpointer=driver.connections.saver)

    config = {"configurable": {"thread_id": "review-convergence-checkpoint"}}
    first = build()
    with pytest.raises(TaskModelFailure, match="Interrupted report stream"):
        await first.ainvoke({"messages": repeated_read_messages()}, config)
    checkpoint = await first.aget_state(config)
    assert checkpoint.next == ("conclude",)
    context = await ContextService(runs.database).get(invocation_id=invocation.id)
    assert context.attempt_id
    restored = build()
    with pytest.raises(TaskModelFailure) as failure:
        await restored.ainvoke(None, config)
    assert failure.value.diagnostic.code == "review_progress_exhausted"
    assert failure.value.diagnostic.details["review_complete"] is False
    assert attempts == 1
    assert (await review_facts(runs.database, [invocation.id])).model_calls == 2
    assert (await restored.aget_state(config)).values["messages"] == checkpoint.values["messages"]


async def test_call_synthesis_preserves_blocked_report_and_bounded_format_repair(execution):
    runs, driver, invocation = await reviewer_journal(execution)
    await record_output(driver, invocation, "retained-evidence")
    original_context = await ContextService(runs.database).get(invocation_id=invocation.id)
    middleware = ReviewProgressMiddleware(
        runs.database, invocation.id, report_name="VerificationReport"
    )
    retained = [*repeated_read_messages(), AIMessage(content="Confirmed defect at source.py:7.")]
    state = {"messages": retained}
    value = {
        **report("blocked", dependencies=["source.py"]),
        "summary": "Reviewed source.py; caller.py remains unreviewed.",
        "findings": ["Confirmed defect at source.py:7."],
    }
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        assert request.tools == []
        assert "repeated_unchanged_observations" in str(request.system_message)
        assert request.model_settings == {"max_tokens": 8192}
        assert "Confirmed defect" in str(request.messages)
        return ModelResponse(
            result=[
                AIMessage(
                    content=json.dumps({**value, "process_ids": "invalid"} if calls == 1 else value)
                )
            ]
        )

    formatter = VerificationOutputFormat()

    async def format_report(request):
        return await formatter.awrap_model_call(request, handler)

    response = await middleware.awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[], profile={"tool_calling": True}),
            messages=retained,
            state=state,
            tools=[{"name": "read_file"}],
            model_settings={"max_tokens": 8192},
        ),
        format_report,
    )
    assert calls == 2
    assert response.structured_response == value
    marked_context = await ContextService(runs.database).get(invocation_id=invocation.id)
    assert marked_context.version > original_context.version
    mutable = {"version", "updated_at", "diagnostics"}
    assert marked_context.model_dump(exclude=mutable) == original_context.model_dump(
        exclude=mutable
    )
    assert marked_context.diagnostics[-1].code == "review_synthesis_boundary"


async def test_identical_evidence_cycles_trigger_bounded_report_synthesis(execution):
    runs, driver, invocation = await reviewer_journal(execution)
    await record_output(driver, invocation, "retained-read")
    messages = repeated_read_messages()
    middleware = ReviewProgressMiddleware(runs.database, invocation.id)

    async def handler(request):
        assert "repeated_unchanged_observations" in str(request.system_message)
        assert request.tools == []
        return ModelResponse(
            result=[AIMessage(content="Partial review; callers remain unchecked.")]
        )

    result = await middleware.awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=[]), messages=messages), handler
    )
    assert "callers remain unchecked" in result.result[0].text


@pytest.mark.parametrize("after_tool", [True, False])
async def test_old_native_agent_checkpoint_ignores_count_only_guard_without_replaying_tools(
    execution, after_tool
):
    runs, driver, invocation = await reviewer_journal(execution)
    for index in range(18):
        await record_output(driver, invocation, f"old-evidence-{index}")
    context = await ContextService(runs.database).get(invocation_id=invocation.id)
    await ContextService(runs.database).usage(
        context.attempt_id,
        context.usage,
        diagnostics=[
            Diagnostic(
                code="review_synthesis_boundary",
                severity="info",
                message="An old count-only review boundary.",
                details={"reason": "evidence_call_budget", "model_calls": 12},
            )
        ],
    )
    effects = []

    async def read_evidence():
        effects.append("observed")
        return "Retained source at app.py:7."

    tool = StructuredTool.from_function(
        coroutine=read_evidence, name="read_evidence", description="Observe one fixed source."
    )
    model = ObservedModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "read_evidence", "args": {}, "id": "original-tool"}],
            ),
            AIMessage(content="Reviewed assigned source; no unsupported completion claim."),
        ]
    )
    old = create_agent(
        model,
        tools=[tool],
        checkpointer=driver.connections.saver,
        interrupt_after=["tools"] if after_tool else None,
        interrupt_before=None if after_tool else ["model"],
    )
    config = {"configurable": {"thread_id": f"legacy-review-{after_tool}"}}
    await old.ainvoke({"messages": [HumanMessage(content="Review app.py.")]}, config)
    saved = await old.aget_state(config)
    assert saved.next == ("model",)
    assert effects == (["observed"] if after_tool else [])
    prior_model_calls = len(model.calls)
    model.responses = [AIMessage(content="Concluded the retained review. Missing areas: none.")]
    model.i = 0
    current = create_agent(
        model,
        tools=[tool],
        middleware=[ReviewProgressMiddleware(runs.database, invocation.id)],
        checkpointer=driver.connections.saver,
    )
    assert set(old.get_graph().nodes) == set(current.get_graph().nodes)
    result = await current.ainvoke(None, config)
    assert result["messages"][-1].text == "Concluded the retained review. Missing areas: none."
    assert effects == (["observed"] if after_tool else [])
    assert len(model.calls) == prior_model_calls + 1
    assert "Review synthesis boundary" not in str(model.calls[-1])
    if after_tool:
        retained = [message for message in result["messages"] if isinstance(message, ToolMessage)]
        assert len(retained) == 1 and retained[0].tool_call_id == "original-tool"
