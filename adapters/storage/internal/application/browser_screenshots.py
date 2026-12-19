"""Locate original screenshot artifacts recorded by an admitted browser verification."""

import asyncio
import json
from typing import Any

from sqlalchemy import select

from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.persistence.browser_reports import (
    browser_images,
    browser_reports,
)
from zeekagent.adapters.storage.internal.persistence.run_repository import visible_run_owner
from zeekagent.domain.browser_screenshots import BrowserScreenshot, BrowserScreenshots
from zeekagent.domain.errors import ErrorCode, ServiceError


def _unavailable() -> ServiceError:
    return ServiceError(
        ErrorCode.VERSION_CONFLICT, "The recorded browser evidence is unavailable.", 409
    )


def _screenshots(data: bytes) -> list[tuple[int, dict[str, Any]]]:
    try:
        report = json.loads(data)
    except (ValueError, UnicodeError) as exc:
        raise _unavailable() from exc
    if not isinstance(report, dict) or not isinstance(steps := report.get("steps"), list):
        raise _unavailable()
    result = []
    for index, step in enumerate(steps):
        if (
            not isinstance(step, dict)
            or step.get("tool") != "browser_take_screenshot"
            or step.get("status") != "success"
        ):
            continue
        files = step.get("artifacts")
        if not isinstance(files, list):
            raise _unavailable()
        images = [
            f
            for f in files
            if isinstance(f, dict) and f.get("media_type") in ("image/jpeg", "image/png")
        ]
        if len(images) != 1 or not isinstance(images[0].get("artifact_id"), str):
            raise _unavailable()
        result.append((index, images[0]))
    return result


async def browser_screenshots(
    service: ArtifactService, process: str, run: str, session: str, generation: int, report: str
) -> BrowserScreenshots:
    source = browser_reports.c
    owned = select(source.operation_id).where(
        source.process_id == process,
        source.run_id == run,
        source.generation == generation,
        source.report_artifact_id == report,
    )
    async with service.database.engine.connect() as connection:
        await connection.exec_driver_sql("BEGIN")
        owner = await visible_run_owner(connection, run)
        operation = await connection.scalar(owned)
    if owner != session or operation is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "Browser verification report not found.", 404
        )
    meta, data = await service.content(report)
    if not (
        meta.origin.get("kind") == "process"
        and meta.origin.get("stream") == "stdout"
        and meta.origin.get("process_id") == process
        and meta.origin.get("run_id") == run
        and meta.origin.get("complete") is True
    ):
        raise _unavailable()
    captures = await asyncio.to_thread(_screenshots, data)
    if not captures:
        return BrowserScreenshots(items=[])
    pinned = select(browser_images).where(
        browser_images.c.operation_id == operation,
        browser_images.c.session_id == session,
        browser_images.c.id.in_([capture["artifact_id"] for _, capture in captures]),
    )
    async with service.database.engine.connect() as connection:
        await connection.exec_driver_sql("BEGIN")
        if (
            await visible_run_owner(connection, run) != session
            or await connection.scalar(owned) != operation
        ):
            raise _unavailable()
        images = {row.id: row for row in await connection.execute(pinned)}
    items = []
    for step, capture in captures:
        image = images.get(capture["artifact_id"])
        if image is None or (image.digest, image.media) != (
            capture.get("digest"),
            capture.get("media_type"),
        ):
            raise _unavailable()
        items.append(
            BrowserScreenshot(
                step=step,
                artifact_id=image.id,
                filename=image.filename,
                digest=image.digest,
                media_type=image.media,
            )
        )
    return BrowserScreenshots(items=items)
