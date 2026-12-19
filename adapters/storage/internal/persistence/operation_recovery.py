"""Read unresolved effects and publish human reconciliation in its original Run."""

from typing import Literal

from sqlalchemy import Select, and_, case, func, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.agent_task_lease_tables import (
    agent_task_leases,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import (
    agent_tasks,
    executing_run_id,
)
from zeekagent.adapters.storage.internal.persistence.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import live_process, processes
from zeekagent.adapters.storage.internal.persistence.resource_scope import require_session
from zeekagent.adapters.storage.internal.persistence.run_repository import (
    run_event,
    run_record,
    run_row,
    save_run,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import (
    REVIEWED_OPERATIONS_REASON,
    UNKNOWN_OPERATION_REASON,
    Operation,
    UnknownOperationPage,
    UnknownOperationReference,
)
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json, utc_now


async def operation_row(
    transaction: Transaction, identifier: str, *, owner_state: bool = False
) -> RowMapping:
    query = select(operations).where(operations.c.id == identifier)
    if owner_state:
        query = query.add_columns(
            select(runs.c.status)
            .where(runs.c.id == operations.c.run_id)
            .scalar_subquery()
            .label("run_state")
        )
    row = (await transaction.connection.execute(query)).mappings().one_or_none()
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Operation not found.", 404)
    return row


def _effects(run_id: str, status: Literal["unknown", "running"]) -> Select[tuple[str]]:
    return select(operations.c.id).where(
        operations.c.run_id == run_id, operations.c.status == status
    )


async def unsettled_run_operation(connection: AsyncConnection, run_id: str) -> str | None:
    first = (
        _effects(run_id, "unknown")
        .union_all(_effects(run_id, "running"), _live_processes(run_id))
        .limit(1)
    )
    identifier: str | None = await connection.scalar(first)
    return identifier


async def unowned_run_effect(connection: AsyncConnection, run_id: str) -> str | None:
    """Only a leased child of this run may still be working across a coordinator wakeup."""
    task, lease = agent_tasks.c, agent_task_leases.c
    effect = operations.c.snapshot_json
    invocation = effect["invocation_id"].as_string()
    owner = (
        select(task.id)
        .join(agent_task_leases, lease.task_id == task.id)
        .where(
            executing_run_id == run_id,
            task.snapshot_json["status"].as_string() == "running",
            invocation.is_not(None),
            invocation != "",
            task.snapshot_json["invocation_id"].as_string() == invocation,
            task.snapshot_json["generation"].as_integer() == effect["generation"].as_integer(),
            lease.owner.is_not(None),
            lease.expires_at > utc_now().isoformat(),
        )
        .correlate(operations)
        .exists()
    )
    first = (
        _effects(run_id, "unknown").union_all(_effects(run_id, "running").where(~owner)).limit(1)
    )
    identifier: str | None = await connection.scalar(first)
    return identifier


def _live_processes(run_id: str) -> Select[tuple[str]]:
    return select(processes.c.operation_id).where(processes.c.run_id == run_id, live_process)


async def publish_run_recovery_change(
    tx: Transaction,
    operation: Operation,
    source: Literal["user", "executor"],
    run: Run | None = None,
) -> None:
    if operation.run_id is None:
        return
    run = run or run_record(await run_row(tx.connection, operation.run_id))
    reason = run.reason
    if run.status == "recovery_required":
        if operation.status == "unknown" and reason == REVIEWED_OPERATIONS_REASON:
            reason = UNKNOWN_OPERATION_REASON
        elif operation.status != "unknown" and reason == UNKNOWN_OPERATION_REASON:
            if await tx.connection.scalar(_effects(run.id, "unknown").limit(1)) is None:
                reason = REVIEWED_OPERATIONS_REASON
    if reason != run.reason:
        run = await save_run(tx, run.model_copy(update={"reason": reason}))
        await run_event(
            tx,
            run,
            "run.status",
            {"status": run.status, "version": run.version, "reason": run.reason},
        )
    await run_event(
        tx,
        run,
        "run.recovery.changed",
        {
            "operation_id": operation.id,
            "operation_version": operation.version,
            "operation_generation": operation.generation,
            "status": operation.status,
            "source": source,
        },
        activity_subject=f"{operation.id}:{operation.version}",
    )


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
                has_running_operations=bool(
                    await connection.scalar(
                        _effects(run_id, "running").union_all(_live_processes(run_id)).limit(1)
                    )
                ),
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
