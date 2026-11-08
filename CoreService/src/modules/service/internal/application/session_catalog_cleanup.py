"""Resolve shared catalog references outside locks and fence the final small metadata commit."""

import asyncio
from functools import partial
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select, update

from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.execution.api.working_copies import owned_thread
from zeekagent.modules.storage.api.artifact_tables import artifacts
from zeekagent.modules.storage.api.cleanup_references import identities, unshared_catalog_rows
from zeekagent.modules.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.modules.storage.api.job_tables import jobs
from zeekagent.modules.storage.api.lifecycle_records import delete_rows
from zeekagent.modules.storage.api.operation_tables import retention_pins
from zeekagent.modules.storage.api.working_copy_tables import file_snapshots

if TYPE_CHECKING:
    from zeekagent.modules.service.internal.application.resource_lifecycle import ResourceLifecycle


def collect_blobs(
    service: "ResourceLifecycle",
    removed_artifacts: list[dict[str, Any]],
    removed_snapshots: list[dict[str, Any]],
    control: CaptureControl,
) -> set[str]:
    blobs = {row["snapshot_json"]["digest"] for row in removed_artifacts}
    store = SnapshotContentStore(service.artifacts.blobs)
    for row in removed_snapshots:
        control.check()
        reference = SnapshotBlob.model_validate(row["snapshot_json"]["manifest"])
        blobs.add(reference.digest)
        blobs.update(item.digest for item in store.read_manifest(reference).files)
    return blobs


async def finish_catalog(
    service: "ResourceLifecycle", job_id: str, inventory: dict[str, Any]
) -> dict[str, Any]:
    database = service.database
    while True:
        async with database.engine.connect() as connection:
            async with database.maintenance.use(control=True):
                version = (await connection.exec_driver_sql("PRAGMA data_version")).scalar_one()
                removed_artifacts, removed_snapshots = await unshared_catalog_rows(
                    connection,
                    inventory["artifact_ids"],
                    inventory["snapshot_ids"],
                )
                control = CaptureControl(service.settings.working_copies.prepare_timeout_seconds)

                blobs = await owned_thread(
                    partial(
                        collect_blobs,
                        service,
                        removed_artifacts,
                        removed_snapshots,
                        control,
                    ),
                    control,
                )
                await connection.rollback()
            async with database.maintenance.try_reclaim() as idle:
                if idle:
                    async with database.transaction() as transaction:
                        # The writer is held before validating the same reader connection.
                        # A publisher cannot add a shared reference between this fence and commit.
                        current_version = (
                            await connection.exec_driver_sql("PRAGMA data_version")
                        ).scalar_one()
                        if current_version == version:
                            removed_ids = {
                                row["id"] for row in removed_artifacts + removed_snapshots
                            }
                            await transaction.connection.execute(
                                delete(retention_pins).where(
                                    retention_pins.c.owner_id.in_(identities(removed_ids))
                                    | retention_pins.c.target_id.in_(identities(removed_ids)),
                                )
                            )
                            await delete_rows(transaction, artifacts, removed_artifacts)
                            await delete_rows(transaction, file_snapshots, removed_snapshots)
                            result = {
                                **inventory["progress"]["result"],
                                "deleted_artifacts": len(removed_artifacts),
                                "deleted_snapshots": len(removed_snapshots),
                            }
                            plan = {
                                "result": result,
                                "blobs": sorted(blobs),
                                "threads": inventory["threads"],
                                "task_caches": inventory["task_caches"],
                            }
                            payload = await transaction.connection.scalar(
                                select(jobs.c.payload_json).where(jobs.c.id == job_id)
                            )
                            assert isinstance(payload, dict)
                            payload.pop("cleanup_inventory", None)
                            await transaction.connection.execute(
                                update(jobs)
                                .where(jobs.c.id == job_id)
                                .values(
                                    payload_json={**payload, "cleanup": plan},
                                )
                            )
                            return plan
        await asyncio.sleep(0.1)
