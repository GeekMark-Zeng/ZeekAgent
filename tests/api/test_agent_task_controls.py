"""Task supervision routes protect execution identity and preserve durable user requests."""

import pytest
from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_events import seed_run
from zeekagent.adapters.engines.langgraph.agent.internal.application.task_message_delivery import (
    confirm_pending_messages,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_mailbox import TaskMailboxState
from zeekagent.adapters.storage.internal.persistence.agent_task_mailbox import AgentTaskMailbox
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    admit_development,
    get_development,
    save,
)
from zeekagent.adapters.storage.internal.persistence.tables import events
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.runs import RunConfiguration


@pytest.fixture
async def assigned(app, request):
    prepare = app.state.runs.prepare_configuration

    async def frozen_configuration(session, turn):
        configuration = (
            await prepare(session, turn)
            if prepare is not None
            else RunConfiguration(
                model_ref=session.model_ref,
                execution_mode=session.execution_mode,
                workspace_id=session.workspace_id,
                context_epoch=session.context_epoch,
                limits=app.state.runs.settings.limits.model_dump(mode="json"),
            )
        )
        return configuration

    app.state.runs.prepare_configuration = frozen_configuration
    run = await seed_run(app)
    await app.state.runs.claim("task-control-test")
    database = app.state.connections.business
    async with database.transaction() as transaction:
        admitted = await admit_development(
            transaction.connection,
            session_id=run.session_id,
            run_id=run.id,
        )
        development_id = admitted.development_id
        development = await get_development(transaction.connection, development_id)
        await save(transaction.connection, development, active_run_id=run.id, status="active")
    repository = AgentTaskRepository(database, development_id)
    task = await repository.create(
        "assignment",
        AgentTaskContract(
            task="Implement the module",
            acceptance_criteria=["Works"],
            title="Focused task",
            purpose="analysis",
        ),
        run.id,
        run.generation,
    )
    return repository, task


def headers(task, key="message"):
    return {"Idempotency-Key": key, "If-Match": f'"{task.revision}"'}


def message(task, **changes):
    return {
        "expected_revision": task.revision,
        "expected_generation": task.generation,
        "client_message_id": "message-one",
        "kind": "clarification",
        "content": "Use the v2 API.",
        **changes,
    }


async def test_user_message_is_idempotent_and_listed_under_its_development(client, assigned):
    repository, task = assigned
    path = "/api/v1/agent-tasks/" + task.id + "/messages"
    first = await client.post(path, json=message(task), headers=headers(task))
    assert first.status_code == 200, first.text
    second = await client.post(path, json=message(task), headers=headers(task))
    assert first.json() == second.json()
    assert first.json()["sequence"] > 0
    page = await client.get(path)
    assert page.json()["items"] == [first.json()]
    tasks = await client.get(f"/api/v1/developments/{task.development_id}/agent-tasks")
    assert tasks.json()["items"][0]["pending_message_count"] == 1
    assert (await repository.get(task.id)).contract == task.contract


@pytest.mark.parametrize("delivery_source", ["request", "scheduler"])
async def test_delivery_display_uses_confirmed_checkpoint_not_a_message_read(
    app, client, assigned, delivery_source
):
    repository, task = assigned
    mailbox = AgentTaskMailbox(repository)
    sent = await mailbox.send(task.id, "context", "Confirmed information")
    path = "/api/v1/agent-tasks/" + task.id + "/messages"
    assert (await client.get(path)).json()["items"][0]["delivered"] is False
    builder = StateGraph(TaskMailboxState)
    builder.add_node("consume", lambda state: {"task_message_cursor": sent.sequence})
    builder.add_edge(START, "consume")
    builder.add_edge("consume", END)
    graph = builder.compile(checkpointer=app.state.connections.saver)
    await graph.ainvoke({"messages": []}, {"configurable": {"thread_id": "agent-task:" + task.id}})
    if delivery_source == "scheduler":
        await confirm_pending_messages(repository, app.state.connections.saver)
        await confirm_pending_messages(repository, app.state.connections.saver)
    assert (await client.get(path)).json()["items"][0]["delivered"] is True
    async with repository.database.engine.connect() as connection:
        assert (
            await connection.scalar(
                select(func.count())
                .select_from(events)
                .where(
                    events.c.type == "subagent.event",
                    events.c.payload_json["action"].as_string() == "message_delivered",
                )
            )
            == 1
        )


async def test_cancel_request_survives_without_an_in_memory_worker(client, assigned):
    repository, task = assigned
    path = "/api/v1/agent-tasks/" + task.id + "/cancel"
    body = {"expected_revision": task.revision, "expected_generation": task.generation}
    result = await client.post(path, json=body, headers=headers(task, "cancel"))
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "cancelling"
    replay = await client.post(path, json=body, headers=headers(task, "cancel"))
    assert replay.json() == result.json()
    assert (await repository.get(task.id)).status == "cancelling"


@pytest.mark.parametrize("change", ["generation", "revision", "retired"])
async def test_stale_task_controls_do_not_queue_messages(client, assigned, change):
    repository, task = assigned
    body = message(task)
    if change == "generation":
        body["expected_generation"] += 1
    elif change == "revision":
        await repository.change(task.id, task.revision, status="running")
    else:
        async with repository.database.transaction() as transaction:
            development = await get_development(transaction.connection, task.development_id)
            await save(transaction.connection, development, active_run_id=None, status="paused")
    response = await client.post(
        "/api/v1/agent-tasks/" + task.id + "/messages", json=body, headers=headers(task)
    )
    assert response.status_code in {409, 412}, response.text
    assert not (await AgentTaskMailbox(repository).poll(task.id)).items
