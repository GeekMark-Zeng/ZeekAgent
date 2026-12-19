"""Fenced native checkpoints share the business writer order without nested transactions."""

import asyncio
from contextvars import Context

import pytest
from langgraph.checkpoint.base import empty_checkpoint

from zeekagent.adapters.engines.langgraph.agent.internal.application.runs import RunService
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.task_checkpoint_saver import (
    TaskLeaseCheckpointer,
)
from zeekagent.config import AppSettings
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import SessionCreate
from zeekagent.domain.runs import TurnCreate


@pytest.fixture
async def owned_checkpoint(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    connections = Connections(settings)
    await connections.open()
    try:
        database = connections.business
        session = await ResourceService(database).create_session(
            SessionCreate(workspace_id=None, execution_mode="trusted_local"),
            "session",
        )
        run = await RunService(database, settings).create_turn(
            session.body["id"],
            TurnCreate(input={"content_blocks": [{"type": "text", "text": "Inspect"}]}),
            "turn",
        )
        repository = AgentTaskRepository(database, "development-test")
        task = await repository.create(
            "task",
            AgentTaskContract(
                task="Inspect",
                acceptance_criteria=["Return facts"],
                title="Focused task",
                purpose="analysis",
            ),
            run.body["run_id"],
            1,
        )
        lease = await TaskLeaseStore(database, "worker").acquire(task.id)
        saver = connections.saver
        configuration = await saver.aput(
            {"configurable": {"thread_id": "agent-task:" + task.id, "checkpoint_ns": ""}},
            empty_checkpoint(),
            {"source": "input", "step": -1, "parents": {}},
            {},
        )
        yield database, saver, TaskLeaseCheckpointer(saver, lease), configuration
    finally:
        await connections.close()


async def test_fenced_writer_does_not_block_a_read_from_the_current_business_writer(
    owned_checkpoint,
):
    database, saver, fenced, configuration = owned_checkpoint
    attempted = asyncio.Event()

    async def write():
        attempted.set()
        return await fenced.aput(
            configuration,
            empty_checkpoint(),
            {"source": "loop", "step": 0, "parents": {}},
            {},
        )

    writer = None
    try:
        async with database.transaction():
            writer = asyncio.create_task(write(), context=Context())
            await attempted.wait()
            await asyncio.sleep(0)
            saved = await asyncio.wait_for(saver.aget_tuple(configuration), 1)
            assert saved.checkpoint["id"] == configuration["configurable"]["checkpoint_id"]
        completed = await asyncio.wait_for(writer, 2)
        assert (
            completed["configurable"]["checkpoint_id"]
            != configuration["configurable"]["checkpoint_id"]
        )
    finally:
        if writer is not None:
            await asyncio.gather(writer, return_exceptions=True)


async def test_nested_native_write_fails_promptly_without_waiting_for_its_own_transaction(
    owned_checkpoint,
):
    database, _, fenced, configuration = owned_checkpoint
    writer = None
    try:
        async with database.transaction():
            writer = asyncio.create_task(
                fenced.aput(
                    configuration,
                    empty_checkpoint(),
                    {"source": "loop", "step": 0, "parents": {}},
                    {},
                )
            )
            with pytest.raises(ServiceError) as error:
                await asyncio.wait_for(asyncio.shield(writer), 1)
            assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    finally:
        if writer is not None:
            await asyncio.gather(writer, return_exceptions=True)
