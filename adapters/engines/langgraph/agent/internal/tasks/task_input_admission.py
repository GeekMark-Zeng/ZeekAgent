"""Reject empty explicit read views before allocating or resuming a worker."""

from typing import TYPE_CHECKING

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.security.task_read_scope import scoped_manifest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def require_selected_inputs(
    tools: "FileToolMiddleware", contract: AgentTaskContract, baseline_id: str | None
) -> None:
    """Inspect immutable metadata only; retain pending dependency and new-file semantics."""
    if not contract.read_paths or contract.writable_paths or contract.depends_on:
        return
    saved = None
    if baseline_id is not None:
        async with tools.journal.database.engine.connect() as connection:
            saved = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == baseline_id,
                    file_snapshots.c.workspace_id == tools.configuration.workspace_id,
                )
            )
    if saved is not None and tools.mutations is not None:
        store = tools.mutations.writes.store
        manifest = await owned_thread(
            lambda: store.read_manifest(SnapshotBlob.model_validate(saved["manifest"])),
            CaptureControl(tools.settings.working_copies.prepare_timeout_seconds),
        )
        selected = scoped_manifest(manifest, contract.read_paths)
        if selected.files or selected.directories:
            return
    raise ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The explicit task read scope has no inputs in its admitted frozen snapshot. "
        "No worker was started or resumed; existing task progress is preserved. "
        "Check the selected relative paths and capture exclusions. Inputs reserved by another "
        "unfinished goal remain protected: continue that owning goal or settle its dependencies. "
        "Creating replacement workers or removing read_paths cannot resolve unavailable inputs.",
        409,
        details={
            "reason": "task_read_inputs_unavailable",
            "baseline_snapshot_id": baseline_id,
            "read_paths": [target.model_dump(mode="json") for target in contract.read_paths],
        },
    )
