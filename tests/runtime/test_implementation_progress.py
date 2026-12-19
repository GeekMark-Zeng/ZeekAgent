"""Repeated identical observations must not consume a run's entire model budget."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.domain.runs import TurnCreate


async def test_unchanged_read_loop_warns_then_waits_for_guidance_instead_of_claiming_completion(
    execution, tmp_path
):
    runs, driver, _, requests, config_path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    document["settings"]["pipeline"] = {"intent": "off", "verification": {"enabled": False}}
    config_path.write_text(json.dumps(document))
    read_requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        read_requests.append(payload)
        if len(read_requests) > 16:
            raise AssertionError("Identical reads should have paused before another model call.")
        return tool_stream([("read_file", {"path": "file.txt"})])

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement the change."}]}),
        "repeat-read",
    )
    await driver.execute(await runs.claim("repeat-read"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "waiting_input"
    assert any(
        "Implementation progress checkpoint" in str(payload["messages"]) for payload in requests
    )
    assert len(read_requests) == 12
    questions = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    assert "same tool calls" in questions.items[0]["prompt"]
    assert not any(phase.phase == "execute" and phase.status == "completed" for phase in run.phases)
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
        RunContinuationService,
    )
    from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
        RunInputService,
    )
    from zeekagent.domain.runs import RunInputCreate

    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=run.generation,
            input={"content_blocks": [{"type": "text", "text": "Explain the concrete blocker."}]},
        ),
        run.version,
        "progress-guidance",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)

    async def finish(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        assert "Explain the concrete blocker" in str(payload["messages"])
        return chat_stream()

    transport(execution, finish)
    await driver.execute(await runs.claim("progress-guidance"))
    assert (await runs.get(run.id)).status == "succeeded"


@pytest.mark.parametrize(
    "progress", ["new_arguments", "new_result", "write", "process", "guidance"]
)
async def test_progress_checkpoint_does_not_interrupt_new_evidence_effects_or_process_polling(
    progress,
):
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import implementation_progress

    messages = [HumanMessage(content="Implement the task.")]
    for index in range(15):
        tool = (
            "write_file"
            if progress == "write"
            else "get_process"
            if progress == "process"
            else "read_file"
        )
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": str(index),
                            "name": tool,
                            "args": {
                                "path": str(index) if progress == "new_arguments" else "app.py"
                            },
                        }
                    ],
                ),
                ToolMessage(
                    content=str(index) if progress == "new_result" else "unchanged",
                    tool_call_id=str(index),
                ),
            ]
        )
        if progress == "guidance" and index == 10:
            messages.append(HumanMessage(content="Inspect the same file again."))
    inputs = SimpleNamespace(request_question=AsyncMock())
    middleware = implementation_progress.ImplementationProgressMiddleware(
        inputs, SimpleNamespace(id="run", generation=1)
    )
    update = await middleware.abefore_model({"messages": messages}, SimpleNamespace())
    assert update["zeek_progress_notice"] == ""
    inputs.request_question.assert_not_called()


@pytest.mark.parametrize("period", [1, 2, 3])
async def test_repeating_failed_edit_cycles_trigger_a_recovery_checkpoint(period):
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import implementation_progress

    messages = [HumanMessage(content="Fix the implementation.")]
    for index in range(6 * period):
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": str(index),
                            "name": "edit_file",
                            "args": {
                                "path": f"file-{index % period}.py",
                                "expected_digest": "outdated",
                            },
                        }
                    ],
                ),
                ToolMessage(
                    content="Read the current file digest before changing it.",
                    tool_call_id=str(index),
                    status="error",
                ),
            ]
        )
    inputs = SimpleNamespace(request_question=AsyncMock())
    middleware = implementation_progress.ImplementationProgressMiddleware(
        inputs, SimpleNamespace(id="run", generation=1)
    )
    update = await middleware.abefore_model({"messages": messages}, SimpleNamespace())
    assert "Implementation progress checkpoint" in update["zeek_progress_notice"]
    inputs.request_question.assert_not_called()
