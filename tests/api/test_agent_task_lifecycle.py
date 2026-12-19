"""Session deletion reclaims private task state without dropping another session's ownership."""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, insert, select, text

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_events import seed_run
from tests.api.test_resource_lifecycle import finish_delete, remove, seed
from zeekagent.adapters.storage.internal.persistence.agent_task_lease_tables import (
    agent_task_leases,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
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
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    admit_development,
    finish_development,
    get_development,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import developments
from zeekagent.adapters.storage.internal.persistence.file_ownership import claim_files
from zeekagent.adapters.storage.internal.persistence.file_ownership_tables import (
    development_baselines,
    file_ownership,
)
from zeekagent.domain.agent_tasks import AgentTaskContract


class SavedTaskState(TypedDict):
    private_value: str
    task_message_cursor: int


async def test_session_purge_removes_tasks_ownership_and_child_checkpoint_threads(
    app, client, tmp_path
):
    run = await seed_run(app)
    claimed = await app.state.runs.claim("lifecycle")
    await app.state.runs.finish(run.id, claimed.generation, "succeeded")
    database = app.state.connections.business
    other = await seed(client, "other-session")
    async with database.transaction() as transaction:
        admitted = await admit_development(
            transaction.connection,
            session_id=run.session_id,
            run_id=run.id,
        )
        development_id = admitted.development_id
        retained = (
            await admit_development(
                transaction.connection,
                session_id=other["id"],
                run_id="other-run",
            )
        ).development_id
    repository = AgentTaskRepository(database, development_id)
    task = await repository.create(
        "private-call",
        AgentTaskContract(
            task="Private task content",
            acceptance_criteria=["A completed result"],
            writable_paths=["private.txt"],
            title="Focused task",
            purpose="implementation",
        ),
        run.id,
        run.generation,
    )
    mailbox = AgentTaskMailbox(repository)
    message = await mailbox.send(task.id, "private-message", "Private task context")
    leases = TaskLeaseStore(database, "finished-worker")
    lease = await leases.acquire(task.id)
    assert lease is not None
    cache = app.state.settings.data_dir / "task-workspaces" / task.id
    cache.mkdir(parents=True)
    (cache / "candidate.txt").write_text("Private candidate")
    workspace = tmp_path / "source"
    workspace.mkdir()
    (workspace / "private.txt").write_text("Keep user files")
    async with database.transaction() as transaction:
        await claim_files(
            transaction.connection, development_id, task.id, workspace, ["private.txt"]
        )
        await transaction.connection.execute(
            insert(development_baselines).values(
                development_id=development_id,
                root_key="private-root",
                snapshot_id="snapshot-private",
            )
        )
    builder = StateGraph(SavedTaskState)
    builder.add_node("step", lambda state: state)
    builder.add_edge(START, "step")
    builder.add_edge("step", END)
    graph = builder.compile(checkpointer=app.state.connections.saver)
    config = {"configurable": {"thread_id": "agent-task:" + task.id}}
    await graph.ainvoke(
        {"private_value": "Private model context", "task_message_cursor": message.sequence}, config
    )
    assert await app.state.connections.saver.aget_tuple(config) is not None
    await mailbox.confirm(task.id, message.sequence, publish_event=True)
    private_tables = (agent_task_messages, agent_task_message_receipts, agent_task_leases)
    async with database.engine.connect() as connection:
        for table in private_tables:
            assert await connection.scalar(select(func.count()).select_from(table)) == 1
    current = await client.get(f"/api/v1/sessions/{run.session_id}")
    premature_delete = await client.delete(
        f"/api/v1/sessions/{run.session_id}",
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": "still-reserved"},
    )
    assert premature_delete.status_code == 409
    assert {"kind": "agent_task", "id": task.id, "status": "active_worker"} in (
        premature_delete.json()["error"]["details"]["blocking_resources"]
    )
    await leases.release(task.id, lease.token)
    await repository.change(task.id, task.revision, status="accepted")
    async with database.transaction() as transaction:
        await finish_development(transaction.connection, development_id, run.id, succeeded=True)
        assert (await get_development(transaction.connection, development_id)).status == "completed"
    await remove(client, run.session_id)
    assert (await finish_delete(app)).status == "succeeded"
    async with database.engine.connect() as connection:
        for table in (
            agent_tasks,
            agent_task_events,
            file_ownership,
            development_baselines,
            *private_tables,
        ):
            assert await connection.scalar(select(func.count()).select_from(table)) == 0
        assert await connection.scalar(select(developments.c.id)) == retained
        assert (await connection.execute(text("PRAGMA foreign_key_check"))).all() == []
    assert await app.state.connections.saver.aget_tuple(config) is None
    assert not cache.exists()
    assert (workspace / "private.txt").read_text() == "Keep user files"
