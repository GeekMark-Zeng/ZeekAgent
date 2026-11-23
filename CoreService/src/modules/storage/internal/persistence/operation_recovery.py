"""Read the unresolved effects of one visible session and run from a single database snapshot."""

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation, UnknownOperationPage, UnknownOperationReference
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.operation_tables import operations
from zeekagent.modules.storage.internal.persistence.resource_scope import require_session
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import Database


async def _scope(connection: AsyncConnection, session_id: str, run_id: str) -> DirectoryCursor:
    await require_session(connection, session_id)
    owned = await connection.scalar(
        select(runs.c.id).where(runs.c.id == run_id, runs.c.session_id == session_id)
    )
    if not owned:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Run not found in this session.", 404)
    return await DirectoryCursor.for_query(
        connection, "unknown-operations", canonical_json([session_id, run_id])
    )


class OperationRecoverySources:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def list(
        self, session_id: str, run_id: str, limit: int, cursor: str | None
    ) -> UnknownOperationPage:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            scope = await _scope(connection, session_id, run_id)
            snapshot = operations.c.snapshot_json
            action = snapshot["normalized_action"]
            tool = action["tool"].as_string()
            browser = and_(
                tool == "run_validation",
                action["validation_backend"].as_string() == "playwright_sdk",
                action["execution_scope"].as_string() == "readonly_snapshot",
                action["browser_engine"].as_string().in_(("chromium", "webkit")),
            )
            rows = (
                (
                    await connection.execute(
                        select(
                            operations.c.id,
                            operations.c.version,
                            snapshot["created_at"].as_string().label("created_at"),
                            snapshot["generation"].as_integer().label("generation"),
                            snapshot["action_digest"].as_string().label("action_digest"),
                            case((browser, "run_browser"), else_=func.substr(tool, 1, 120)).label(
                                "tool"
                            ),
                        )
                        .where(
                            operations.c.run_id == run_id,
                            operations.c.status == "unknown",
                            operations.c.id > scope.after(cursor),
                        )
                        .order_by(operations.c.id)
                        .limit(limit + 1)
                    )
                )
                .mappings()
                .all()
            )
            return UnknownOperationPage(
                database_epoch=scope.database_epoch,
                items=[UnknownOperationReference.model_validate(row) for row in rows[:limit]],
                next_cursor=scope.encode(rows[limit - 1]["id"]) if len(rows) > limit else None,
            )

    async def get(
        self,
        session_id: str,
        run_id: str,
        identifier: str,
        *,
        generation: int,
        version: int,
        action_digest: str,
        database_epoch: str,
    ) -> Operation:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            scope = await _scope(connection, session_id, run_id)
            if scope.database_epoch != database_epoch:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The database changed. Reopen the operation.",
                    409,
                )
            snapshot = operations.c.snapshot_json
            row = await connection.scalar(
                select(snapshot).where(
                    operations.c.id == identifier,
                    operations.c.run_id == run_id,
                    operations.c.status == "unknown",
                    operations.c.version == version,
                    snapshot["generation"].as_integer() == generation,
                    snapshot["action_digest"].as_string() == action_digest,
                )
            )
            if row is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This operation is no longer pending at this version.",
                    409,
                )
            return Operation.model_validate(row)
