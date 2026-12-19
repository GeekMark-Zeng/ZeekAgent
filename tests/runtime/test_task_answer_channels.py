"""A leaf's human answer is durable without replacing its coordinator result."""

import asyncio
import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_task_answer_publication import answers
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import task_view
from zeekagent.adapters.engines.runtime.agent.internal.tasks.task_results import task_result
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.execution_repository import get_invocation


@pytest.mark.parametrize("separate_answer", [True, False])
async def test_analysis_preserves_answer_and_handoff_without_extra_generation(
    execution, tmp_path, separate_answer
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    run = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, run.development_id)
    child_calls = 0
    summary = "No source changes requested; the supplied interface has one entry point."
    answer = "The proposed interface is small enough to keep together."

    async def respond(payload):
        nonlocal child_calls
        if "Do not assume access to the parent conversation" in json.dumps(payload["messages"][0]):
            child_calls += 1
            assert child_calls == 1
            if separate_answer:
                return json_stream({"summary": summary, "user_answer": answer})
            return chat_stream().replace("Hello", answer)
        tasks = await repository.list()
        if not tasks:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Assess interface",
                            "purpose": "analysis",
                            "task": "Assess the supplied interface without reading files.",
                            "context": "The user's reply language is English.",
                            "read_paths": [],
                            "requested_capabilities": [],
                            "acceptance_criteria": [
                                "Explain whether splitting the interface is useful."
                            ],
                        },
                    )
                ]
            )
        task = tasks[0]
        if task.status == "succeeded":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        if task.status == "accepted":
            return chat_stream()
        assert task.status not in {"failed", "unknown"}, task
        return tool_stream(
            [
                (
                    "wait_agent_tasks",
                    {
                        "after_cursor": (await repository.events(0))["cursor"],
                        "timeout_seconds": 5,
                    },
                )
            ]
        )

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("answer-channels")), 40)
    await finish_background_run(runs, driver, run.id)
    assert (await runs.get(run.id)).status == "succeeded"
    (task,) = await repository.list()
    assert task.status == "accepted"
    assert task.baseline_snapshot_id is None
    assert task.execution_binding["tools"] == ["report_agent_blocked"]
    assert child_calls == 1
    async with runs.database.engine.connect() as connection:
        saved = await get_invocation(connection, task.invocation_id)
    assert saved.status == "succeeded"
    if separate_answer:
        assert saved.structured_result == {"summary": summary, "user_answer": answer}
        assert task.result["structured_result"] == {"summary": summary}
        assert task.result["summary"] == summary
    else:
        assert saved.summary == answer
        assert saved.structured_result == {"summary": answer, "user_answer": answer}
        assert task.result["structured_result"] == {"summary": answer}
    (published,) = await answers(runs.database, session, task.invocation_id)
    assert published["content_blocks"][0]["text"] == answer
    assert published["content_blocks"][0]["data"]["source"] == "model"
    recovered = task_result(saved, session)
    assert task.result["user_output"]["available"] is True
    assert task.result["user_output"]["source"] == "model"
    assert recovered["user_output"] == task.result["user_output"]
    if separate_answer:
        assert task_view(task)["user_output"] == task.result["user_output"]
    else:
        events = (await repository.events(0))["events"]
        completed = [event for event in events if event["status"] in {"succeeded", "accepted"}]
        assert completed
        assert all(event["user_output"] == task.result["user_output"] for event in completed)
    assert recovered["summary"] == task.result["summary"]
    assert recovered.get("structured_result") == task.result.get("structured_result")
