"""Indexed seek pages over live workspace summaries, without materialized list snapshots."""

import base64
import hmac
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyperagent import (
    HyperAgentPage,
    HyperAgentSummary,
    HyperWorkspacePage,
    HyperWorkspaceSummary,
)
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    sessions,
    turns,
    workspaces,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.tables import service_meta
from zeekagent.modules.storage.internal.persistence.transactions import Database


@dataclass(frozen=True, slots=True)
class DirectoryCursor:
    key: bytes
    scope: str

    @classmethod
    async def for_query(
        cls, connection: AsyncConnection, resource: str, query: str | None
    ) -> "DirectoryCursor":
        metadata = dict(
            (
                await connection.execute(
                    select(service_meta.c.key, service_meta.c.value_json).where(
                        service_meta.c.key.in_(("event_epoch", "event_signing_key"))
                    )
                )
            )
            .tuples()
            .all()
        )
        epoch, key = metadata.get("event_epoch"), metadata.get("event_signing_key")
        if not isinstance(key, str) or not isinstance(epoch, str):
            raise RuntimeError("The directory cursor scope is unavailable.")
        return cls(
            key.encode("utf-8"), canonical_json(["hyper-directory/1", epoch, resource, query])
        )

    def encode(self, identifier: str) -> str:
        body = canonical_json([self.scope, identifier]).encode("utf-8")
        signature = hmac.digest(self.key, body, "sha256")
        return identifier + "." + base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")

    def after(self, cursor: str | None) -> str:
        if cursor is None:
            return ""
        identifier = cursor.rpartition(".")[0]
        try:
            if (
                not identifier
                or len(cursor) > 256
                or not hmac.compare_digest(self.encode(identifier), cursor)
            ):
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Invalid cursor for this directory query."
            ) from exc
        return identifier


class WorkspaceDirectory:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def workspaces(self, *, query: str, limit: int, cursor: str | None) -> HyperWorkspacePage:
        async with self._database.engine.connect() as connection:
            scope = await DirectoryCursor.for_query(connection, "workspaces", query)
            statement = select(
                workspaces.c.id,
                workspaces.c.version,
                workspaces.c.display_name.label("name"),
                workspaces.c.canonical_root.label("root_path"),
            ).where(
                workspaces.c.archived_at.is_(None),
                workspaces.c.deleted_at.is_(None),
                workspaces.c.id > scope.after(cursor),
            )
            if query:
                statement = statement.where(
                    or_(
                        workspaces.c.id == query,
                        workspaces.c.display_name.contains(query, autoescape=True),
                        workspaces.c.canonical_root.contains(query, autoescape=True),
                    )
                )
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
