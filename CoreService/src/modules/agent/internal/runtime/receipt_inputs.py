"""Prove immutable command input compatibility without executing or changing receipts."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.operations import Operation
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.process_tables import processes
from zeekagent.modules.storage.api.working_copy_tables import file_snapshots

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


def closed_manifest(manifest: FileManifest, paths: list[str]) -> FileManifest | None:
    """Select exact files and complete directory trees from immutable input metadata."""
    indexed = {entry.path: entry for entry in manifest.files}
    known_directories = set(manifest.directories)
    for path in indexed:
        parts = path.split("/")
        known_directories.update("/".join(parts[:index]) for index in range(1, len(parts)))
    if (
        not paths
        or len(set(paths)) != len(paths)
        or any(
            path != "." and path not in indexed and path not in known_directories for path in paths
        )
    ):
        return None
    roots = [path for path in paths if path in known_directories]
    selected = {
        path
        for path in indexed
        if "." in paths or path in paths or any(path.startswith(root + "/") for root in roots)
    }
    directories = {
        "/".join(path.split("/")[:index])
        for path in selected | set(roots)
        for index in range(1, len(path.split("/")))
    }
    directories.update(
        path
        for path in known_directories
        if "." in paths or any(path == root or path.startswith(root + "/") for root in roots)
    )
    return FileManifest(
        files=tuple(indexed[path] for path in sorted(selected)),
        directories=tuple(sorted(directories)),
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
