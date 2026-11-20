"""Read bounded candidate snapshots from the local directory, without accessing project files."""

import os

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces

MAX_OFFERED = 12


async def candidates(
    connection: AsyncConnection, predicate: ColumnElement[bool]
) -> list[HyperWorkspaceSummary]:
    rows = await connection.execute(
        select(
            workspaces.c.id,
            workspaces.c.version,
            workspaces.c.display_name.label("name"),
            workspaces.c.canonical_root.label("root_path"),
        )
        .where(workspaces.c.archived_at.is_(None), workspaces.c.deleted_at.is_(None), predicate)
        .order_by(workspaces.c.id)
        .limit(MAX_OFFERED + 1)
    )
    return [HyperWorkspaceSummary.model_validate(row) for row in rows.mappings()]


async def lookup(
    connection: AsyncConnection, reference: str, *, search: bool = False
) -> list[HyperWorkspaceSummary]:
    if exact := await candidates(connection, workspaces.c.id == reference):
        return exact
    if os.path.isabs(reference):
        root = workspaces.c.canonical_root
        if os.name == "nt":
            # SQLite NOCASE folds ASCII. Preserve the registered spelling of Unicode components.
            return await candidates(
                connection, root.collate("NOCASE") == reference.replace("/", os.sep)
            )
        return await candidates(connection, root == reference)
    name = workspaces.c.display_name
    found = await candidates(connection, name.collate("NOCASE") == reference)
    if search and not found:
        found = await candidates(
            connection,
            or_(
                name.contains(reference, autoescape=True),
                workspaces.c.canonical_root.contains(reference, autoescape=True),
            ),
        )
    # An ordinal may refer only to a complete, frozen set. Ask for a closer reference if necessary.
    return found if len(found) <= MAX_OFFERED else []
