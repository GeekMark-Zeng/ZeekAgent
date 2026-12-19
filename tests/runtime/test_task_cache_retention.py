"""Reclaim rebuildable task copies without removing progress or project files."""

import asyncio
import os
import time

import pytest
from sqlalchemy import func, select, update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from tests.runtime.test_task_cache_paths import directory_link
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_publication import (
    freeze_delivery,
    publish_task_changes,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_workspace import (
    prepare_task_workspace,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog
from zeekagent.adapters.storage.internal.persistence.file_ownership import settle_files
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.domain.resources import WorkspaceCreate
from zeekagent.service.internal.application.blob_retention import BlobRetention
from zeekagent.service.internal.application.maintenance import retain_events
from zeekagent.service.internal.application.task_cache_retention import TaskCacheRetention


async def cache(pipeline, owner="a", *, status="failed", published=False, close=True):
    if await pipeline.pipeline.load() is None:
        await pipeline.pipeline.configure(architecture(), None)
    tools, identifier = await pipeline.owner(owner)
    state = await pipeline.pipeline.load()
    baseline = await PipelineSnapshots(tools).manifest(state.baseline_snapshot)
    tools.read_view.close()
    tools.read_view = await prepare_task_workspace(tools, baseline)
    pipeline.views.append(tools.read_view)
    await pipeline.write(tools, owner + ".py", (owner + " = 7\n").encode())
    task = await pipeline.repository.get(identifier)
    if published:
        delivery = await freeze_delivery(pipeline.parent, task)
        await publish_task_changes(pipeline.parent, task, delivery, task.contract.writable_paths)
    async with pipeline.repository.database.transaction() as transaction:
        await settle_files(
            transaction.connection,
            task.development_id,
            task.id,
            pipeline.parent.files.root,
            task.execution_epoch,
        )
    await pipeline.parent.journal.finish_invocation(task.invocation_id, "succeeded")
    task = await pipeline.repository.change(task.id, task.revision, status=status)
    root = tools.read_view.files.root
    if close:
        tools.read_view.close()
    return tools, task, root, baseline


def age(root, seconds):
    instant = time.time() - seconds
    for path in [*root.rglob("*"), root]:
        os.utime(path, (instant, instant))


def retention(pipeline, **options):
    return TaskCacheRetention(pipeline.repository.database, pipeline.parent.settings, **options)


async def test_accepted_published_cache_is_removed_without_changing_official_files(pipeline):
    _, task, root, _ = await cache(pipeline, status="accepted", published=True)
    result = await retention(pipeline).prune()
    assert task.id in result.removed
    assert not root.exists()
    assert (pipeline.parent.files.root / "a.py").read_bytes() == b"a = 7\n"
    assert (await pipeline.repository.get(task.id)).status == "accepted"


async def test_unpublished_accepted_implementation_is_not_reclaimed(pipeline):
    _, task, root, _ = await cache(pipeline, status="accepted")
    age(root, 172800)
    result = await retention(pipeline, max_bytes=1).prune()
    assert task.id not in result.removed
    assert root.exists()


async def test_expired_failed_cache_rebuilds_confirmed_edits_without_repeating_operations(pipeline):
    tools, task, root, baseline = await cache(pipeline)
    age(root, 172800)
    async with pipeline.repository.database.engine.connect() as connection:
        before = await connection.scalar(select(func.count()).select_from(operations))
    assert task.id in (await retention(pipeline).prune()).removed
    restored = await prepare_task_workspace(tools, baseline)
    pipeline.views.append(restored)
    assert restored.files.bytes("a.py", CaptureControl(30)) == b"a = 7\n"
    assert (await pipeline.repository.get(task.id)).execution_epoch == task.execution_epoch
    async with pipeline.repository.database.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(operations)) == before


async def test_recent_stopped_cache_remains_below_the_size_target(pipeline):
    _, task, root, _ = await cache(pipeline)
    assert task.id not in (await retention(pipeline).prune()).removed
    assert root.exists()


async def test_size_pressure_reclaims_the_oldest_safe_cache_first(pipeline):
    _, first, old, _ = await cache(pipeline)
    _, second, recent, _ = await cache(pipeline, "b")
    age(old, 7200)
    age(recent, 60)
    budget = sum(path.stat().st_size for path in recent.rglob("*") if path.is_file())
    result = await retention(pipeline, max_bytes=budget).prune()
    assert result.removed == [first.id]
    assert not old.exists() and recent.exists()
    assert second.id not in result.removed


async def test_size_pressure_uses_last_worker_activity_instead_of_directory_creation(pipeline):
    _, first, recent_use, _ = await cache(pipeline)
    _, second, idle, _ = await cache(pipeline, "b")
    age(recent_use, 7200)
    age(idle, 3600)
    leases = TaskLeaseStore(pipeline.repository.database, "recent-cache-reader")
    lease = await leases.acquire(first.id, reconciled=True)
    await leases.release(first.id, lease.token)
    budget = sum(path.stat().st_size for path in recent_use.rglob("*") if path.is_file())
    result = await retention(pipeline, max_bytes=budget).prune()
    assert result.removed == [second.id]
    assert recent_use.exists() and not idle.exists()


async def test_accepted_deliveries_are_removed_before_evicting_recent_failed_work(pipeline):
    _, failed, retained, _ = await cache(pipeline)
    _, accepted, retired, _ = await cache(pipeline, "b", status="accepted", published=True)
    age(retained, 7200)
    budget = sum(path.stat().st_size for path in retained.rglob("*") if path.is_file())
    result = await retention(pipeline, max_bytes=budget).prune()
    assert result.removed == [accepted.id]
    assert failed.id not in result.removed
    assert retained.exists() and not retired.exists()


@pytest.mark.parametrize("status", ["queued", "running", "cancelling", "unknown"])
async def test_active_or_uncertain_tasks_survive_age_and_size_pressure(pipeline, status):
    _, task, root, _ = await cache(pipeline, status=status)
    age(root, 172800)
    result = await retention(pipeline, max_bytes=1).prune()
    assert task.id not in result.removed
    assert root.exists()


async def test_an_in_use_view_is_protected_until_its_owner_releases_it(pipeline):
    tools, task, root, _ = await cache(pipeline, status="accepted", published=True, close=False)
    assert task.id not in (await retention(pipeline).prune()).removed
    assert root.exists()
    tools.read_view.close()
    assert task.id in (await retention(pipeline).prune()).removed


async def test_unknown_private_effect_blocks_cache_reclamation(pipeline):
    _, task, root, _ = await cache(pipeline)
    async with pipeline.repository.database.transaction() as transaction:
        row = (
            (
                await transaction.connection.execute(
                    select(operations).where(
                        operations.c.snapshot_json["normalized_action"][
                            "delegation_task_id"
                        ].as_string()
                        == task.id
                    )
                )
            )
            .mappings()
            .first()
        )
        snapshot = {**row["snapshot_json"], "status": "unknown"}
        await transaction.connection.execute(
            update(operations)
            .where(operations.c.id == row["id"])
            .values(status="unknown", snapshot_json=snapshot)
        )
    age(root, 172800)
    assert task.id not in (await retention(pipeline, max_bytes=1).prune()).removed
    assert root.exists()


async def test_missing_recovery_bytes_preserve_the_last_candidate_copy(pipeline):
    _, task, root, _ = await cache(pipeline)
    digest = content_digest(b"a = 7\n")
    (pipeline.parent.settings.data_dir / "blobs" / digest[7:]).write_bytes(b"damaged")
    age(root, 172800)
    assert task.id not in (await retention(pipeline).prune()).removed
    assert (root / "a.py").read_bytes() == b"a = 7\n"


async def test_live_worker_lease_protects_a_stopped_cache_even_under_size_pressure(pipeline):
    _, task, root, _ = await cache(pipeline)
    leases = TaskLeaseStore(pipeline.repository.database, "live-cache-owner")
    lease = await leases.acquire(task.id, reconciled=True)
    assert lease is not None
    assert task.id not in (await retention(pipeline, max_bytes=1).prune()).removed
    assert root.exists()
    await leases.release(task.id, lease.token)
    assert task.id in (await retention(pipeline, max_bytes=1).prune()).removed


async def test_a_registered_project_inside_the_cache_is_never_removed(pipeline):
    _, task, root, _ = await cache(pipeline)
    await ResourceService(pipeline.repository.database).create_workspace(
        WorkspaceCreate(root_path=str(root)), "cache-project"
    )
    age(root, 172800)
    assert task.id not in (await retention(pipeline, max_bytes=1).prune()).removed
    assert (root / "a.py").read_bytes() == b"a = 7\n"


async def test_nested_link_preserves_cache_and_unrelated_target(pipeline, tmp_path):
    _, task, root, _ = await cache(pipeline)
    outside = tmp_path / "unrelated-project"
    outside.mkdir()
    (outside / "keep.txt").write_bytes(b"unrelated")
    directory_link(root / "linked", outside)
    assert task.id not in (await retention(pipeline, max_bytes=1).prune()).removed
    assert (outside / "keep.txt").read_bytes() == b"unrelated"
    (root / "linked").rmdir()


async def test_maintenance_removes_accepted_cache_while_retaining_session(
    pipeline,
):
    _, task, root, _ = await cache(pipeline, status="accepted", published=True)
    finished = asyncio.Event()

    class NotifyingRetention(TaskCacheRetention):
        async def prune(self):
            try:
                return await super().prune()
            finally:
                finished.set()

    worker = asyncio.create_task(
        retain_events(
            EventLog(pipeline.repository.database),
            pipeline.parent.settings,
            task_caches=NotifyingRetention(pipeline.repository.database, pipeline.parent.settings),
        )
    )
    try:
        async with asyncio.timeout(5):
            await finished.wait()
        assert not root.exists()
        assert (await pipeline.repository.get(task.id)).status == "accepted"
        assert (pipeline.parent.files.root / "a.py").read_bytes() == b"a = 7\n"
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def test_retired_directory_left_by_interrupted_removal_is_reclaimed(pipeline):
    _, task, root, _ = await cache(pipeline, status="accepted", published=True)
    retired = root.with_name(f".gc-{task.id}-" + "a" * 32)
    root.rename(retired)
    await retention(pipeline).prune()
    assert not retired.exists()
    assert (pipeline.parent.files.root / "a.py").read_bytes() == b"a = 7\n"


@pytest.mark.parametrize("blocker", ["unknown", "damaged"])
async def test_interrupted_removal_rechecks_recovery_safety_before_finishing(pipeline, blocker):
    _, task, root, _ = await cache(pipeline, status="accepted", published=True)
    retired = root.with_name(f".gc-{task.id}-" + "b" * 32)
    root.rename(retired)
    if blocker == "unknown":
        await pipeline.repository.change(task.id, task.revision, status="unknown")
    else:
        digest = content_digest(b"a = 7\n")
        (pipeline.parent.settings.data_dir / "blobs" / digest[7:]).write_bytes(b"damaged")
    await retention(pipeline).prune()
    assert retired.exists()
    assert (retired / "a.py").read_bytes() == b"a = 7\n"


async def test_blob_collection_keeps_baseline_and_private_edits_needed_for_recovery(pipeline):
    tools, _, root, baseline = await cache(pipeline)
    settings = pipeline.parent.settings
    store = ArtifactService(pipeline.repository.database, settings).blobs
    orphan = store.put(b"unreferenced failed capture")
    age(store.root, 172800)
    result = await BlobRetention(pipeline.repository.database, settings, store).prune()
    assert orphan in result.removed
    assert store.read(content_digest(b"a = 7\n"), len(b"a = 7\n")) == b"a = 7\n"
    age(root, 172800)
    await retention(pipeline).prune()
    assert not root.exists()
    restored = await prepare_task_workspace(tools, baseline)
    pipeline.views.append(restored)
    assert restored.files.bytes("a.py", CaptureControl(30)) == b"a = 7\n"
