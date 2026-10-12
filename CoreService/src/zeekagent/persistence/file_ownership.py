"""Exact file claims and monotonic leases for a complete development task.

Callers serialize claim, lease changes, and filesystem writes with the shared
file-tool lock. Database transactions make multi-file admission all-or-nothing.
Historical ownership is never deleted or transferred to another child task.
"""

import os
import stat
from pathlib import Path
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.persistence.blobs import content_digest
from zeekagent.persistence.development_files import reserve_paths
from zeekagent.persistence.development_tables import development_file_executors
from zeekagent.persistence.file_ownership_tables import file_ownership
from zeekagent.persistence.workspace_git import CaptureControl


def conflict(message: str) -> ServiceError:
    return ServiceError(ErrorCode.PERMISSION_DENIED, message, 403)


def root_key(root: Path) -> str:
    files = ReadOnlyFiles(root)
    return (
        f"{os.path.normcase(str(root.resolve()))}:{files.root_identity[0]}:{files.root_identity[1]}"
    )


def exact_path(root: Path, path: str) -> str:
    """Reject aliases and aggregate write scopes before creating a claim."""
    if path == "." or any(char in path for char in "*?[]"):
        raise conflict("Delegated writes require exact relative file paths.")
    target = ReadOnlyFiles(root).target(path)
    if target.exists():
        state = target.lstat()
        if not stat.S_ISREG(state.st_mode) or state.st_nlink != 1:
            raise conflict("Delegated paths must be regular files without hard-link aliases.")
    else:
        for parent in target.parents:
            if parent == root:
                break
            if parent.exists() and not parent.is_dir():
                raise conflict("A delegated file has a non-directory parent.")
    canonical = target.resolve().relative_to(root.resolve()).as_posix()
    return os.path.normcase(canonical).replace("\\", "/")


async def records(
    connection: AsyncConnection, development_id: str, root: Path
) -> list[dict[str, Any]]:
    current_root = root_key(root)
    values = await connection.execute(
        select(file_ownership).where(
            file_ownership.c.development_id == development_id,
        )
    )
    rows = [dict(row) for row in values.mappings()]
    temporary = set(
        await connection.scalars(
            select(development_file_executors.c.task_id).where(
                development_file_executors.c.development_id == development_id,
                development_file_executors.c.temporary_main == 1,
            )
        )
    )
    for row in rows:
        row["temporary_main"] = row["task_id"] in temporary
    if any(row["root_key"] != current_root for row in rows):
        raise conflict("The development workspace identity changed; reconcile its file ownership.")
    return rows


async def claim_files(
    connection: AsyncConnection,
    development_id: str,
    task_id: str,
    root: Path,
    paths: list[str],
) -> None:
    keys = [(path, exact_path(root, path)) for path in paths]
    if len({key for _, key in keys}) != len(keys):
        raise conflict("A task contains duplicate or aliased file claims.")
    existing = await records(connection, development_id, root)
    combined = {row["path_key"] for row in existing} | {key for _, key in keys}
    for path in combined:
        parts = path.split("/")
        if any("/".join(parts[:index]) in combined for index in range(1, len(parts))):
            raise conflict("File ownership cannot overlap an ancestor or descendant path.")
    indexed = {row["path_key"]: row for row in existing}
    for _, key in keys:
        row = indexed.get(key)
        if row is not None and (row["task_id"] != task_id or row["main_takeover"]):
            raise conflict("This file already belongs to another task or was taken over by main.")
    await reserve_paths(connection, development_id, root, [key for _, key in keys], task_id)
    for path, key in keys:
        if key not in indexed:
            await connection.execute(
                insert(file_ownership).values(
                    development_id=development_id,
                    root_key=root_key(root),
                    path_key=key,
                    path=path,
                    task_id=task_id,
                    epoch=0,
                    active=False,
                    main_takeover=False,
                )
            )


async def activate_files(
    connection: AsyncConnection,
    development_id: str,
    task_id: str,
    root: Path,
    invocation_id: str,
    epoch: int,
) -> None:
    selected = [
        row for row in await records(connection, development_id, root) if row["task_id"] == task_id
    ]
    for row in selected:
        same = row["active"] and row["epoch"] == epoch and row["invocation_id"] == invocation_id
        if (
            row["main_takeover"]
            or row["temporary_main"]
            or (not same and (row["active"] or epoch <= row["epoch"]))
        ):
            raise conflict("The file lease is active, stale, or has been taken over by main.")
        exact_path(root, row["path"])
    await reserve_paths(
        connection, development_id, root, [row["path_key"] for row in selected], task_id
    )
    await connection.execute(
        update(file_ownership)
        .where(
            file_ownership.c.development_id == development_id,
            file_ownership.c.root_key == root_key(root),
            file_ownership.c.task_id == task_id,
        )
        .values(active=True, epoch=epoch, invocation_id=invocation_id)
    )


async def settle_files(
    connection: AsyncConnection,
    development_id: str,
    task_id: str,
    root: Path,
    epoch: int,
    *,
    takeover: bool = False,
) -> None:
    selected = [
        row for row in await records(connection, development_id, root) if row["task_id"] == task_id
    ]
    if any(row["epoch"] != epoch for row in selected):
        raise conflict("An obsolete attempt cannot revoke the current file lease.")
    if takeover and any(row["active"] for row in selected):
        raise conflict("Settle the child and its in-flight tools before main takes ownership.")
    files = ReadOnlyFiles(root)
    for row in selected:
        values: dict[str, Any] = {"active": False, "invocation_id": None}
        if takeover:
            values["main_takeover"] = True
        elif row["active"]:
            path = row["path"]
            exact_path(root, path)
            values["settled_digest"] = (
                content_digest(files.bytes(path, CaptureControl(30)))
                if files.target(path).exists()
                else None
            )
        await connection.execute(
            update(file_ownership)
            .where(
                file_ownership.c.development_id == development_id,
                file_ownership.c.root_key == row["root_key"],
                file_ownership.c.path_key == row["path_key"],
            )
            .values(**values)
        )


async def require_write(
    connection: AsyncConnection,
    development_id: str,
    root: Path,
    path: str,
    *,
    task_id: str | None = None,
    invocation_id: str | None = None,
    epoch: int | None = None,
    recursive: bool = False,
) -> None:
    if recursive:
        if task_id is not None:
            raise conflict("Delegated tasks cannot mutate directories.")
        ReadOnlyFiles(root).target(path)
        key = os.path.normcase(path).replace("\\", "/")
    else:
        key = exact_path(root, path)
    selected = [
        row
        for row in await records(connection, development_id, root)
        if row["path_key"] == key
        or recursive
        and (key == "." or row["path_key"].startswith(key + "/"))
    ]
    if task_id is not None:
        if len(selected) != 1:
            raise conflict("The file has no admitted task ownership.")
        row = selected[0]
        if (
            row["task_id"] != task_id
            or not row["active"]
            or row["main_takeover"]
            or row["temporary_main"]
            or row["invocation_id"] != invocation_id
            or row["epoch"] != epoch
        ):
            raise conflict("The task's file write lease is no longer valid.")
    elif any(
        row["active"] or not (row["main_takeover"] or row["temporary_main"]) for row in selected
    ):
        raise conflict("Resume the original file owner or explicitly take over the settled task.")
    await reserve_paths(connection, development_id, root, [key], task_id or "main")


async def has_active_files(connection: AsyncConnection, development_id: str, root: Path) -> bool:
    return any(row["active"] for row in await records(connection, development_id, root))


async def accept_main_files(
    connection: AsyncConnection, development_id: str, task_id: str, root: Path
) -> None:
    """Pin the primary writer's accepted output without reviving its original child.

    The coordinator holds the shared file lock and performs the task revision
    update in this same transaction. Later edits require explicit acceptance
    again; readers never silently replace an accepted dependency's digest.
    """
    selected = [
        row for row in await records(connection, development_id, root) if row["task_id"] == task_id
    ]
    if any(
        row["active"] or not (row["main_takeover"] or row["temporary_main"]) for row in selected
    ):
        raise conflict("Only settled files taken over by main can publish main acceptance.")
    files = ReadOnlyFiles(root)
    for row in selected:
        path = row["path"]
        exact_path(root, path)
        digest = (
            content_digest(files.bytes(path, CaptureControl(30)))
            if files.target(path).exists()
            else None
        )
        await connection.execute(
            update(file_ownership)
            .where(
                file_ownership.c.development_id == development_id,
                file_ownership.c.root_key == row["root_key"],
                file_ownership.c.path_key == row["path_key"],
            )
            .values(settled_digest=digest)
        )


async def temporary_main_execution(
    connection: AsyncConnection, development_id: str, task_id: str, root: Path, *, enabled: bool
) -> None:
    """Change the executor without changing the original developer's ownership."""
    selected = [
        row for row in await records(connection, development_id, root) if row["task_id"] == task_id
    ]
    if any(row["active"] for row in selected):
        raise conflict("Settle the original developer before transferring temporary execution.")
    if enabled and any(row["main_takeover"] for row in selected):
        return
    await reserve_paths(
        connection,
        development_id,
        root,
        [row["path_key"] for row in selected],
        "main" if enabled else task_id,
    )
    previous = await connection.scalar(
        select(development_file_executors.c.revision).where(
            development_file_executors.c.development_id == development_id,
            development_file_executors.c.task_id == task_id,
        )
    )
    if previous is None:
        await connection.execute(
            insert(development_file_executors).values(
                development_id=development_id,
                task_id=task_id,
                temporary_main=int(enabled),
                revision=1,
            )
        )
    else:
        await connection.execute(
            update(development_file_executors)
            .where(
                development_file_executors.c.development_id == development_id,
                development_file_executors.c.task_id == task_id,
            )
            .values(temporary_main=int(enabled), revision=previous + 1)
        )
