"""Prove immutable command input compatibility without executing or changing receipts."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.ports.api.blob_identity import content_digest
from zeekagent.verification.snapshot_scopes import (
    closed_manifest as closed_manifest,
)

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def matching_inputs(
    parent: "FileToolMiddleware", operation: Operation, snapshot: dict[str, Any]
) -> dict[str, Any] | None:
    """A scoped receipt is valid only for the exact bytes it could actually read."""
    action = operation.normalized_action
    source_digest = action.get("snapshot_digest")
    if source_digest == snapshot["digest"]:
        return {"source_snapshot_digest": source_digest, "input_paths": None}
    arguments = action.get("arguments", {})
    paths = arguments.get("input_paths") if isinstance(arguments, dict) else None
    if not isinstance(paths, list) or not paths or not all(isinstance(path, str) for path in paths):
        return None
    try:
        async with parent.journal.database.engine.connect() as connection:
            owned = set(
                await connection.scalars(
                    select(file_snapshots.c.id).where(
                        file_snapshots.c.id.in_(
                            [action.get("before_snapshot_id"), snapshot["snapshot_id"]]
                        ),
                        file_snapshots.c.workspace_id == parent.configuration.workspace_id,
                    )
                )
            )
        if owned != {action.get("before_snapshot_id"), snapshot["snapshot_id"]}:
            return None
        snapshots = PipelineSnapshots(parent)
        original = await snapshots.manifest(
            {
                "snapshot_id": action.get("before_snapshot_id"),
                "digest": source_digest,
            }
        )
        current = await snapshots.manifest(snapshot)
        exact_paths = [str(path) for path in paths]
        before = closed_manifest(original, exact_paths)
        after = closed_manifest(current, exact_paths)
        if (
            before is None
            or after is None
            or before.canonical_bytes() != original.canonical_bytes()
            or content_digest(before.canonical_bytes()) != source_digest
            or before.canonical_bytes() != after.canonical_bytes()
        ):
            return None
        return {"source_snapshot_digest": source_digest, "input_paths": sorted(paths)}
    except (ServiceError, ValueError, KeyError):
        return None


async def process_input_digests(
    parent: "FileToolMiddleware",
    snapshot: dict[str, Any],
    identifiers: list[str],
) -> dict[str, str]:
    """Return compatible input identities; the caller still enforces process ownership."""
    if not identifiers:
        return {}
    async with parent.journal.database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(processes.c.id, operations.c.snapshot_json)
                .join(operations, operations.c.id == processes.c.operation_id)
                .where(processes.c.id.in_(identifiers))
            )
        ).all()
    matches = {}
    for identifier, value in rows:
        operation = Operation.model_validate(value)
        if operation.normalized_action.get("tool") != "run_validation":
            continue
        proof = await matching_inputs(parent, operation, snapshot)
        if proof:
            matches[identifier] = str(proof["source_snapshot_digest"])
    return matches
