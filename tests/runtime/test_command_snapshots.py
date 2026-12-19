"""Concurrent commands receive stable inputs without reading unfinished developer files."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, insert, select, update

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.storage.internal.application.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.blobs import BlobStore
from zeekagent.adapters.storage.internal.persistence.development_files import reserve_paths
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_file_reservations,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership import (
    activate_files,
    claim_files,
    root_key,
    settle_files,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership_tables import (
    development_baselines,
    file_ownership,
)
from zeekagent.adapters.storage.internal.persistence.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import WorkspaceCreate
from zeekagent.domain.serialization import utc_now


@pytest.fixture
async def command_tools(execution, tmp_path):
    runs, driver, session_id, *_ = execution
    run = await accept(runs, session_id)
    database = runs.database
    root = tmp_path / "workspace"
    root.mkdir()
    for name in ("main.txt", "accepted.txt", "active.txt", "unaccepted.txt"):
        (root / name).write_bytes(b"baseline")
    workspace = await ResourceService(database).create_workspace(
        WorkspaceCreate(root_path=str(root)), "command-view"
    )
    store = SnapshotContentStore(BlobStore(tmp_path / "snapshots", 4 * 1024 * 1024))
    base = store.publish([store.put_file(path.name, path.read_bytes()) for path in root.iterdir()])
    async with database.transaction() as transaction:
        await publish_snapshot(
            transaction,
            identifier="baseline",
            workspace_id=workspace.body["id"],
            session_id=session_id,
            job_id=None,
            reference=base,
            manifest=store.verify(base),
            captured_at=utc_now(),
            owner_kind="development",
            owner_id=run.development_id,
        )
        await transaction.connection.execute(
            insert(development_baselines).values(
                development_id=run.development_id,
                root_key=root_key(root),
                snapshot_id="baseline",
            )
        )
        for identifier, status in (
            ("accepted", "accepted"),
            ("active", "running"),
            ("unaccepted", "succeeded"),
        ):
            await transaction.connection.execute(
                insert(agent_tasks).values(
                    id=identifier,
                    development_id=run.development_id,
                    run_id=run.id,
                    logical_key=identifier,
                    revision=1,
                    snapshot_json={"id": identifier, "status": status, "revision": 1},
                )
            )
            await claim_files(
                transaction.connection, run.development_id, identifier, root, [identifier + ".txt"]
            )
            await activate_files(
                transaction.connection, run.development_id, identifier, root, identifier + "-inv", 1
            )
    for name in ("main", "accepted", "active", "unaccepted"):
        (root / (name + ".txt")).write_bytes(("updated " + name).encode())
    async with database.transaction() as transaction:
        for identifier in ("accepted", "unaccepted"):
            await settle_files(transaction.connection, run.development_id, identifier, root, 1)
    return SimpleNamespace(
        files=ReadOnlyFiles(root),
        mutations=SimpleNamespace(writes=SimpleNamespace(store=store)),
        configuration=SimpleNamespace(development_id=run.development_id, parent_agent_binding=None),
        journal=SimpleNamespace(database=database),
        settings=driver.settings,
        run=run,
        copy=AsyncMock(
            return_value=SimpleNamespace(
                id="copy", workspace_id=workspace.body["id"], session_id=session_id
            )
        ),
    )


async def snapshot_bytes(tools, **kwargs):
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_snapshots import (
        stable_main_snapshot,
    )

    result = await stable_main_snapshot(tools, **kwargs)
    assert result is not None
    store = tools.mutations.writes.store
    return result, {
        item.path: store.blobs.read(item.digest, item.byte_length)
        for item in result["manifest"].files
    }


async def test_command_snapshot_contains_main_and_accepted_output_without_unaccepted_work(
    command_tools,
):
    result, files = await snapshot_bytes(command_tools)
    assert files == {
        "main.txt": b"updated main",
        "accepted.txt": b"updated accepted",
        "active.txt": b"baseline",
        "unaccepted.txt": b"baseline",
    }
    assert result["integrated"] is False
    assert result["excluded_task_ids"] == ["active", "unaccepted"]


async def test_command_snapshot_never_reads_an_active_developers_live_file(command_tools):
    path = command_tools.files.root / "active.txt"
    path.unlink()
    path.mkdir()
    _, files = await snapshot_bytes(command_tools, include_paths=["active.txt"])
    assert files["active.txt"] == b"baseline"


async def test_command_snapshot_includes_new_reserved_and_explicit_main_files(command_tools):
    root = command_tools.files.root
    (root / "new-main.txt").write_bytes(b"reserved main output")
    (root / "explicit.txt").write_bytes(b"explicit input")
    (root / "unknown.txt").write_bytes(b"not captured implicitly")
    async with command_tools.journal.database.transaction() as transaction:
        await reserve_paths(
            transaction.connection,
            command_tools.configuration.development_id,
            root,
            ["new-main.txt"],
            "main",
        )
    _, files = await snapshot_bytes(command_tools, include_paths=["explicit.txt"])
    assert files["new-main.txt"] == b"reserved main output"
    assert files["explicit.txt"] == b"explicit input"
    assert "unknown.txt" not in files


async def test_command_snapshot_preserves_a_reserved_directory_without_discovering_its_files(
    command_tools,
):
    root = command_tools.files.root
    (root / "tools").mkdir()
    (root / "tools" / "unrecorded.txt").write_bytes(b"not admitted as an input")
    async with command_tools.journal.database.transaction() as transaction:
        await reserve_paths(
            transaction.connection,
            command_tools.configuration.development_id,
            root,
            ["tools"],
            "main",
        )
    result, files = await snapshot_bytes(command_tools)
    assert "tools" in result["manifest"].directories
    assert "tools/unrecorded.txt" not in files
    assert files["main.txt"] == b"updated main"
    assert files["active.txt"] == b"baseline"


async def test_command_snapshot_rejects_accepted_file_changes_after_acceptance(command_tools):
    (command_tools.files.root / "accepted.txt").write_bytes(b"unaccepted revision")
    with pytest.raises(ServiceError, match="accepted.*changed"):
        await snapshot_bytes(command_tools)


async def test_command_snapshot_rejects_a_main_file_replaced_by_a_directory(command_tools):
    path = command_tools.files.root / "main.txt"
    path.unlink()
    path.mkdir()
    with pytest.raises(ServiceError, match="regular files"):
        await snapshot_bytes(command_tools)


async def test_command_snapshot_requires_the_original_baseline(command_tools):
    async with command_tools.journal.database.transaction() as transaction:
        await transaction.connection.execute(delete(development_baselines))
    with pytest.raises(ServiceError, match="baseline"):
        await snapshot_bytes(command_tools)


async def test_snapshot_does_not_read_another_developments_reserved_main_file(command_tools):
    async with command_tools.journal.database.transaction() as transaction:
        await reserve_paths(
            transaction.connection,
            "other-development",
            command_tools.files.root,
            ["main.txt"],
            "main",
        )
    _, files = await snapshot_bytes(command_tools, include_paths=["main.txt"])
    assert files["main.txt"] == b"baseline"


async def test_command_snapshot_handles_deletions_in_main_and_accepted_files(command_tools):
    root = command_tools.files.root
    (root / "main.txt").unlink()
    async with command_tools.journal.database.transaction() as transaction:
        await activate_files(
            transaction.connection,
            command_tools.configuration.development_id,
            "accepted",
            root,
            "next-inv",
            2,
        )
    (root / "accepted.txt").unlink()
    async with command_tools.journal.database.transaction() as transaction:
        await settle_files(
            transaction.connection, command_tools.configuration.development_id, "accepted", root, 2
        )
    _, files = await snapshot_bytes(command_tools)
    assert "main.txt" not in files
    assert "accepted.txt" not in files


async def test_command_snapshot_keeps_identical_inputs_under_one_snapshot_identity(command_tools):
    first, _ = await snapshot_bytes(command_tools)
    second, _ = await snapshot_bytes(command_tools)
    assert first["snapshot_id"] == second["snapshot_id"]
    async with command_tools.journal.database.engine.connect() as connection:
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == first["snapshot_id"]
            )
        )
    assert saved["manifest"]["digest"] == first["digest"]


async def test_main_snapshot_helper_defers_to_existing_child_snapshot_path(command_tools):
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_snapshots import (
        stable_main_snapshot,
    )

    command_tools.configuration.parent_agent_binding = object()
    assert await stable_main_snapshot(command_tools) is None


@pytest.mark.parametrize("has_baseline", [True, False])
async def test_foreign_writers_cannot_leak_into_a_main_task_without_its_own_claims(
    command_tools, has_baseline
):
    tools = command_tools
    async with tools.journal.database.transaction() as transaction:
        await transaction.connection.execute(delete(file_ownership))
        await transaction.connection.execute(delete(development_file_reservations))
        await reserve_paths(
            transaction.connection, "foreign", tools.files.root, ["main.txt"], "foreign-child"
        )
        if not has_baseline:
            await transaction.connection.execute(delete(development_baselines))
    if has_baseline:
        result, files = await snapshot_bytes(tools)
        assert files["main.txt"] == b"baseline"
        assert result["integrated"] is False
        assert result["excluded_foreign_paths"] == ["main.txt"]
    else:
        with pytest.raises(ServiceError, match="baseline"):
            await snapshot_bytes(tools)


async def test_settled_accepted_tasks_allow_a_full_integrated_snapshot(command_tools):
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_snapshots import (
        stable_main_snapshot,
    )

    tools = command_tools
    async with tools.journal.database.transaction() as transaction:
        await settle_files(
            transaction.connection,
            tools.configuration.development_id,
            "active",
            tools.files.root,
            1,
        )
        for identifier in ("active", "unaccepted"):
            await transaction.connection.execute(
                update(agent_tasks)
                .where(agent_tasks.c.id == identifier)
                .values(snapshot_json={"id": identifier, "status": "accepted", "revision": 2})
            )
    assert await stable_main_snapshot(tools, integrated_when_settled=True) is None


async def test_foreign_reservations_prevent_full_integrated_validation(command_tools):
    tools = command_tools
    async with tools.journal.database.transaction() as transaction:
        await transaction.connection.execute(delete(file_ownership))
        await transaction.connection.execute(delete(development_file_reservations))
        await reserve_paths(
            transaction.connection, "foreign", tools.files.root, ["main.txt"], "foreign-child"
        )
    result, files = await snapshot_bytes(tools, integrated_when_settled=True)
    assert result["integrated"] is False
    assert files["main.txt"] == b"baseline"
