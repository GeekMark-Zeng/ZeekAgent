"""Serialize input acceptance with short file-effect commits, never model requests."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from pathlib import Path

from zeekagent.adapters.storage.internal.persistence.task_constraints import read_scope, scope_id
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run
from zeekagent.domain.task_constraints import FileEffect, TaskConstraintState, relative_target


class TaskScopeDenied(ServiceError):
    def __init__(
        self, message: str, state: TaskConstraintState, *, path: str = "", effect: str = ""
    ):
        super().__init__(
            ErrorCode.PERMISSION_DENIED,
            message,
            403,
            details={
                "task_constraint": True,
                "scope_id": state.scope_id,
                "revision": state.revision,
                "pending": state.pending,
                "path": path,
                "effect": effect,
            },
        )


def scope_lock(database: Database, identity: str) -> asyncio.Lock:
    return database.task_scope_locks.setdefault(identity, asyncio.Lock())


def check_file(
    state: TaskConstraintState | None,
    root: Path,
    path: str,
    effect: FileEffect,
    *,
    recursive: bool = False,
) -> None:
    if state is None:
        return
    if state.pending:
        raise TaskScopeDenied(
            "New user input must be resolved before changing files.",
            state,
            path=path,
            effect=effect,
        )
    if not state.restrictions:
        return
    try:
        relative_target(path)
        canonical_root = root.resolve(strict=True)
        target = canonical_root / path
        resolved = target.resolve(strict=False)
        canonical = resolved.relative_to(canonical_root).as_posix()
        # Exact user spelling and the resolved target must both be within scope.
        # Case folding may make Windows exclusions stricter, never broaden an allow rule.
        if not state.permits(
            path, effect, recursive=recursive, fold_exclusions=os.name == "nt"
        ) or not state.permits(
            canonical, effect, recursive=recursive, fold_exclusions=os.name == "nt"
        ):
            raise ValueError("The target is outside the current task scope.")
        if target.is_file() and target.stat().st_nlink > 1:
            raise ValueError("A hard-linked file cannot be changed under a partial scope.")
    except (OSError, RuntimeError, ValueError):
        raise TaskScopeDenied(
            "The file operation is outside the current task scope. "
            "Keep completed work and request clarification only if this effect is necessary.",
            state,
            path=path,
            effect=effect,
        ) from None


@asynccontextmanager
async def file_admission(
    database: Database,
    run: Run,
    root: Path,
    effects: Iterable[tuple[str, FileEffect, bool]],
) -> AsyncIterator[None]:
    async with scope_lock(database, scope_id(run)):
        async with database.engine.connect() as connection:
            state = await read_scope(connection, scope_id(run))
            if run.execution_limit and state:
                from zeekagent.adapters.storage.internal.persistence.hyperagent import (
                    input_delivery,
                )

                if await input_delivery.pending_input_scope(connection, run.id):
                    raise TaskScopeDenied(
                        "Resolve the new work-item input before changing files.", state
                    )
        for path, operation, recursive in effects:
            check_file(state, root, path, operation, recursive=recursive)
        yield
