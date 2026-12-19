"""Freeze closed module inputs and compose authoritative delivery versions without live reads."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    candidate_snapshot,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import (
    FileManifest,
    SnapshotBlob,
    SnapshotFile,
    validate_snapshot_path,
)
from zeekagent.domain.serialization import content_digest, utc_now

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def _paths(paths: list[str]) -> list[str]:
    try:
        for path in paths:
            validate_snapshot_path(path)
            if len(path) > 4096 or any(character in path for character in "*?[]\r\n"):
                raise ValueError("Module inputs require exact relative file paths.")
            if any(part.endswith((" ", ".")) for part in path.split("/")):
                raise ValueError("Module input paths cannot contain platform aliases.")
        if len({path.casefold() for path in paths}) != len(paths):
            raise ValueError("Module input paths must be unique without case aliases.")
        keys = {path.casefold() for path in paths}
        for path in keys:
            parts = path.split("/")
            if any("/".join(parts[:index]) in keys for index in range(1, len(parts))):
                raise ValueError("A module input file cannot also be a parent directory.")
    except (TypeError, ValueError) as error:
        raise ServiceError(ErrorCode.INVALID_REQUEST, str(error), 422) from error
    return sorted(paths)


def _aliases(manifest: FileManifest) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for path in [*(entry.path for entry in manifest.files), *manifest.directories]:
        for index in range(1, len(path.split("/")) + 1):
            key = "/".join(path.split("/")[:index])
            previous = aliases.setdefault(key.casefold(), key)
            if previous != key:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "A module snapshot contains conflicting path aliases.",
                    409,
                )
    return aliases


async def _manifest(tools: "FileToolMiddleware", snapshot: dict[str, Any]) -> FileManifest:
    copy = await tools.copy()
    if copy is None or tools.mutations is None or tools.configuration.development_id is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "A module workspace is required.", 409)
    async with tools.journal.database.engine.connect() as connection:
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == snapshot.get("snapshot_id"),
                file_snapshots.c.workspace_id == copy.workspace_id,
            )
        )
    if saved is None or saved["manifest"]["digest"] != snapshot.get("digest"):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The module input snapshot is unavailable or changed.",
            409,
        )
    reference = SnapshotBlob.model_validate(saved["manifest"])
    store = tools.mutations.writes.store
    manifest = await owned_thread(
        lambda: store.verify(reference),
        CaptureControl(tools.settings.working_copies.prepare_timeout_seconds),
    )
    _aliases(manifest)
    return manifest


def _select(
    manifest: FileManifest, snapshot: dict[str, Any], paths: list[str]
) -> dict[str, SnapshotFile | None]:
    declared = snapshot.get("input_paths")
    if declared is not None:
        if not isinstance(declared, list) or not all(isinstance(path, str) for path in declared):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Invalid declared module inputs.", 409
            )
        if set(paths) - set(_paths(declared)):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "A projected snapshot cannot supply inputs outside its declared file scope.",
                409,
            )
    indexed = {entry.path: entry for entry in manifest.files}
    aliases = _aliases(manifest)
    directories = set(manifest.directories) | {
        path for path in aliases.values() if path not in indexed
    }
    selected: dict[str, SnapshotFile | None] = {}
    for path in paths:
        for index in range(1, len(path.split("/")) + 1):
            prefix = "/".join(path.split("/")[:index])
            if aliases.get(prefix.casefold(), prefix) != prefix:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "A declared module input aliases a different snapshot path.",
                    409,
                )
            if index < len(path.split("/")) and prefix in indexed:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "A declared input has a snapshot file as its parent.",
                    409,
                )
        if path in directories:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Declare module input files, not directories.", 422
            )
        selected[path] = indexed.get(path)
    return selected


async def _publish(
    tools: "FileToolMiddleware", paths: list[str], entries: dict[str, SnapshotFile | None]
) -> dict[str, Any]:
    copy = await tools.copy()
    development_id = tools.configuration.development_id
    if copy is None or tools.mutations is None or development_id is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "A module workspace is required.", 409)
    directories = {
        "/".join(path.split("/")[:index])
        for path in paths
        for index in range(1, len(path.split("/")))
    }
    store = tools.mutations.writes.store
    manifest = FileManifest(
        files=tuple(entry for path in paths if (entry := entries[path]) is not None),
        directories=tuple(sorted(directories)),
    )
    _aliases(manifest)
    reference = await owned_thread(
        lambda: store.publish(manifest.files, directories=manifest.directories),
        CaptureControl(tools.settings.working_copies.prepare_timeout_seconds),
    )
    _, policy_digest = await PipelineSnapshots(tools).capture_configuration(copy.workspace_id)
    scope_digest = content_digest(
        {"view": "closed_module_inputs", "input_paths": [path for path in paths]}
    )
    identifier = "snapshot_" + content_digest(
        {
            "development_id": development_id,
            "workspace_id": copy.workspace_id,
            "manifest": reference.digest,
            "scope_digest": scope_digest,
            "capture_config_digest": policy_digest,
        }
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
            owner_kind="development",
            owner_id=development_id,
            run_id=tools.run.id,
        )
    return {
        "snapshot_id": identifier,
        "digest": reference.digest,
        "capture_config_digest": policy_digest,
        "scope_digest": scope_digest,
        "input_paths": [path for path in paths],
        "file_digests": {
            path: entry.digest if (entry := entries[path]) is not None else None for path in paths
        },
    }


async def project_snapshot(
    tools: "FileToolMiddleware", snapshot: dict[str, Any], input_paths: list[str]
) -> dict[str, Any]:
    """Project stored input, preserving explicit absence without consulting the workspace."""
    paths = _paths(input_paths)
    manifest = await _manifest(tools, snapshot)
    return await _publish(tools, paths, _select(manifest, snapshot, paths))


async def compose_file_sources(
    tools: "FileToolMiddleware", sources: list[tuple[dict[str, Any], list[str]]]
) -> dict[str, Any]:
    entries: dict[str, SnapshotFile | None] = {}
    for snapshot, paths in sources:
        if set(entries).intersection(paths):
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Snapshot source files overlap.", 409)
        entries.update(_select(await _manifest(tools, snapshot), snapshot, _paths(paths)))
    return await _publish(tools, sorted(entries), entries)


async def capture_delivery(tools: "FileToolMiddleware", input_paths: list[str]) -> dict[str, Any]:
    """Freeze an owner's private inputs without settling or transferring its live file claim."""
    paths = _paths(input_paths)
    if tools.configuration.parent_agent_binding is not None and tools.read_view is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "A developer delivery requires its private read view.",
            409,
        )
    snapshot = await candidate_snapshot(tools, include_paths=paths)
    unavailable = {
        path.casefold()
        for path in [
            *snapshot.get("excluded_task_paths", {}),
            *snapshot.get("excluded_foreign_paths", []),
        ]
    }
    if any(
        path.casefold() == denied or path.casefold().startswith(denied + "/")
        for path in paths
        for denied in unavailable
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "A main delivery cannot include active or unaccepted child inputs.",
            409,
        )
    return await project_snapshot(tools, snapshot, paths)


async def compose_scope_snapshot(
    tools: "FileToolMiddleware",
    baseline_snapshot: dict[str, Any],
    deliveries: list[tuple[dict[str, Any], list[str]]],
    input_paths: list[str],
) -> dict[str, Any]:
    """Overlay accepted module versions; callers validate acceptance and file ownership."""
    paths = _paths(input_paths)
    baseline = await _manifest(tools, baseline_snapshot)
    overlays: dict[str, SnapshotFile | None] = {}
    aliases = _aliases(baseline)
    for snapshot, owned_paths in deliveries:
        owned = _paths(owned_paths)
        manifest = await _manifest(tools, snapshot)
        for path, entry in _select(manifest, snapshot, owned).items():
            for index in range(1, len(path.split("/")) + 1):
                prefix = "/".join(path.split("/")[:index])
                if aliases.setdefault(prefix.casefold(), prefix) != prefix:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Module deliveries contain conflicting canonical path aliases.",
                        409,
                    )
            if path in overlays and overlays[path] != entry:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Module deliveries contain conflicting authoritative file versions.",
                    409,
                )
            overlays[path] = entry
    selected = _select(
        baseline, baseline_snapshot, [path for path in paths if path not in overlays]
    )
    selected.update({path: overlays[path] for path in paths if path in overlays})
    return await _publish(tools, paths, selected)
