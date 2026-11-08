"""Mark shared bytes without monopolizing the service, then fence their reclamation."""

import asyncio
from functools import partial
from typing import TYPE_CHECKING

from sqlalchemy import select

from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.execution.api.working_copies import owned_thread
from zeekagent.modules.storage.api.artifact_tables import artifacts
from zeekagent.modules.storage.api.cleanup_references import identities, retained_values
from zeekagent.modules.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.modules.storage.api.working_copy_tables import file_snapshots

if TYPE_CHECKING:
    from zeekagent.modules.service.internal.application.resource_lifecycle import ResourceLifecycle


def manifest_roots(
    manifests: list[SnapshotBlob], store: SnapshotContentStore, control: CaptureControl
) -> set[str]:
    found: set[str] = set()
    checked: set[tuple[str, int]] = set()
    for manifest in manifests:
        control.check()
        identity = (manifest.digest, manifest.byte_length)
        if identity in checked:
            continue
        checked.add(identity)
        found.add(manifest.digest)
        found.update(item.digest for item in store.read_manifest(manifest).files)
    return found


async def reclaim_blobs(service: "ResourceLifecycle", candidates: list[str]) -> int:
    if not candidates:
        return 0
    database = service.database
    while True:
        # Do not repeatedly scan a large library while foreground execution prevents sweeping.
        async with database.maintenance.reclaim_when_idle():
            pass
        # Keep the same native connection for both data_version reads. New publishers may run
        # during marking; any commit invalidates the scan before its first filesystem deletion.
        async with database.engine.connect() as connection:
            async with database.maintenance.use(control=True):
                version = (await connection.exec_driver_sql("PRAGMA data_version")).scalar_one()
                roots = await retained_values(connection, set(candidates))
                digest = artifacts.c.snapshot_json["digest"].as_string()
                roots.update(
                    await connection.scalars(
                        select(digest)
                        .where(
                            digest.in_(identities(candidates)),
                        )
                        .distinct()
                    )
                )
                manifests = [
                    SnapshotBlob.model_validate(value["manifest"])
                    for value in await connection.scalars(select(file_snapshots.c.snapshot_json))
                ]
                control = CaptureControl(service.settings.working_copies.prepare_timeout_seconds)
                store = SnapshotContentStore(service.artifacts.blobs)

                roots.update(
                    await owned_thread(partial(manifest_roots, manifests, store, control), control)
                )
                await connection.rollback()
            async with database.maintenance.try_reclaim() as idle:
                if (
                    idle
                    and (await connection.exec_driver_sql("PRAGMA data_version")).scalar_one()
                    == version
                ):
                    reclaimed = 0
                    for digest in candidates:
                        if digest not in roots:
                            service.artifacts.blobs.remove(digest)
                            reclaimed += 1
                    return reclaimed
        # Retain the cleanup journal and retry marking, never trust a stale reference set.
        await asyncio.sleep(0.1)
