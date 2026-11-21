"""Indexed seek pages over live workspace summaries, without materialized list snapshots."""

from sqlalchemy import func, select

from zeekagent.domain.hyperagent import (
    HyperAgentPage,
    HyperAgentSummary,
    HyperWorkspaceActivityPage,
    HyperWorkspacePage,
    HyperWorkspaceSummary,
)
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    sessions,
    turns,
    workspaces,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor as DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.target_directory import (
    matching_profile,
    workspace_summaries,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.workspace_activity import (
    activity_page,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import Database


class WorkspaceDirectory:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def activity(
        self, workspace_id: str, limit: int, cursor: str | None, task_id: str | None
    ) -> HyperWorkspaceActivityPage:
        async with self._database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await activity_page(conn, workspace_id, limit, cursor, task_id)

    async def workspaces(self, *, query: str, limit: int, cursor: str | None) -> HyperWorkspacePage:
        async with self._database.engine.connect() as connection:
            scope = await DirectoryCursor.for_query(connection, "workspaces", query)
            statement = workspace_summaries().where(workspaces.c.id > scope.after(cursor))
            if query:
                statement = statement.where((workspaces.c.id == query) | matching_profile(query))
            rows = (
                (await connection.execute(statement.order_by(workspaces.c.id).limit(limit + 1)))
                .mappings()
                .all()
            )
        items = [HyperWorkspaceSummary.model_validate(row) for row in rows[:limit]]
        return HyperWorkspacePage(
            items=items, next_cursor=scope.encode(items[-1].id) if len(rows) > limit else None
        )

    async def agents(
        self, *, workspace_id: str | None, limit: int, cursor: str | None
    ) -> HyperAgentPage:
        async with self._database.engine.connect() as connection:
            scope = await DirectoryCursor.for_query(connection, "agents", workspace_id)
            queued = runs.alias("queued")
            next_run = (
                select(queued.c.id)
                .join(turns, turns.c.id == queued.c.turn_id)
                .where(queued.c.session_id == sessions.c.id, queued.c.status == "queued")
                .order_by(turns.c.ordinal, queued.c.created_at, queued.c.id)
                .correlate(sessions)
                .limit(1)
                .scalar_subquery()
            )
            statement = (
                select(
                    sessions.c.id.label("session_id"),
                    sessions.c.workspace_id,
                    workspaces.c.display_name.label("workspace_name"),
                    sessions.c.title.label("session_title"),
                    sessions.c.updated_at,
                    runs.c.id.label("run_id"),
                    runs.c.status.label("run_status"),
                )
                .select_from(
                    sessions.join(workspaces, sessions.c.workspace_id == workspaces.c.id).outerjoin(
                        runs,
                        (runs.c.id == func.coalesce(sessions.c.active_run_id, next_run))
                        & (runs.c.session_id == sessions.c.id),
                    )
                )
                .where(
                    sessions.c.id > scope.after(cursor),
                    sessions.c.archived_at.is_(None),
                    sessions.c.deleted_at.is_(None),
                    workspaces.c.archived_at.is_(None),
                    workspaces.c.deleted_at.is_(None),
                )
            )
            if workspace_id is not None:
                statement = statement.where(sessions.c.workspace_id == workspace_id)
            rows = (
                (await connection.execute(statement.order_by(sessions.c.id).limit(limit + 1)))
                .mappings()
                .all()
            )
        items = [HyperAgentSummary.model_validate(row) for row in rows[:limit]]
        return HyperAgentPage(
            items=items,
            next_cursor=scope.encode(items[-1].session_id) if len(rows) > limit else None,
        )
