"""Compose command inputs without reading developers' unfinished live files."""

import os
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import mutated_paths
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.development_files import overlaps
from zeekagent.adapters.storage.api.development_processes import absolute_key
from zeekagent.adapters.storage.api.development_tables import (
    development_file_reservations,
    developments,
)
from zeekagent.adapters.storage.api.file_ownership import exact_path, records, root_key
from zeekagent.adapters.storage.api.file_ownership_tables import development_baselines
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob, validate_snapshot_path
from zeekagent.domain.serialization import content_digest, utc_now

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def _path_key(path: str) -> str:
    return os.path.normcase(path).replace("\\", "/")


async def stable_main_snapshot(
    tools: "FileToolMiddleware",
    *,
    include_paths: list[str] | None = None,
    integrated_when_settled: bool = False,
) -> dict[str, Any] | None:
    """Freeze main's known inputs while the caller holds the shared file lock.

    A baseline is overlaid only with main-readable exact files and accepted,
    settled developer outputs. A live tree scan would discover unfinished child
    files and mutable ignore rules, so new inputs must be reserved, recorded by
    file mutations, or explicitly included. This partial view never represents
    a final integrated validation of the current workspace.

    None delegates to the existing child or ordinary workspace snapshot path.
    Integrated validation may request that fallback once all claims are settled
    and accepted and no other development reserves any part of this workspace.
    Authorization, execution epochs, and command write claims remain the caller's
    responsibility; constructing a snapshot grants no live write permission.
    """
    configuration = tools.configuration
    development_id = configuration.development_id
    if configuration.parent_agent_binding is not None or development_id is None:
        return None
    if tools.files is None or tools.mutations is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The command copy is not prepared.", 409)
    files = tools.files
    database = tools.journal.database
    key = root_key(files.root)
    copy = await tools.copy()
    if copy is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The command workspace is missing.", 409)
    async with database.engine.connect() as connection:
        ownership = await records(connection, development_id, files.root)
        reservations = (
            (await connection.execute(select(development_file_reservations))).mappings().all()
        )
        foreign = [
            absolute_key(row["root_key"].rsplit(":", 2)[0], row["path_key"])
            for row in reservations
            if row["development_id"] != development_id
            and overlaps(
                absolute_key(files.root),
                absolute_key(row["root_key"].rsplit(":", 2)[0], row["path_key"]),
            )
        ]
        if not ownership and not foreign:
            return None
        development = await connection.scalar(
            select(developments.c.snapshot_json).where(developments.c.id == development_id)
        )
        if development and development.get("baseline_refresh_required"):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Refresh the development baseline before preparing command inputs.",
                409,
            )
        baseline_id = await connection.scalar(
            select(development_baselines.c.snapshot_id).where(
                development_baselines.c.development_id == development_id,
                development_baselines.c.root_key == key,
            )
        )
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == baseline_id,
                file_snapshots.c.workspace_id == copy.workspace_id,
            )
        )
        tasks = {
            str(identifier): value
            for identifier, value in (
                await connection.execute(
                    select(agent_tasks.c.id, agent_tasks.c.snapshot_json).where(
                        agent_tasks.c.development_id == development_id
                    )
                )
            ).all()
        }
    if (
        integrated_when_settled
        and not foreign
        and all(
            not row["active"]
            and (row["main_takeover"] or tasks.get(row["task_id"], {}).get("status") == "accepted")
            for row in ownership
        )
    ):
        return None
    if saved is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "A stable development baseline is required before concurrent command execution.",
            409,
        )
    explicit = [validate_snapshot_path(path) for path in include_paths or []]
    recorded = await mutated_paths(database, copy.id)
    known_main = {
        row["path_key"]
        for row in reservations
        if row["root_key"] == key
        and row["development_id"] == development_id
        and row["executor"] == "main"
        and row["path_key"] != "."
    }
    known_main.update(path for path in recorded if path != ".")
    store = tools.mutations.writes.store
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
    accepted_ids: set[str] = set()
    excluded_ids: set[str] = set()
    excluded_paths: dict[str, str] = {}
    blocked_paths: set[str] = set()

    def compose() -> tuple[SnapshotBlob, FileManifest]:
        baseline = store.verify(SnapshotBlob.model_validate(saved["manifest"]))
        current = {item.path: item for item in baseline.files}
        directories = set(baseline.directories)
        aliases = {_path_key(path): path for path in current}
        indexed = {row["path_key"]: row for row in ownership}
        candidates = set(current) | known_main | set(explicit) | {row["path"] for row in ownership}
        for path in sorted(candidates):
            control.check()
            normalized = _path_key(path)
            path = aliases.get(normalized, path)
            claim = indexed.get(normalized)
            accepted = False
            if claim is not None:
                main = claim["main_takeover"]
                accepted = tasks.get(claim["task_id"], {}).get("status") == "accepted"
                if claim["active"] or not (main or accepted):
                    excluded_ids.add(claim["task_id"])
                    excluded_paths[path] = claim["task_id"]
                    continue
                if main:
                    accepted = False
            if any(overlaps(absolute_key(files.root, path), other) for other in foreign):
                blocked_paths.add(path)
                continue
            target = files.target(path)
            original = current.get(path)
            if original is None and claim is None and target.is_dir():
                # A directory record admits its name, never its unrecorded descendants.
                directories.add(path)
                continue
            exact_path(files.root, path)
            entry = None
            if target.exists():
                entry = store.put_file(
                    path,
                    files.bytes(path, control),
                    executable=original.executable if original is not None else False,
                )
            if accepted and claim is not None:
                if (entry.digest if entry is not None else None) != claim["settled_digest"]:
                    raise ServiceError(
                        ErrorCode.MERGE_CONFLICT,
                        "An accepted dependency changed after its task settled.",
                        409,
                    )
                accepted_ids.add(claim["task_id"])
            if entry is None:
                current.pop(path, None)
            else:
                current[path] = entry
                aliases[normalized] = path
        for path in current:
            parts = path.split("/")
            directories.update("/".join(parts[:index]) for index in range(1, len(parts)))
        reference = store.publish(current.values(), directories=directories)
        return reference, store.verify(reference)

    reference, manifest = await owned_thread(compose, control)
    capture_config_digest = content_digest(
        {
            "view": "stable_main_and_accepted_dependencies",
            "baseline_snapshot_id": baseline_id,
            "accepted_task_ids": [value for value in sorted(accepted_ids)],
            "excluded_task_ids": [value for value in sorted(excluded_ids)],
            "excluded_foreign_paths": [value for value in sorted(blocked_paths)],
            "integrated": False,
        }
    )
    identifier = "snapshot_" + content_digest(
        {
            "run": tools.run.id,
            "manifest": reference.digest,
            "input": capture_config_digest,
        }
    ).removeprefix("sha256:")
    async with database.transaction() as transaction:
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
        "capture_config_digest": capture_config_digest,
        "manifest": manifest,
        "store": store,
        "integrated": False,
        "baseline_snapshot_id": baseline_id,
        "accepted_task_ids": sorted(accepted_ids),
        "excluded_task_ids": sorted(excluded_ids),
        "excluded_task_paths": excluded_paths,
        "excluded_foreign_paths": sorted(blocked_paths),
    }
