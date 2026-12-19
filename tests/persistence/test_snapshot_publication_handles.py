"""Fresh snapshot publication returns its exact immutable artifact handles."""

from sqlalchemy import select

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.blobs import BlobStore
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.domain.serialization import utc_now


async def test_fresh_publication_returns_scoped_deduplicated_handles_and_replay_preserves_them(
    execution, tmp_path
):
    runs, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    workspace_id = (await ResourceService(runs.database).get_session(session)).workspace_id
    store = SnapshotContentStore(BlobStore(tmp_path / "content", 1024 * 1024))
    first = store.put_file("first.txt", b"identical bytes")
    second = store.put_file("second.txt", b"identical bytes")
    reference = store.publish([first, second])
    options = {
        "identifier": "publication",
        "workspace_id": workspace_id,
        "session_id": session,
        "job_id": None,
        "reference": reference,
        "manifest": store.verify(reference),
        "captured_at": utc_now(),
        "owner_kind": "test",
        "owner_id": "owner",
        "preferred_path": "first.txt",
    }
    async with runs.database.transaction() as transaction:
        handles = await publish_snapshot(transaction, **options)
    assert handles is not None
    assert set(handles) == {reference.digest, first.digest}
    async with runs.database.transaction() as transaction:
        replay = await publish_snapshot(transaction, **options)
    assert replay is None
    async with runs.database.engine.connect() as connection:
        rows = list(
            await connection.scalars(
                select(artifacts.c.snapshot_json).where(artifacts.c.id.in_(handles.values()))
            )
        )
    assert len(rows) == 2
    assert {row["digest"] for row in rows} == set(handles)
    assert all(row["origin"]["snapshot_id"] == "publication" for row in rows)
    assert {row["filename"] for row in rows} == {"first.txt", "manifest.json"}
