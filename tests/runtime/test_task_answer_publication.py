"""Task results publish a readable message in the same sealed transaction."""

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_verification_graph import report
from zeekagent.adapters.engines.runtime.agent.internal.tasks.task_results import task_result
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.execution_repository import get_invocation
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view


@pytest.fixture
async def child(execution):
    runs, driver, session, *_ = execution
    run = await accept(runs, session)
    await runs.claim("answer-publication")
    invocation = await driver.journal.begin_invocation(
        run.id,
        run.generation,
        "child",
        kind="subagent",
        task_id="task-result",
    )
    return runs, driver.journal, session, invocation


async def answers(database, session, invocation):
    async with database.engine.connect() as connection:
        rows = (await connection.scalars(message_view(session, invocation_id=invocation))).all()
    return [
        row
        for row in rows
        if any(
            block.get("data", {}).get("kind") == "agent_task_answer"
            for block in row["content_blocks"]
            if isinstance(block.get("data"), dict)
        )
    ]


@pytest.mark.parametrize("human_answer", ["This check needs a browser before it can pass.", None])
async def test_completion_publishes_one_answer_and_preserves_parent_report(child, human_answer):
    runs, journal, session, invocation = child
    evidence = report("blocked")
    value = {**evidence, **({"user_answer": human_answer} if human_answer else {})}
    first = await journal.finish_invocation(
        invocation.id,
        "succeeded",
        evidence["summary"],
        structured_result=value,
    )
    again = await journal.finish_invocation(
        invocation.id,
        "succeeded",
        evidence["summary"],
        structured_result=value,
    )
    assert again == first
    (message,) = await answers(runs.database, session, invocation.id)
    block = message["content_blocks"][0]
    assert message["role"] == "assistant" and message["status"] == "completed"
    assert block["data"]["source"] == ("model" if human_answer else "recorded_result")
    assert block["data"]["report_status"] == "blocked"
    assert block["text"] == (
        human_answer
        or "This task remains blocked. Required evidence or prerequisites are still missing."
    )
    assert task_result(first, session)["structured_result"] == evidence


async def test_failed_publication_rolls_back_the_seal_and_can_retry_once(child, monkeypatch):
    runs, journal, session, invocation = child
    evidence = {**report(), "user_answer": "The assigned check passed."}
    original = HistoryService.record_message

    async def fail(self, *args, **kwargs):
        raise RuntimeError("publication interrupted")

    monkeypatch.setattr(HistoryService, "record_message", fail)
    with pytest.raises(RuntimeError, match="publication interrupted"):
        await journal.finish_invocation(
            invocation.id, "succeeded", "Checked", structured_result=evidence
        )
    async with runs.database.engine.connect() as connection:
        assert (await get_invocation(connection, invocation.id)).status == "running"
    assert await answers(runs.database, session, invocation.id) == []
    monkeypatch.setattr(HistoryService, "record_message", original)
    await journal.finish_invocation(
        invocation.id, "succeeded", "Checked", structured_result=evidence
    )
    assert len(await answers(runs.database, session, invocation.id)) == 1


@pytest.mark.parametrize("status", ["waiting_input", "waiting_approval", "paused"])
async def test_suspension_does_not_publish_a_completed_answer(child, status):
    runs, journal, session, invocation = child
    await journal.finish_invocation(invocation.id, status, "Waiting for a decision")
    assert await answers(runs.database, session, invocation.id) == []
