"""Fence candidate materialization and reclamation with task-scoped filesystem locks."""

import asyncio
import re
from pathlib import Path
from weakref import WeakValueDictionary

from filelock import FileLock, Timeout

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl

_owners: WeakValueDictionary[tuple[str, str], FileLock] = WeakValueDictionary()


def valid_task_id(identifier: str) -> bool:
    return re.fullmatch(r"agent_task_[a-f0-9]{32}", identifier) is not None


def cache_lock(data_dir: Path, identifier: str, *, owner: str | None = None) -> FileLock:
    if not valid_task_id(identifier):
        raise ValueError("A cache lock requires a valid task identifier.")
    directory = data_dir / "task-cache-locks"
    if directory.is_symlink() or directory.is_junction():
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "The cache lock container is unsafe.", 403)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (identifier + ".lock")
    if path.is_symlink() or path.is_junction():
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "The cache lock path is unsafe.", 403)
    key = (str(path.resolve()), owner or "")
    if owner is not None and (held := _owners.get(key)) is not None:
        return held
    lock = FileLock(path, thread_local=False)
    if owner is not None:
        _owners[key] = lock
    return lock


async def acquire_candidate(
    data_dir: Path, identifier: str, owner: str, control: CaptureControl
) -> FileLock:
    lock = cache_lock(data_dir, identifier, owner=owner)
    while True:
        control.check()
        try:
            lock.acquire(timeout=0)
            return lock
        except Timeout:
            # Cancellation remains responsive while an existing collector finishes.
            await asyncio.sleep(0.05)
