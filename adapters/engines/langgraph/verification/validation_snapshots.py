"""Project closed validation inputs without reading or publishing live workspace files."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.serialization import content_digest, utc_now

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def project_validation_snapshot(
    tools: "FileToolMiddleware", snapshot: dict[str, Any], manifest: FileManifest
) -> dict[str, Any]:
    """Persist a subset already selected from the verified immutable source manifest."""
    if manifest.canonical_bytes() == snapshot["manifest"].canonical_bytes():
        return snapshot
    copy = await tools.copy()
    assert copy is not None and tools.mutations is not None
    store = tools.mutations.writes.store
    reference = await owned_thread(
        lambda: store.publish(manifest.files, directories=manifest.directories),
        CaptureControl(tools.settings.working_copies.prepare_timeout_seconds),
    )
    identifier = "snapshot_" + content_digest(
        {"source": snapshot["snapshot_id"], "validation_inputs": reference.digest}
    ).removeprefix("sha256:")
    async with tools.journal.database.transaction() as transaction:
        await publish_snapshot(
            transaction,
            identifier=identifier,
            workspace_id=copy.workspace_id,
            session_id=copy.session_id,
            job_id=None,
            reference=reference,
            manifest=manifest,
            captured_at=utc_now(),
            owner_kind="run",
            owner_id=tools.run.id,
            run_id=tools.run.id,
        )
    return {**snapshot, "snapshot_id": identifier, "digest": reference.digest, "manifest": manifest}
