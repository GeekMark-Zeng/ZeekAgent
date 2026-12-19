"""Read live local counters or aggregate durable model-attempt measurements."""

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.output_measurement import (
    output_measurements,
)
from zeekagent.adapters.storage.api import execution_tables as tables
from zeekagent.adapters.storage.api.execution_repository import get_invocation
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.output_rates import ModelOutputPerformance, OutputRate
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.serialization import utc_now


class OutputRateService:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def get(self, run_id: str, invocation_id: str | None = None) -> OutputRate:
        async with self.database.engine.connect() as connection:
            run = run_record(await run_row(connection, run_id))
            active = run.status not in TERMINAL_STATUSES
            live_activity = run.status == "running"
            if invocation_id:
                owner = await get_invocation(connection, invocation_id)
                if owner.run_id != run_id:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST, "The Agent belongs to another run.", 422
                    )
                identifiers = {invocation_id}
                active = active and owner.status not in TERMINAL_STATUSES
                live_activity = live_activity and owner.status == "running"
            else:
                identifiers = set(
                    await connection.scalars(
                        select(tables.invocations.c.id).where(
                            tables.invocations.c.run_id == run_id,
                            tables.invocations.c.parent_id.is_(None),
                        )
                    )
                )
            if active:
                return OutputRate(
                    run_id=run_id,
                    invocation_id=invocation_id,
                    mode="realtime",
                    tokens_per_second=output_measurements(self.database).rate(identifiers),
                    estimated=True,
                    sampled_at=utc_now(),
                    model_activity=output_measurements(self.database).activity(identifiers)
                    if live_activity
                    else None,
                )
            rows = list(
                await connection.execute(
                    select(
                        tables.attempts.c.id,
                        tables.attempts.c.status,
                        tables.attempts.c.snapshot_json["output_performance"],
                    ).where(
                        tables.attempts.c.run_id == run_id,
                        tables.attempts.c.invocation_id.in_(identifiers),
                        tables.attempts.c.kind == "model",
                    )
                )
            )
        values = [ModelOutputPerformance.model_validate(value) for _, _, value in rows if value]
        incomplete = any(value.output_tokens is None for value in values) or any(
            not value for _, _, value in rows
        )
        duration = sum(value.duration_ms for value in values)
        tokens = sum(value.output_tokens or 0 for value in values)
        rate = tokens * 1000 / duration if values and duration > 0 and not incomplete else None
        return OutputRate(
            run_id=run_id,
            invocation_id=invocation_id,
            mode="average",
            tokens_per_second=rate,
            estimated=any(value.source != "provider" for value in values),
            incomplete=incomplete,
            output_tokens=tokens if values and not incomplete else None,
            model_duration_ms=duration,
            model_calls=len(rows),
            sampled_at=utc_now(),
        )
