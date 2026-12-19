"""Verify explicit path kinds without guessing a wider authorization scope."""

import asyncio
from pathlib import Path

from sqlalchemy import select

from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.task_constraints import WriteScope


async def path_problem(
    database: Database, workspace_id: str | None, scope: WriteScope | None
) -> str | None:
    if scope is None or not (scope.allow or scope.deny):
        return None
    async with database.engine.connect() as connection:
        root = await connection.scalar(
            select(workspaces.c.canonical_root).where(workspaces.c.id == workspace_id)
        )
    if root is None:
        return "Open a workspace before choosing file or directory permissions."

    def check() -> str | None:
        try:
            for rule in [*scope.allow, *scope.deny]:
                target = Path(root) / rule.path
                if target.exists() and (
                    rule.kind == "file"
                    and not target.is_file()
                    or rule.kind == "subtree"
                    and not target.is_dir()
                ):
                    return (
                        f"Confirm whether {rule.path[:1024]} means one file or a directory tree. "
                        "Its current filesystem type differs from the proposed scope."
                    )
            for grant in scope.allow:
                if not (Path(root) / grant.path).exists() and "create" not in grant.operations:
                    return (
                        f"The target {grant.path[:1024]} does not exist. Confirm the exact path "
                        "and whether creating it is allowed."
                    )
        except OSError:
            return "The requested file scope could not be inspected safely. Confirm its paths."
        return None

    return await asyncio.to_thread(check)
