"""Scoped history observations without exposing SQL tables or connections to consumers."""

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.context_records import (
    ContextRecord,
    context_records,
    hydrate_records,
)
from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts, invocations
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.summary_tables import context_summaries
from zeekagent.adapters.storage.internal.persistence.task_constraints import read_scope, scope_id
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.context_summaries import ContextSummaryRecord
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, Usage


@dataclass(frozen=True)
class InputHistory:
    records: dict[str, ContextRecord]
    scope_version: tuple[int, int] | None
    settled_turns: frozenset[str]


async def _settled_turns(
    connection: AsyncConnection, session_id: str, current_turn_id: str
) -> frozenset[str]:
    query = (
        select(runs.c.turn_id)
        .where(runs.c.session_id == session_id, runs.c.turn_id != current_turn_id)
        .group_by(runs.c.turn_id)
        .having(func.min(runs.c.status) == "succeeded", func.max(runs.c.status) == "succeeded")
    )
    return frozenset((await connection.scalars(query)).all())


class ContextHistoryQueries:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def records(self, session_id: str, epoch: int) -> dict[str, ContextRecord]:
        async with self._database.engine.connect() as connection:
            return await context_records(connection, session_id, epoch)

    async def hydrate(
        self, records: list[Message | ContextRecord], max_bytes: int
    ) -> list[Message]:
        return await hydrate_records(self._database, records, max_bytes)

    async def completed_inputs(
        self, session_id: str, epoch: int, current_turn_id: str
    ) -> tuple[dict[str, ContextRecord], frozenset[str]]:
        async with self._database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            records = await context_records(connection, session_id, epoch)
            return records, await _settled_turns(connection, session_id, current_turn_id)

    async def summary_inputs(
        self, artifact_id: str, session_id: str, epoch: int
    ) -> tuple[ContextSummaryRecord | None, dict[str, ContextRecord]]:
        async with self._database.engine.connect() as connection:
            value = await connection.scalar(
                select(context_summaries.c.snapshot_json).where(
                    context_summaries.c.artifact_id == artifact_id,
                    context_summaries.c.session_id == session_id,
                    context_summaries.c.context_epoch == epoch,
                )
            )
            records = await context_records(connection, session_id, epoch)
        return ContextSummaryRecord.model_validate(value) if value is not None else None, records

    async def attempt_models(self, identifiers: Iterable[str]) -> dict[str, str | None]:
        async with self._database.engine.connect() as connection:
            return {
                identifier: model_ref
                for identifier, model_ref in (
                    await connection.execute(
                        select(
                            attempts.c.id, attempts.c.snapshot_json["model_ref"].as_string()
                        ).where(attempts.c.id.in_(identifiers))
                    )
                ).all()
            }

    async def active_manual_summary(
        self, session_id: str, epoch: int
    ) -> ContextSummaryRecord | None:
        async with self._database.engine.connect() as connection:
            raw = await connection.scalar(
                select(context_summaries.c.snapshot_json)
                .where(
                    context_summaries.c.session_id == session_id,
                    context_summaries.c.context_epoch == epoch,
                    context_summaries.c.kind == "manual",
                    context_summaries.c.active.is_(True),
                )
                .order_by(context_summaries.c.created_at.desc())
                .limit(1)
            )
        return ContextSummaryRecord.model_validate(raw) if raw is not None else None

    async def resource_usage(
        self, run: Run, invocation_id: str
    ) -> tuple[Usage, int, int | None] | None:
        """Project aggregate facts only. A child never receives the parent's counters."""
        root = invocations.c.parent_id.is_(None)
        count = (
            select(func.count())
            .select_from(attempts)
            .where(
                attempts.c.run_id == run.id,
                attempts.c.kind == "model",
                attempts.c.status != "running",
                root | (attempts.c.invocation_id == invocation_id),
            )
            .correlate(invocations)
            .scalar_subquery()
        )
        workers = invocations.alias("workers")
        active = (
            select(func.count())
            .select_from(workers)
            .where(
                workers.c.run_id == run.id,
                workers.c.generation == run.generation,
                workers.c.parent_id.is_not(None),
                workers.c.status == "running",
            )
            .scalar_subquery()
        )
        from sqlalchemy import case

        query = (
            select(
                case(
                    (root, runs.c.snapshot_json["usage"]),
                    else_=invocations.c.snapshot_json["usage"],
                ),
                count,
                case((root, active), else_=None),
            )
            .select_from(invocations.join(runs, invocations.c.run_id == runs.c.id))
            .where(
                invocations.c.id == invocation_id,
                invocations.c.generation == run.generation,
                runs.c.id == run.id,
                runs.c.session_id == run.session_id,
                runs.c.generation == run.generation,
            )
        )
        async with self._database.engine.connect() as connection:
            row = (await connection.execute(query)).one_or_none()
        return (Usage.model_validate(row[0] or {}), row[1], row[2]) if row else None

    async def input_history(
        self, run: Run, epoch: int, *, prior_turns: bool = False
    ) -> InputHistory:
        async with self._database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            records = await context_records(connection, run.session_id, epoch)
            scope = await read_scope(connection, scope_id(run))
            settled = (
                await _settled_turns(connection, run.session_id, run.turn_id)
                if prior_turns
                else frozenset()
            )
        return InputHistory(records, (scope.sequence, scope.revision) if scope else None, settled)
