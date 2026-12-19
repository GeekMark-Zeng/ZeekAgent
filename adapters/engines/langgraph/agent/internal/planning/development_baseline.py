"""Prepare main execution baselines before model work, excluding other goals' private inputs."""

from typing import TYPE_CHECKING, Any, cast

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.development_files import overlaps
from zeekagent.adapters.storage.api.development_processes import absolute_key
from zeekagent.adapters.storage.api.development_repository import get_development
from zeekagent.adapters.storage.api.development_tables import development_file_reservations
from zeekagent.adapters.storage.api.file_ownership import root_key
from zeekagent.adapters.storage.api.file_ownership_tables import development_baselines
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest, utc_now

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def exclude_foreign_snapshot(
    tools: "FileToolMiddleware", snapshot: dict[str, Any]
) -> dict[str, Any]:
    assert tools.files is not None and tools.mutations is not None
    identity = tools.configuration.development_id
    async with tools.journal.database.engine.connect() as connection:
        reservations = (await connection.execute(select(development_file_reservations))).mappings()
        foreign = [
            absolute_key(row["root_key"].rsplit(":", 2)[0], row["path_key"])
            for row in reservations
            if row["development_id"] != identity
            and overlaps(
                absolute_key(tools.files.root),
                absolute_key(row["root_key"].rsplit(":", 2)[0], row["path_key"]),
            )
        ]
        if not foreign:
            return snapshot
        copy = await tools.copy()
        if copy is None:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The task workspace is missing.", 409)
        raw = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == snapshot["snapshot_id"],
                file_snapshots.c.workspace_id == copy.workspace_id,
            )
        )
    if raw is None or raw["manifest"]["digest"] != snapshot["digest"]:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The baseline source is unavailable.", 409
        )
    files, store = tools.files, tools.mutations.writes.store
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)

    def compose() -> tuple[SnapshotBlob, FileManifest]:
        # Inspect immutable metadata first; excluded file contents never enter this view.
        manifest = store.read_manifest(SnapshotBlob.model_validate(raw["manifest"]))

        def allowed(path: str) -> bool:
            control.check()
            return not any(overlaps(absolute_key(files.root, path), key) for key in foreign)

        reference = store.publish(
            (entry for entry in manifest.files if allowed(entry.path)),
            directories=(path for path in manifest.directories if allowed(path)),
        )
        return reference, store.verify(reference)

    reference, manifest = await owned_thread(compose, control)
    identifier = "snapshot_" + content_digest(
        {"run": tools.run.id, "view": "main_baseline", "manifest": reference.digest}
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
    return {
        "snapshot_id": identifier,
        "digest": reference.digest,
        "capture_config_digest": content_digest(
            {"source": snapshot, "excluded_foreign_paths": cast(JsonValue, sorted(foreign))}
        ),
    }


async def prepare_main_baseline(tools: "FileToolMiddleware") -> None:
    config = tools.configuration
    if (
        not config.task_scope_required
        or config.development_id is None
        or config.parent_agent_binding is not None
        or config.workflow is not None
        or tools.files is None
    ):
        return
    async with tools.file_lock:
        async with tools.journal.database.engine.connect() as connection:
            development = await get_development(connection, config.development_id)
            existing = await connection.scalar(
                select(development_baselines.c.snapshot_id).where(
                    development_baselines.c.development_id == development.id,
                    development_baselines.c.root_key == root_key(tools.files.root),
                )
            )
        if existing is not None and not development.baseline_refresh_required:
            return
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
            task_baseline,
        )

        identifier = await task_baseline(tools)
        tools.observer.context_diagnostics.append(
            Diagnostic(
                code="development_baseline_prepared",
                severity="info",
                message="The main task baseline is ready before model execution.",
                details={"development_id": development.id, "snapshot_id": identifier},
            )
        )
