"""Reclaim verified task copies independently of conversation deletion."""

import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path
from stat import S_ISDIR, S_ISREG
from uuid import uuid4

from filelock import Timeout
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.agent_task_lease_tables import agent_task_leases
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.api.task_cache_locks import cache_lock, valid_task_id
from zeekagent.adapters.storage.api.task_cache_state import inspect_cache
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob

logger = logging.getLogger(__name__)
RETIRED_NAME = re.compile(r"\.gc-(agent_task_[a-f0-9]{32})-[a-f0-9]{32}")


@dataclass
class CacheRetentionResult:
    removed: list[str] = field(default_factory=list)
    reclaimed_bytes: int = 0
    protected: int = 0


def inspect_tree(
    base: Path, root: Path, projects: list[Path], control: CaptureControl | None = None
) -> tuple[int, float]:
    if base.is_symlink() or base.is_junction() or root.is_symlink() or root.is_junction():
        raise ValueError("Linked task caches cannot be reclaimed.")
    resolved = root.resolve()
    if resolved.parent != base.resolve() or any(
        resolved.is_relative_to(project) or project.is_relative_to(resolved) for project in projects
    ):
        raise ValueError("The cache is outside its container or overlaps a project.")
    root_state = root.stat()
    if not S_ISDIR(root_state.st_mode):
        raise ValueError("A task cache must be a directory.")
    size, latest = 0, root_state.st_mtime
    for directory, folders, files in os.walk(root, followlinks=False):
        for name in [*folders, *files]:
            if control is not None:
                control.check()
            entry = Path(directory) / name
            if entry.is_symlink() or entry.is_junction():
                raise ValueError("Linked task cache entries cannot be reclaimed.")
            try:
                stat = entry.stat()
            except FileNotFoundError:
                continue
            latest = max(latest, stat.st_mtime)
            if S_ISREG(stat.st_mode):
                size += stat.st_size
    return size, latest


class TaskCacheRetention:
    def __init__(
        self,
        database: Database,
        settings: AppSettings,
        *,
        idle_seconds: float = 86400,
        max_bytes: int = 2 * 1024 * 1024 * 1024,
    ) -> None:
        if idle_seconds <= 0 or max_bytes < 1:
            raise ValueError("Cache retention requires positive age and size limits.")
        self.database, self.settings = database, settings
        self.idle_seconds, self.max_bytes = idle_seconds, max_bytes
        self.store = SnapshotContentStore(ArtifactService(database, settings).blobs)

    async def prune(self) -> CacheRetentionResult:
        result = CacheRetentionResult()
        base = self.settings.data_dir / "task-workspaces"
        if not base.exists():
            return result
        if base.is_symlink() or base.is_junction():
            result.protected += 1
            return result
        async with self.database.maintenance.use(control=True):
            async with self.database.engine.connect() as connection:
                paths = [
                    Path(value)
                    for value in await connection.scalars(select(workspaces.c.canonical_root))
                    if value
                ]
            control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)
            projects = await owned_thread(lambda: [path.resolve() for path in paths], control)
            entries = []
            for root in await owned_thread(lambda: list(base.iterdir()), control):
                retired_match = RETIRED_NAME.fullmatch(root.name)
                if not valid_task_id(root.name) and retired_match is None:
                    continue
                try:
                    size, used = await owned_thread(
                        partial(inspect_tree, base, root, projects, control), control
                    )
                    entries.append((used, root, size, retired_match is not None))
                except (OSError, ValueError):
                    result.protected += 1
            total = sum(item[2] for item in entries)
            verified: set[tuple[str, int]] = set()
            activity, accepted = await self._activity([item[1].name for item in entries])
            for used, root, size, retired in sorted(
                entries,
                key=lambda item: (
                    0 if item[3] or item[1].name in accepted else 1,
                    max(item[0], activity.get(item[1].name, 0)),
                    item[1].name,
                ),
            ):
                match = RETIRED_NAME.fullmatch(root.name)
                identifier = match[1] if match is not None else root.name
                lock = cache_lock(self.settings.data_dir, identifier)
                try:
                    lock.acquire(timeout=0)
                except Timeout:
                    result.protected += 1
                    continue
                try:
                    if retired:
                        async with self.database.engine.connect() as connection:
                            exists = await connection.scalar(
                                select(agent_tasks.c.id).where(agent_tasks.c.id == identifier)
                            )
                            saved = await inspect_cache(connection, identifier) if exists else None
                        if exists and saved is None:
                            result.protected += 1
                            continue
                        if saved is not None:
                            await owned_thread(
                                partial(self._verify, saved.snapshots, verified, control), control
                            )
                            async with self.database.transaction() as transaction:
                                current = await inspect_cache(transaction.connection, identifier)
                                if current is None or current.task != saved.task:
                                    result.protected += 1
                                    continue
                        await owned_thread(
                            partial(self._discard, base, root, projects, control), control
                        )
                        total -= size
                        result.reclaimed_bytes += size
                        continue
                    async with self.database.engine.connect() as connection:
                        state = await inspect_cache(connection, identifier)
                    if state is None:
                        result.protected += 1
                        continue
                    if (
                        not state.retired
                        and time.time() - max(used, state.last_used) < self.idle_seconds
                        and total <= self.max_bytes
                    ):
                        continue
                    await owned_thread(
                        partial(self._verify, state.snapshots, verified, control), control
                    )
                    # Rename is fenced by the same write lock used for task state transitions.
                    # Recursive removal then runs without holding a business write transaction.
                    async with self.database.transaction() as transaction:
                        current = await inspect_cache(transaction.connection, identifier)
                        if current is None or current.task != state.task:
                            result.protected += 1
                            continue
                        trash = base / f".gc-{identifier}-{uuid4().hex}"
                        await owned_thread(
                            partial(self._retire, base, root, trash, projects), control
                        )
                    await owned_thread(
                        partial(self._discard, base, trash, projects, control), control
                    )
                    total -= size
                    result.removed.append(identifier)
                    result.reclaimed_bytes += size
                except (OSError, ValueError, ServiceError):
                    result.protected += 1
                    logger.warning(
                        "A task cache was retained because safe reclamation could not be proven."
                    )
                finally:
                    lock.release()
        return result

    async def _activity(self, identifiers: list[str]) -> tuple[dict[str, float], set[str]]:
        activity: dict[str, float] = {}
        accepted: set[str] = set()
        async with self.database.engine.connect() as connection:
            for offset in range(0, len(identifiers), 400):
                rows = await connection.execute(
                    select(
                        agent_tasks.c.id,
                        agent_task_leases.c.updated_at,
                        agent_tasks.c.snapshot_json["status"].as_string(),
                        agent_tasks.c.snapshot_json["managed_by"].as_string(),
                    )
                    .outerjoin(agent_task_leases, agent_task_leases.c.task_id == agent_tasks.c.id)
                    .where(agent_tasks.c.id.in_(identifiers[offset : offset + 400]))
                )
                for identifier, timestamp, status, managed_by in rows:
                    if timestamp:
                        try:
                            activity[identifier] = datetime.fromisoformat(timestamp).timestamp()
                        except ValueError:
                            activity[identifier] = float("inf")
                    if (
                        status == "accepted"
                        or managed_by == "verification"
                        and status == "succeeded"
                    ):
                        accepted.add(identifier)
        return activity, accepted

    def _verify(
        self,
        references: tuple[SnapshotBlob, ...],
        verified: set[tuple[str, int]],
        control: CaptureControl,
    ) -> None:
        for reference in references:
            manifest = self.store.read_manifest(reference)
            for entry in manifest.files:
                control.check()
                key = (entry.digest, entry.byte_length)
                if key not in verified:
                    self.store.blobs.read(*key)
                    verified.add(key)

    @staticmethod
    def _retire(base: Path, root: Path, trash: Path, projects: list[Path]) -> None:
        resolved = root.resolve()
        if (
            base.is_symlink()
            or base.is_junction()
            or root.is_symlink()
            or root.is_junction()
            or resolved.parent != base.resolve()
            or any(
                resolved.is_relative_to(project) or project.is_relative_to(resolved)
                for project in projects
            )
        ):
            raise ValueError("The cache changed before retirement.")
        root.rename(trash)

    @staticmethod
    def _discard(base: Path, root: Path, projects: list[Path], control: CaptureControl) -> None:
        inspect_tree(base, root, projects, control)
        for directory, folders, files in os.walk(root, topdown=False, followlinks=False):
            for name in files:
                control.check()
                (Path(directory) / name).unlink()
            for name in folders:
                control.check()
                (Path(directory) / name).rmdir()
        control.check()
        root.rmdir()
