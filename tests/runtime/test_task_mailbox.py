"""Task mail survives replay and advances only with its graph state."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from sqlalchemy.ext.asyncio import create_async_engine

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_mailbox import (
    TaskEventsMiddleware,
    TaskMailboxMiddleware,
    TaskMailboxState,
    waited_event_message,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_mailbox import AgentTaskMailbox
from zeekagent.adapters.storage.internal.persistence.agent_task_mailbox_tables import (
    agent_task_message_receipts,
    agent_task_messages,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import (
    agent_task_events,
    agent_tasks,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest


@pytest.fixture
async def repository(tmp_path):
    engine = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "mail.db"))
    async with engine.begin() as connection:
        for table in (
            agent_tasks,
            agent_task_events,
            agent_task_messages,
            agent_task_message_receipts,
        ):
            await connection.run_sync(table.create)
    yield AgentTaskRepository(Database(engine), "development-one")
    await engine.dispose()


async def assignment(repository, name="first"):
    return await repository.create(
        name,
        AgentTaskContract(
            task=name,
            acceptance_criteria=["Verified result"],
            title="Focused task",
            purpose="analysis",
        ),
        "run-one",
        1,
    )


async def test_message_retries_preserve_identity_without_changing_task_contract(repository):
    task = await assignment(repository)
    mailbox = AgentTaskMailbox(repository)
    first = await mailbox.send(task.id, "same-call", "The API is stable.")
    replay = await mailbox.send(task.id, "same-call", "The API is stable.")
    assert first == replay
    assert first.sequence > 0
    assert (await mailbox.poll(task.id)).items == [first]
    assert await repository.get(task.id) == task
    with pytest.raises(ServiceError) as error:
        await mailbox.send(task.id, "same-call", "Different content")
    assert error.value.code == ErrorCode.IDEMPOTENCY_CONFLICT


async def test_poll_is_not_delivery_and_confirmation_is_monotonic(repository):
    task = await assignment(repository)
    mailbox = AgentTaskMailbox(repository)
    first = await mailbox.send(task.id, "a", "First fact")
    second = await mailbox.send(task.id, "b", "Second fact")
    assert not any(item.delivered for item in (await mailbox.poll(task.id)).items)
    await mailbox.confirm(task.id, second.sequence)
    await mailbox.confirm(task.id, first.sequence)
    assert all(item.delivered for item in (await mailbox.poll(task.id)).items)
    summary = (await mailbox.summaries([task]))[0]
    assert summary.pending_message_count == 0
    assert summary.message_cursor == second.sequence


async def test_new_mail_arriving_between_read_and_checkpoint_is_not_lost(repository):
    task = await assignment(repository)
    mailbox = AgentTaskMailbox(repository)
    first = await mailbox.send(task.id, "a", "First fact")
    page = await mailbox.poll(task.id)
    second = await mailbox.send(task.id, "b", "Second fact")
    await mailbox.confirm(task.id, page.cursor)
    assert [item.id for item in (await mailbox.poll(task.id, page.cursor)).items] == [second.id]
    assert (await mailbox.poll(task.id)).items[0].id == first.id
    assert (await mailbox.summaries([task]))[0].pending_message_count == 1


async def test_message_pages_keep_the_next_unread_record_and_expose_end_of_history(repository):
    task = await assignment(repository)
    mailbox = AgentTaskMailbox(repository)
    expected = [await mailbox.send(task.id, str(index), f"Fact {index}") for index in range(3)]
    first = await mailbox.poll(task.id, limit=2)
    assert [item.id for item in first.items] == [item.id for item in expected[:2]]
    assert first.next_cursor == first.cursor
    last = await mailbox.poll(task.id, first.next_cursor, limit=2)
    assert [item.id for item in last.items] == [expected[2].id]
    assert last.next_cursor is None


async def test_default_report_format_preserves_historical_contract_digest(repository):
    contract = AgentTaskContract(
        task="Historical assignment",
        acceptance_criteria=["Works"],
        title="Focused task",
        purpose="analysis",
    )
    historical = contract.model_dump(mode="json", exclude={"result_format"})
    task = await repository.create("original", contract, "run-one", 1)
    assert task.admission_digest == content_digest(historical)
    assert await repository.find("original", contract, "run-one") == task


@pytest.mark.parametrize(
    "outcome,delivered,expected",
    [
        ("succeeded", False, "queued"),
        ("succeeded", True, "succeeded"),
        ("blocked", False, "blocked"),
    ],
)
async def test_terminal_boundary_only_requeues_success_with_unread_mail(
    repository, outcome, delivered, expected
):
    task = await assignment(repository)
    mailbox = AgentTaskMailbox(repository)
    sent = await mailbox.send(task.id, "late-mail", "A late clarification")
    if delivered:
        await mailbox.confirm(task.id, sent.sequence)
    settled = await repository.change(
        task.id,
        task.revision,
        status=outcome,
        result={"summary": "A provisional result"},
        mutation=mailbox.requeue_if_pending,
    )
    assert settled.status == expected
    assert settled.id == task.id and settled.contract == task.contract
    assert settled.result["summary"] == "A provisional result"
    if expected == "succeeded":
        with pytest.raises(ServiceError) as error:
            await mailbox.send(task.id, "after-finish", "This must not be silently queued")
        assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT


async def test_child_checkpoint_recovery_does_not_repeat_injected_messages(repository):
    task = await assignment(repository)
    mailbox = AgentTaskMailbox(repository)
    sent = await mailbox.send(task.id, "fact", "Keep the original interface.", kind="guidance")
    middleware = TaskMailboxMiddleware(repository, task.id)
    crashed = False

    async def consume(state):
        return await middleware.abefore_model(state, Runtime()) or {}

    async def model(state):
        nonlocal crashed
        if not crashed:
            crashed = True
            raise RuntimeError("Simulated model interruption")
        return {}

    builder = StateGraph(TaskMailboxState)
    builder.add_node("mail", consume)
    builder.add_node("model", model)
    builder.add_edge(START, "mail")
    builder.add_edge("mail", "model")
    builder.add_edge("model", END)
    graph = builder.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": task.id}}
    with pytest.raises(RuntimeError, match="Simulated"):
        await graph.ainvoke({"messages": []}, config)
    saved = await graph.aget_state(config)
    assert saved.values["task_message_cursor"] == sent.sequence
    assert not (await mailbox.poll(task.id)).items[0].delivered
    result = await graph.ainvoke(None, config)
    assert [message.id for message in result["messages"]] == [sent.id]
    assert result["messages"][0].additional_kwargs["zeek_runtime_context"] == "task_mail"
    assert result["messages"][0].additional_kwargs["zeek_task_message_kind"] == "guidance"
    assert await middleware.abefore_model(result, Runtime()) is None


async def test_main_observes_completion_without_waiting_for_running_sibling(repository):
    first, sibling = await assignment(repository), await assignment(repository, "sibling")
    first = await repository.change(
        first.id, first.revision, status="succeeded", result={"summary": "First verified result"}
    )
    sibling = await repository.change(sibling.id, sibling.revision, status="running")
    middleware = TaskEventsMiddleware(repository)
    update = await middleware.abefore_model({"messages": []}, Runtime())
    assert len(update["messages"]) == 1
    assert first.id in update["messages"][0].content
    assert update["messages"][0].additional_kwargs["zeek_runtime_context"] == "task_event"
    assert sibling.id not in update["messages"][0].content
    assert (await repository.get(sibling.id)).status == "running"
    repeat = await middleware.abefore_model({"messages": []}, Runtime())
    assert repeat["messages"][0].id == update["messages"][0].id
    next_update = await middleware.abefore_model(update, Runtime())
    assert next_update is None or not next_update["messages"]


async def test_new_run_receives_only_current_notifications_and_keeps_historical_reports(repository):
    previous = await assignment(repository)
    await repository.change(
        previous.id, previous.revision, status="succeeded", result={"summary": "Previous result"}
    )
    stale = await repository.create("stale-generation", previous.contract, "run-two", 1)
    await repository.change(stale.id, stale.revision, status="blocked")
    current = await repository.create("current", previous.contract, "run-two", 2)
    current = await repository.change(current.id, current.revision, status="blocked")
    middleware = TaskEventsMiddleware(repository, run_id="run-two", generation=2)
    update = await middleware.abefore_model({"messages": []}, Runtime())
    assert len(update["messages"]) == 1
    assert current.id in update["messages"][0].content
    assert previous.id not in update["messages"][0].content
    assert stale.id not in update["messages"][0].content
    assert (await repository.get(previous.id)).result["summary"] == "Previous result"
    assert await middleware.abefore_model(update, Runtime()) is None


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("expected_revision", 99, ErrorCode.VERSION_CONFLICT),
        ("expected_generation", 99, ErrorCode.RUN_GENERATION_CONFLICT),
    ],
)
async def test_stale_message_cannot_enter_a_new_execution(repository, field, value, code):
    task = await assignment(repository)
    mailbox = AgentTaskMailbox(repository)
    with pytest.raises(ServiceError) as error:
        await mailbox.send(task.id, "stale", "Old advice", **{field: value})
    assert error.value.code == code
    assert not (await mailbox.poll(task.id)).items


async def test_wait_cursor_preserves_unread_gaps_and_later_events(repository):
    first = await assignment(repository)
    first = await repository.change(first.id, first.revision, status="succeeded")
    first_page = await repository.events(0, actionable=True)
    second = await assignment(repository, "second")
    await repository.change(second.id, second.revision, status="succeeded")
    second_page = await repository.events(first_page["cursor"], actionable=True)
    waited = waited_event_message(
        repository, "wait", {"after_cursor": first_page["cursor"]}, second_page
    )
    third = await assignment(repository, "third")
    await repository.change(third.id, third.revision, status="blocked")
    middleware = TaskEventsMiddleware(repository)
    update = await middleware.abefore_model({"messages": [waited]}, Runtime())
    assert len(update["messages"]) == 2
    assert first.id in update["messages"][0].content
    assert third.id in update["messages"][1].content
    # A persisted checkpoint has both the wait receipt and the advanced delivery cursor.
    restored = {
        "messages": [waited, *update["messages"]],
        "task_event_cursor": update["task_event_cursor"],
    }
    assert await middleware.abefore_model(restored, Runtime()) is None
