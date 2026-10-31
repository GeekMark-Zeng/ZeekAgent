"""Scoped history observations without exposing SQL tables or connections to consumers."""

from collections.abc import Iterable

from sqlalchemy import select

from zeekagent.domain.context_summaries import ContextSummaryRecord
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run
from zeekagent.modules.storage.internal.persistence.context_records import (
    ContextRecord,
    context_records,
    hydrate_records,
)
from zeekagent.modules.storage.internal.persistence.execution_tables import attempts
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.summary_tables import context_summaries
from zeekagent.modules.storage.internal.persistence.task_constraints import read_scope, scope_id
from zeekagent.modules.storage.internal.persistence.transactions import Database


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
    ) -> tuple[dict[str, ContextRecord], dict[str, set[str]]]:
        async with self._database.engine.connect() as connection:
            records = await context_records(connection, session_id, epoch)
            states: dict[str, set[str]] = {}
            for turn, status in await connection.execute(
                select(runs.c.turn_id, runs.c.status).where(
                    runs.c.session_id == session_id, runs.c.turn_id != current_turn_id
                )
            ):
                states.setdefault(turn, set()).add(status)
        return records, states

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

    async def compression_inputs(
        self, run: Run, epoch: int
    ) -> tuple[dict[str, ContextRecord], tuple[int, int] | None]:
        async with self._database.engine.connect() as connection:
            records = await context_records(connection, run.session_id, epoch)
            scope = await read_scope(connection, scope_id(run))
        return records, (scope.sequence, scope.revision) if scope else None
