"""An unaccepted result cannot trigger endless premature final model responses."""

import asyncio

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.runs import RunInputCreate


async def test_main_pauses_repeated_unaccepted_finals_and_resumes_to_explicit_acceptance(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    configuration = await runs.configuration(accepted.id)
    repository = AgentTaskRepository(runs.database, configuration.development_id)
    task = await repository.create(
        "already-finished-child",
        AgentTaskContract(
            task="Inspect the existing implementation",
            acceptance_criteria=["The coordinator must review and accept the result"],
            title="Focused task",
            purpose="analysis",
        ),
        accepted.id,
        accepted.generation,
    )
    await repository.change(task.id, task.revision, status="succeeded")

    async def premature_final(payload):
        assert len(requests) < 8, "Repeated premature finals must pause before further model cost."
        return chat_stream()

    transport(execution, premature_final)
    await asyncio.wait_for(driver.execute(await runs.claim("premature-final")), 30)
    run = await runs.get(accepted.id)
    assert run.status == "waiting_input"
    assert len(requests) <= 3
    assert (await repository.get(task.id)).status == "succeeded"
    questions = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(questions.items) == 1
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=run.generation,
            input={
                "content_blocks": [
                    {"type": "text", "text": "Review and explicitly accept the existing result."}
                ]
            },
        ),
        run.version,
        "coordination-guidance",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)
    resumed_calls = []

    async def finish(payload):
        if "task_constraint" in str(payload.get("response_format", {})):
            return json_stream(decision("question"))
        resumed_calls.append(payload)
        assert "Review and explicitly accept" in str(payload["messages"])
        current = await repository.get(task.id)
        if current.status == "accepted":
            return chat_stream()
        return tool_stream(
            [
                (
                    "reply_agent_task",
                    {
                        "task_id": task.id,
                        "expected_revision": current.revision,
                        "action": "accept",
                    },
                )
            ]
        )

    transport(execution, finish)
    await asyncio.wait_for(driver.execute(await runs.claim("coordination-guidance")), 30)
    assert (await runs.get(run.id)).status == "succeeded"
    assert (await repository.get(task.id)).status == "accepted"
    assert len(resumed_calls) == 2
    assert len(await repository.list()) == 1


async def test_main_corrects_repeated_finals_before_interrupting_the_user(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    configuration = await runs.configuration(accepted.id)
    repository = AgentTaskRepository(runs.database, configuration.development_id)
    task = await repository.create(
        "finished-review",
        AgentTaskContract(
            task="Review implementation",
            acceptance_criteria=["Accept the evidence"],
            title="Focused task",
            purpose="analysis",
        ),
        accepted.id,
        accepted.generation,
    )
    await repository.change(task.id, task.revision, status="succeeded")

    async def correct_after_guidance(payload):
        current = await repository.get(task.id)
        if len(requests) < 3 or current.status == "accepted":
            return chat_stream()
        assert "Change the coordination strategy" in str(payload["messages"])
        return tool_stream(
            [
                (
                    "reply_agent_task",
                    {"task_id": task.id, "expected_revision": current.revision, "action": "accept"},
                )
            ]
        )

    transport(execution, correct_after_guidance)
    await asyncio.wait_for(driver.execute(await runs.claim("correct-before-question")), 30)
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert (await repository.get(task.id)).status == "accepted"
    questions = await RunCollectionService(runs.database).page(
        accepted.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    assert not questions.items
