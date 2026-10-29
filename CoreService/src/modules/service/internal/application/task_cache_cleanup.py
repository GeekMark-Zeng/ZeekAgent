"""Remove only retired task caches, never a registered project or uncertain task data."""

import asyncio
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from filelock import Timeout
from sqlalchemy import select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.storage.api.conversation_tables import workspaces
from zeekagent.modules.storage.api.task_cache_locks import cache_lock, valid_task_id

if TYPE_CHECKING:
    from zeekagent.modules.service.internal.application.resource_lifecycle import ResourceLifecycle


async def remove_task_caches(service: "ResourceLifecycle", task_ids: list[str]) -> None:
    base = service.settings.data_dir / "task-workspaces"
    async with service.database.engine.connect() as connection:
        projects = [
            Path(path)
            for path in await connection.scalars(select(workspaces.c.canonical_root))
            if path
        ]
    await asyncio.to_thread(_remove, base, projects, task_ids)


def _remove(base: Path, projects: list[Path], task_ids: list[str]) -> None:
    if base.is_symlink() or base.is_junction():
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The retired task cache container is unsafe.", 403
        )
    base = base.resolve()
    projects = [project.resolve() for project in projects]
    for identifier in task_ids:
        if not valid_task_id(identifier):
            continue
        lock = cache_lock(base.parent, identifier)
        try:
            with lock.acquire(timeout=0):
                remove_cache(base, projects, identifier)
        except Timeout:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The task cache is still in use.", 409
            ) from None


def remove_cache(base: Path, projects: list[Path], identifier: str) -> None:
    """Remove one validated cache while the caller owns its exclusive cache lock."""
    if not valid_task_id(identifier):
        raise ValueError("A valid task identifier is required.")
    if base.is_symlink() or base.is_junction():
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "The task cache container is unsafe.", 403)
    base = base.resolve()
    root = base / identifier
    if not root.exists():
        return
    resolved = root.resolve()
    if root.is_symlink() or root.is_junction() or not resolved.is_relative_to(base):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "The task cache path is unsafe.", 403)
    if any(
        resolved.is_relative_to(project.resolve()) or project.resolve().is_relative_to(resolved)
        for project in projects
    ):
        return
    for directory, folders, files in os.walk(root, followlinks=False):
        if any(
            (Path(directory) / name).is_symlink() or (Path(directory) / name).is_junction()
            for name in [*folders, *files]
        ):
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The task cache contains a link.", 403)
    shutil.rmtree(root)
