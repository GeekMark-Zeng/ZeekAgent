"""Aggregate deduplicated usage without representing missing data as zero."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts, usage_records
from zeekagent.domain.execution import Invocation
from zeekagent.domain.runs import Run, Usage


def aggregate_usage(items: list[Usage]) -> Usage:
    if not items:
        return Usage()

    def tokens(field: str) -> int | None:
        values = [getattr(item, field) for item in items]
        return sum(values) if all(value is not None for value in values) else None

    currencies = {item.currency for item in items}
    cost_known = (
        all(item.cost_amount is not None for item in items)
        and len(currencies) == 1
        and None not in currencies
    )
    return Usage(
        input_tokens=tokens("input_tokens"),
        output_tokens=tokens("output_tokens"),
        total_tokens=tokens("total_tokens"),
        cache_read_tokens=tokens("cache_read_tokens"),
        cache_creation_tokens=tokens("cache_creation_tokens"),
        reasoning_tokens=tokens("reasoning_tokens"),
        cost_amount=sum(item.cost_amount or 0 for item in items) if cost_known else None,
        currency=next(iter(currencies)) if cost_known else None,
        estimated=any(item.estimated for item in items),
        source="unavailable"
        if any(item.source == "unavailable" for item in items)
        else (
            "local_estimate"
            if any(item.source == "local_estimate" for item in items)
            else "provider"
        ),
    )


async def append_usage(
    connection: AsyncConnection, run: Run, invocation: Invocation, actual: Usage
) -> tuple[Usage, Usage]:
    """Fold one newly sealed attempt into both snapshots before inserting its usage fact."""
    # An empty journal and a provider returning no usage share the same public representation.
    # Only in that case do we need an indexed existence check. Never interpret missing as zero.
    empty = Usage()
    prior_run = prior_invocation = True
    if actual != empty and (run.usage == empty or invocation.usage == empty):
        previous = (
            select(attempts.c.id)
            .join(usage_records, usage_records.c.attempt_id == attempts.c.id)
            .where(attempts.c.run_id == run.id, attempts.c.kind == "model")
        )
        prior_run, prior_invocation = (
            await connection.execute(
                select(
                    previous.exists(),
                    previous.where(attempts.c.invocation_id == invocation.id).exists(),
                )
            )
        ).one()
    return (
        aggregate_usage([run.usage, actual] if prior_run else [actual]),
        aggregate_usage([invocation.usage, actual] if prior_invocation else [actual]),
    )
