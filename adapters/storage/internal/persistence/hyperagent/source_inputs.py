"""Coordinate input intake and preserve the original user passages and receipts."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    record_optional,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    source_spans,
    transitions,
)
from zeekagent.domain.hyper_objectives import HyperInputReceipt
from zeekagent.domain.hyper_optional import optional_ranges
from zeekagent.domain.hyper_reference_data import outcome_passages
from zeekagent.domain.mutations import MutationResult

ROOT = "/api/v1/hyperagent/objectives"


def receipt(objective_id: str, input_id: str, revision: int, version: int) -> MutationResult:
    value = HyperInputReceipt(
        objective_id=objective_id, input_id=input_id, input_revision=revision, version=version
    )
    return MutationResult(
        status_code=202,
        body=value.model_dump(mode="json"),
        headers={"Location": f"{ROOT}/{objective_id}", "ETag": f'"{version}"'},
    )


class InputPreparation:
    """Wait for the first commit per request, then allow independent database replay checks."""

    def __init__(self) -> None:
        self._pending: dict[tuple[str, str, str], asyncio.Future[bool]] = {}

    @asynccontextmanager
    async def for_request(self, path: str, epoch: str, key: str) -> AsyncIterator[None]:
        scope = (path, epoch, key)
        while (pending := self._pending.get(scope)) is not None:
            if await asyncio.shield(pending):
                yield
                return
        outcome: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[scope] = outcome
        committed = False
        try:
            yield
            committed = True
        finally:
            del self._pending[scope]
            outcome.set_result(committed)


async def previous_submission(
    connection: AsyncConnection,
    identity: str | None,
    key: str,
    route_marker: str,
) -> tuple[RowMapping | None, str | None]:
    previous = select(
        inputs.c.objective_id,
        inputs.c.id,
        inputs.c.input_revision,
        inputs.c.accepted_version,
        inputs.c.request_epoch,
        inputs.c.content_digest,
        inputs.c.execution_settings,
        inputs.c.delivery_state,
    ).where(
        inputs.c.client_request_id == key,
        inputs.c.issuer_kind == "user",
    )
    prior_route = None
    if identity is None:
        prior_route = await connection.scalar(
            select(transitions.c.cause_ref).where(transitions.c.id == route_marker)
        )
    if prior_route:
        previous = previous.where(inputs.c.id == prior_route)
    elif identity is None:
        previous = previous.join(objectives, objectives.c.id == inputs.c.objective_id).where(
            objectives.c.client_request_id == key,
            inputs.c.input_revision == 1,
        )
    else:
        previous = previous.where(inputs.c.objective_id == identity)
    return (await connection.execute(previous)).mappings().one_or_none(), prior_route


async def record_source(
    connection: AsyncConnection,
    objective: str,
    source: str,
    revision: int,
    original: str,
    *,
    owner_index: int | None = None,
    reporting: list[tuple[int, int]] | None = None,
    optional: list[tuple[int, int]] | None = None,
    extra_boundaries: Sequence[int] = (),
) -> None:
    if optional is None:
        optional = optional_ranges(original)
    await record_optional(connection, source, optional)
    boundaries = [point for extent in [*(reporting or []), *optional] for point in extent]
    boundaries.extend(extra_boundaries)
    passages = outcome_passages(
        original,
        prior_boundaries=boundaries,
        protected=[(0, len(original))] if owner_index is not None else (),
    )
    if not passages:
        return
    await connection.execute(
        insert(source_spans),
        [
            dict(
                objective_id=objective,
                source_input_id=source,
                source_revision=revision,
                start_offset=start,
                end_offset=end,
                plan_revision=revision if owner_index is not None else None,
                owner_index=owner_index,
                participant_indices=[owner_index] if owner_index is not None else [],
                joint_required=False,
            )
            for start, end, _ in passages
        ],
    )


async def original_texts(
    connection: AsyncConnection, objective: str, source_ids: set[str]
) -> dict[str, str]:
    result = await connection.execute(
        select(inputs.c.id, inputs.c.text).where(
            inputs.c.objective_id == objective, inputs.c.id.in_(source_ids)
        )
    )
    return dict(result.tuples().all())
