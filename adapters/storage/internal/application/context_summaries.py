"""Register and select source-bound summaries using the original transaction boundaries."""

from sqlalchemy import literal, select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.internal.persistence.execution_repository import get_invocation
from zeekagent.adapters.storage.internal.persistence.summary_tables import context_summaries
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.context_summaries import ContextSummaryRecord
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run, RunConfiguration


async def register_summary(
    database: Database,
    artifact: Artifact,
    run: Run,
    invocation_id: str,
    epoch: int,
    sources: list[ContextSource],
) -> None:
    async with database.transaction() as transaction:
        owner = await get_invocation(transaction.connection, invocation_id)
        if owner.is_nested:
            return
        if owner.run_id != run.id:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The summary belongs to another execution.", 409
            )
        record = ContextSummaryRecord(
            artifact_id=artifact.id,
            artifact_digest=artifact.digest,
            session_id=run.session_id,
            context_epoch=epoch,
            kind="automatic",
            sources=sources,
        )
        await transaction.connection.execute(
            insert(context_summaries)
            .values(
                artifact_id=artifact.id,
                session_id=run.session_id,
                context_epoch=epoch,
                kind="automatic",
                active=False,
                created_at=artifact.created_at.isoformat(),
                snapshot_json=record.model_dump(mode="json"),
            )
            .on_conflict_do_nothing()
        )


async def summary_candidates(
    database: Database, run: Run, configuration: RunConfiguration
) -> list[ContextSummaryRecord]:
    from zeekagent.domain.context_compression import read_context_settings

    if configuration.replay_preview_id is not None:
        return []
    automatic = read_context_settings(configuration.context).automatic_compression
    async with database.engine.connect() as connection:
        query = select(context_summaries.c.snapshot_json).where(
            context_summaries.c.session_id == run.session_id,
            context_summaries.c.context_epoch == configuration.context_epoch,
        )
        manual_rows = await connection.scalars(
            query.where(context_summaries.c.artifact_id.in_(configuration.manual_summary_ids))
        )
        records = [ContextSummaryRecord.model_validate(value) for value in manual_rows]
        rows = await connection.scalars(
            query.where(context_summaries.c.kind == "automatic", literal(automatic)).order_by(
                context_summaries.c.created_at.desc(), context_summaries.c.artifact_id
            )
        )
        records.extend(ContextSummaryRecord.model_validate(value) for value in rows)
    return sorted(
        records, key=lambda item: (item.kind == "manual", len(item.sources)), reverse=True
    )
