"""Bounded read-only line statistics from verified immutable artifact bytes."""

import asyncio
import codecs
import difflib
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import Run
from zeekagent.persistence.artifact_tables import artifacts
from zeekagent.persistence.blobs import BlobStore

MAX_BYTES = 4 * 1024 * 1024
MAX_MATCHES = 2_000_000


def text_lines(data: bytes) -> list[str]:
    """Decode Unicode text by its explicit BOM, never by its filename extension."""
    encoding = (
        "utf-32"
        if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE))
        else "utf-16"
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        else "utf-8-sig"
    )
    value = data.decode(encoding)
    if any(ord(char) < 32 and char not in "\t\r\n\f" for char in value):
        raise ValueError("Binary content")
    return value.splitlines(keepends=True)


def count_lines(before: bytes, after: bytes) -> dict[str, Any]:
    try:
        left, right = (text_lines(value) for value in (before, after))
    except (UnicodeError, ValueError):
        return {"line_stats_unavailable": "binary_or_non_utf8"}
    # Trim unchanged edges before bounding repetitive-content matching work.
    start = 0
    while start < min(len(left), len(right)) and left[start] == right[start]:
        start += 1
    left, right = left[start:], right[start:]
    end = 0
    while end < min(len(left), len(right)) and left[-end - 1] == right[-end - 1]:
        end += 1
    if end:
        left, right = left[:-end], right[:-end]
    counts = Counter(right)
    if sum(counts[line] for line in left) > MAX_MATCHES:
        return {"line_stats_unavailable": "comparison_limit"}
    added = deleted = 0
    for kind, a, b, c, d in difflib.SequenceMatcher(
        None, left, right, autojunk=False
    ).get_opcodes():
        if kind != "equal":
            added += d - c
            deleted += b - a
    return {"added_lines": added, "deleted_lines": deleted}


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
                    from zeekagent.application.run_change_views import RunChangeViews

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
