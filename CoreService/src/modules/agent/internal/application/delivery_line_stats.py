"""Bounded read-only line statistics from verified immutable artifact bytes."""

import asyncio
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import Run
from zeekagent.modules.contracts.api.line_stats import MAX_MATCHES as MAX_MATCHES
from zeekagent.modules.contracts.api.line_stats import count_lines as count_lines
from zeekagent.modules.contracts.api.line_stats import text_lines as text_lines
from zeekagent.modules.storage.api.artifact_tables import artifacts
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.blobs import BlobStore

MAX_BYTES = 4 * 1024 * 1024


@lru_cache(maxsize=512)
def stored_counts(
    root: str, before: tuple[str, int] | None, after: tuple[str, int] | None
) -> dict[str, Any]:
    store = BlobStore(Path(root), MAX_BYTES)
    # Exceptions are deliberately not cached: restored bytes may become readable later.
    return count_lines(*(store.read(*side) if side else b"" for side in (before, after)))


async def enrich_files(
    service: ArtifactService, files: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    pending = [
        item
        for item in files
        if "added_lines" not in item
        and item.get("line_stats_unavailable") in {None, "binary_or_non_utf8"}
    ]
    identifiers = {
        item.get(f"{side}_artifact_id") for item in pending for side in ("before", "after")
    }
    if not pending:
        return files
    pending_ids = {id(item) for item in pending}
    async with service.database.engine.connect() as connection:
        rows = await connection.scalars(
            select(artifacts.c.snapshot_json).where(
                artifacts.c.id.in_(identifiers - {None}),
            )
        )
        metadata = {item["id"]: item for item in rows}

    def render() -> list[dict[str, Any]]:
        result = []
        for item in files:
            if id(item) not in pending_ids:
                result.append(item)
                continue
            reason = "intervening_changes" if item.get("continuous") is False else None
            sides: list[tuple[str, int] | None] = []
            for side in ("before", "after"):
                absent = item.get("kind") == ("add" if side == "before" else "delete")
                meta = metadata.get(item.get(f"{side}_artifact_id"))
                if absent:
                    sides.append(None)
                elif (
                    not meta
                    or meta.get("status") != "ready"
                    or (item.get(f"{side}_hash") and item[f"{side}_hash"] != meta["digest"])
                ):
                    reason = reason or "snapshot_unavailable"
                    sides.append(None)
                else:
                    sides.append((meta["digest"], meta["byte_length"]))
            if sum(side[1] for side in sides if side) > MAX_BYTES:
                reason = reason or "size_limit"
            try:
                stats = (
                    {"line_stats_unavailable": reason}
                    if reason
                    else stored_counts(str(service.blobs.root.parent), sides[0], sides[1])
                )
            except (ServiceError, OSError, ValueError):
                stats = {"line_stats_unavailable": "snapshot_unavailable"}
            enriched = {**item, **stats}
            if "added_lines" in stats:
                enriched.pop("line_stats_unavailable", None)
            result.append(enriched)
        return result

    return await asyncio.to_thread(render)


async def enrich_run(service: ArtifactService, run: Run) -> Run:
    """Enrich legacy read projections without mutating history or changing run versions."""
    phases = []
    confirmed: dict[str, dict[str, Any]] | None = None
    for phase in run.phases:
        delivery = phase.details.get("delivery")
        saved_files = delivery.get("files") if isinstance(delivery, dict) else None
        if isinstance(delivery, dict) and isinstance(saved_files, list):
            files = [item for item in saved_files if isinstance(item, dict)]
            if any(item.get("line_stats_unavailable") == "intervening_changes" for item in files):
                if confirmed is None:
                    from zeekagent.modules.agent.internal.application.run_change_views import (
                        RunChangeViews,
                    )

                    _, recorded, unknown, active, _ = await RunChangeViews(service).recorded(run.id)
                    confirmed = (
                        {} if unknown or active else {item["path"]: item for item in recorded}
                    )
                repaired = []
                for item in files:
                    path = item.get("path")
                    current = confirmed.get(path) if isinstance(path, str) else None
                    repaired.append(repair_legacy_file(item, current))
                files = repaired
            files = await enrich_files(service, files)
            phase = phase.model_copy(
                update={"details": {**phase.details, "delivery": {**delivery, "files": files}}}
            )
        phases.append(phase)
    return run.model_copy(update={"phases": phases})


def repair_legacy_file(item: dict[str, Any], current: dict[str, Any] | None) -> dict[str, Any]:
    """Correct candidate-contaminated projections only when recorded endpoints still agree."""
    if (
        item.get("line_stats_unavailable") != "intervening_changes"
        or current is None
        or current.get("continuous") is not True
        or any(item.get(key) != current.get(key) for key in ("kind", "before_hash", "after_hash"))
    ):
        return item
    return {
        key: value
        for key, value in {**item, **current}.items()
        if key not in {"added_lines", "deleted_lines", "line_stats_unavailable"}
    }
