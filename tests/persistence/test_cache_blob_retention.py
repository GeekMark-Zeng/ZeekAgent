"""Storage maintenance keeps referenced data and never stalls foreground execution."""

import asyncio
import os
import time

import pytest
from sqlalchemy import insert

from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.blobs import BlobStore
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings
from zeekagent.domain.resources import WorkspaceCreate
from zeekagent.service.internal.application.blob_retention import BlobRetention


@pytest.fixture
async def storage(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    connections = Connections(settings)
    await connections.open()
    try:
        yield connections.business, settings, BlobStore(tmp_path, 1048576)
    finally:
        await connections.close()


def old_blob(settings, store, data):
    digest = store.put(data)
    path = settings.data_dir / "blobs" / digest[7:]
    instant = time.time() - 172800
    os.utime(path, (instant, instant))
    return digest, path


async def test_only_old_unreferenced_blob_bytes_are_reclaimed(storage):
    database, settings, store = storage
    digest, orphan = old_blob(settings, store, b"unused failed capture")
    live_digest, live = old_blob(settings, store, b"referenced artifact")
    fresh_digest = store.put(b"new capture not published yet")
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(artifacts).values(id="artifact-retained", snapshot_json={"digest": live_digest})
        )
    result = await BlobRetention(database, settings, store).prune()
    assert digest in result.removed
    assert not orphan.exists()
    assert live.exists() and store.read(live_digest, len(b"referenced artifact"))
    assert store.read(fresh_digest, len(b"new capture not published yet"))


async def test_blob_collection_defers_immediately_while_execution_uses_storage(storage):
    database, settings, store = storage
    _, path = old_blob(settings, store, b"defer during execution")
    async with database.maintenance.use():
        async with asyncio.timeout(0.5):
            result = await BlobRetention(database, settings, store).prune()
    assert result.deferred and path.exists()
    assert not (await BlobRetention(database, settings, store).prune()).deferred
    assert not path.exists()


async def test_new_reference_during_marking_defers_sweep_instead_of_deleting_bytes(storage):
    database, settings, store = storage
    digest, path = old_blob(settings, store, b"newly retained during collection")

    class RacingRetention(BlobRetention):
        async def references(self, connection):
            roots = await super().references(connection)
            async with database.transaction() as transaction:
                await transaction.connection.execute(
                    insert(artifacts).values(
                        id="artifact-new-reference", snapshot_json={"digest": digest}
                    )
                )
            return roots

    result = await RacingRetention(database, settings, store).prune()
    assert result.deferred and not result.removed
    assert path.exists()


async def test_registered_project_intersecting_blob_storage_is_never_reclaimed(storage):
    database, settings, store = storage
    _, path = old_blob(settings, store, b"registered project content")
    await ResourceService(database).create_workspace(
        WorkspaceCreate(root_path=str(store.root)), "blob-project"
    )
    result = await BlobRetention(database, settings, store).prune()
    assert result.deferred and not result.removed
    assert path.read_bytes() == b"registered project content"
