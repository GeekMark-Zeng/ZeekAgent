"""A completed run may change mode without losing task ownership or pending work."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import insert

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ServiceError
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.persistence.file_ownership import (
    activate_files,
    claim_files,
    records,
    require_write,
    settle_files,
)
from zeekagent.persistence.operation_tables import operations
from zeekagent.runtime.build_mode_transition import enter_deepbuild, enter_ultrabuild


@pytest.fixture
def database(execution):
    return execution[0].database


@pytest.fixture
async def transition(database, execution, tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "owned.txt").write_bytes(b"accepted implementation")
    repository = AgentTaskRepository(database, "dev")
    run = await accept(execution[0], execution[2])

    async def admit(connection, task):
        await claim_files(connection, "dev", task.id, root, task.contract.writable_paths)

    task = await repository.create(
        "start",
        AgentTaskContract(
            task="Implement a bounded file",
            acceptance_criteria=["Correct implementation"],
            writable_paths=["owned.txt"],
            title="Focused task",
            purpose="implementation",
        ),
        run.id,
        1,
        admit=admit,
    )
    task = await repository.change(
        task.id,
        task.revision,
        status="running",
        execution_epoch=1,
        invocation_id="child-invocation",
    )
    async with database.transaction() as transaction:
        await activate_files(transaction.connection, "dev", task.id, root, "child-invocation", 1)
        await settle_files(transaction.connection, "dev", task.id, root, 1)
    task = await repository.change(task.id, task.revision, status="accepted")
    tools = SimpleNamespace(
        configuration=SimpleNamespace(collaboration_mode="deepbuild", development_id="dev"),
        files=ReadOnlyFiles(root),
        file_lock=asyncio.Lock(),
        journal=SimpleNamespace(database=database),
        run=SimpleNamespace(id="deep-run"),
    )
    return tools, repository, task


async def test_deepbuild_can_continue_writing_files_owned_by_a_completed_ultrabuild_child(
    database, transition
):
    tools, repository, task = transition
    await enter_deepbuild(tools)
    async with database.engine.connect() as connection:
        await require_write(connection, "dev", tools.files.root, "owned.txt")
        history = await records(connection, "dev", tools.files.root)
    assert history[0]["task_id"] == task.id
    assert history[0]["main_takeover"] is False
    assert history[0]["temporary_main"] is True
    updated = await repository.get(task.id)
    assert updated.status == "blocked" and updated.result["temporary_main"] is True
    assert (tools.files.root / "owned.txt").read_bytes() == b"accepted implementation"


async def test_mode_transition_is_idempotent_and_never_reactivates_a_child(database, transition):
    tools, repository, task = transition
    await enter_deepbuild(tools)
    once = await repository.get(task.id)
    await enter_deepbuild(tools)
    assert (await repository.get(task.id)).revision == once.revision
    async with database.transaction() as transaction:
        with pytest.raises(ServiceError, match="taken over"):
            await activate_files(
                transaction.connection, "dev", task.id, tools.files.root, "replacement-child", 2
            )


@pytest.mark.parametrize("status", ["running", "cancelling", "unknown"])
async def test_unsettled_tasks_block_the_whole_transition_without_partial_takeover(
    database, transition, status
):
    tools, repository, first = transition
    second = await repository.create(
        "second",
        AgentTaskContract(
            task="Other task",
            acceptance_criteria=["Complete"],
            writable_paths=[],
            title="Focused task",
            purpose="analysis",
        ),
        first.run_id,
        1,
    )
    await repository.change(second.id, second.revision, status=status)
    with pytest.raises(ServiceError, match="reconcil"):
        await enter_deepbuild(tools)
    async with database.engine.connect() as connection:
        assert not (await records(connection, "dev", tools.files.root))[0]["main_takeover"]
    assert (await repository.get(first.id)).status == "accepted"


async def test_unknown_tool_effect_blocks_takeover_even_if_task_claims_completion(
    database, transition
):
    tools, repository, task = transition
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(operations).values(
                id="uncertain",
                version=1,
                owner_key="test",
                logical_key="uncertain",
                status="unknown",
                snapshot_json={"invocation_id": "child-invocation"},
            )
        )
    with pytest.raises(ServiceError, match="reconcil"):
        await enter_deepbuild(tools)
    assert (await repository.get(task.id)).status == "accepted"


async def test_never_dispatched_queued_work_is_taken_over_without_starting_a_child(
    database, transition
):
    tools, repository, prior = transition

    async def admit(connection, task):
        await claim_files(
            connection, "dev", task.id, tools.files.root, task.contract.writable_paths
        )

    queued = await repository.create(
        "queued",
        AgentTaskContract(
            task="Finish unstarted work",
            acceptance_criteria=["Implement behavior"],
            writable_paths=["new.txt"],
            title="Focused task",
            purpose="implementation",
        ),
        prior.run_id,
        1,
        admit=admit,
    )
    handoff = await enter_deepbuild(tools)
    assert any(
        item["task_id"] == queued.id and item["previous_status"] == "queued" for item in handoff
    )
    transferred = await repository.get(queued.id)
    assert transferred.status == "blocked" and transferred.invocation_id is None
    async with database.engine.connect() as connection:
        await require_write(connection, "dev", tools.files.root, "new.txt")


async def test_queued_resume_with_existing_invocation_requires_reconciliation(database, transition):
    tools, repository, task = transition
    await repository.change(task.id, task.revision, status="queued")
    with pytest.raises(ServiceError, match="reconcil"):
        await enter_deepbuild(tools)


async def test_ultra_deep_ultra_preserves_original_owner_and_primary_edits(
    database, transition, monkeypatch
):
    tools, repository, task = transition
    await enter_deepbuild(tools)
    async with database.transaction() as transaction:
        await require_write(transaction.connection, "dev", tools.files.root, "owned.txt")
    (tools.files.root / "owned.txt").write_bytes(b"primary repaired implementation")
    rebase = AsyncMock(return_value="current-baseline")
    monkeypatch.setattr("zeekagent.runtime.task_file_policy.rebase_development_baseline", rebase)
    tools.configuration.collaboration_mode = "ultrabuild"
    await enter_ultrabuild(tools)
    rebase.assert_awaited_once_with(tools)
    resumed = await repository.get(task.id)
    assert resumed.id == task.id and resumed.baseline_snapshot_id == "current-baseline"
    assert resumed.result["evidence_invalidated"] is True
    async with database.transaction() as transaction:
        await activate_files(
            transaction.connection, "dev", task.id, tools.files.root, "new-invocation", 2
        )
        await require_write(
            transaction.connection,
            "dev",
            tools.files.root,
            "owned.txt",
            task_id=task.id,
            invocation_id="new-invocation",
            epoch=2,
        )
        assert not (await records(transaction.connection, "dev", tools.files.root))[0][
            "temporary_main"
        ]
    assert (tools.files.root / "owned.txt").read_bytes() == b"primary repaired implementation"
