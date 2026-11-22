"""Record and retrieve original user passages without duplicating their containing messages."""

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.hyper_source_text import source_passages
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import inputs, source_spans


async def record_source(
    connection: AsyncConnection,
    objective: str,
    source: str,
    revision: int,
    original: str,
    *,
    owner_index: int | None = None,
) -> None:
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
            for start, end, _ in source_passages(original)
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
