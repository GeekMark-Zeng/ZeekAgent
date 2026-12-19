"""Collect aged unreferenced bytes while retaining all durable snapshot records."""

import re
import time
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from sqlalchemy import JSON, func, select, true
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.blobs import BlobStore
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.adapters.storage.api.tables import metadata
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.config import AppSettings
from zeekagent.domain.file_snapshots import SnapshotBlob


@dataclass
class BlobRetentionResult:
    removed: list[str] = field(default_factory=list)
    deferred: bool = False


class BlobRetention:
    def __init__(
        self,
        database: Database,
        settings: AppSettings,
        store: BlobStore,
        *,
        idle_seconds: float = 86400,
        batch_size: int = 256,
        check_seconds: float = 3600,
    ) -> None:
        if idle_seconds <= 0 or batch_size < 1 or check_seconds < 0:
            raise ValueError("Blob retention requires positive age and batch limits.")
        self.database, self.settings, self.store = database, settings, store
        self.idle_seconds, self.batch_size = idle_seconds, batch_size
        self.check_seconds = check_seconds
        self.next_check = 0.0

    async def references(self, connection: AsyncConnection) -> set[str]:
        roots: set[str] = set()
        # SQLite projects only digest values; large history bodies are not loaded into Python.
        for table in metadata.sorted_tables:
            for column in table.c:
                if not isinstance(column.type, JSON):
                    continue
                tree = func.json_tree(column).table_valued("value", "type")
                roots.update(
                    await connection.scalars(
                        select(tree.c.value)
                        .select_from(table.join(tree, true()))
                        .where(
                            tree.c.type == "text",
                            func.length(tree.c.value) == 71,
                            tree.c.value.like("sha256:%"),
                        )
                    )
                )
        store = SnapshotContentStore(self.store)
        control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)
        async for value in await connection.stream_scalars(select(file_snapshots.c.snapshot_json)):
            reference = SnapshotBlob.model_validate(value["manifest"])
            manifest = await owned_thread(partial(store.read_manifest, reference), control)
            roots.add(reference.digest)
            roots.update(entry.digest for entry in manifest.files)
        return roots

    async def prune(self) -> BlobRetentionResult:
        result = BlobRetentionResult()
        if time.monotonic() < self.next_check:
            result.deferred = True
            return result
        root = self.store.root
        if not root.exists():
            return result
        if root.is_symlink() or root.is_junction():
            result.deferred = True
            return result
        # Do not even begin an optional full reference scan while work already owns the gate.
        async with self.database.maintenance.try_reclaim() as idle:
            if not idle:
                result.deferred = True
                return result
        async with self.database.engine.connect() as connection:
            async with self.database.maintenance.use(control=True):
                version = (await connection.exec_driver_sql("PRAGMA data_version")).scalar_one()
                pending = await connection.scalar(
                    select(operations.c.id)
                    .where(operations.c.status.in_(["running", "unknown"]))
                    .limit(1)
                )
                live_process = await connection.scalar(
                    select(processes.c.id)
                    .where(processes.c.status.not_in(["exited", "failed", "cancelled"]))
                    .limit(1)
                )
                if pending is not None or live_process is not None:
                    result.deferred = True
                    return result
                projects = [
                    Path(value)
                    for value in await connection.scalars(select(workspaces.c.canonical_root))
                    if value
                ]
                control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)
                if await owned_thread(partial(self._overlaps_project, projects), control):
                    result.deferred = True
                    return result
                roots = await self.references(connection)
                await connection.rollback()
            # New work may have started during marking. Never wait or trust a stale scan.
            async with self.database.maintenance.try_reclaim() as idle:
                if (
                    not idle
                    or (await connection.exec_driver_sql("PRAGMA data_version")).scalar_one()
                    != version
                ):
                    result.deferred = True
                    return result
                control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)
                result.removed = await owned_thread(lambda: self._sweep(roots, control), control)
                self.next_check = time.monotonic() + self.check_seconds
        return result

    def _overlaps_project(self, projects: list[Path]) -> bool:
        root = self.store.root.resolve()
        return any(
            root.is_relative_to(project.resolve()) or project.resolve().is_relative_to(root)
            for project in projects
        )

    def _sweep(self, roots: set[str], control: CaptureControl) -> list[str]:
        root = self.store.root
        if root.is_symlink() or root.is_junction():
            return []
        removed: list[str] = []
        for path in root.iterdir():
            control.check()
            if len(removed) >= self.batch_size:
                break
            if re.fullmatch(r"[a-f0-9]{64}", path.name) is None:
                continue
            digest = "sha256:" + path.name
            if digest in roots or path.is_symlink() or path.is_junction() or not path.is_file():
                continue
            if time.time() - path.stat().st_mtime < self.idle_seconds:
                continue
            self.store.remove(digest)
            removed.append(digest)
        return removed
