"""Validate reusable summaries against exact message versions, scope, and immutable bytes."""

import json

from langchain_core.messages import HumanMessage, messages_from_dict
from sqlalchemy import literal, select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.context_summaries import ContextSummaryRecord
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.execution_repository import get_invocation
from zeekagent.modules.storage.api.summary_tables import context_summaries
from zeekagent.modules.storage.api.transactions import Database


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


async def load_summary(artifacts: ArtifactService, record: ContextSummaryRecord) -> HumanMessage:
    artifact, data = await artifacts.content(record.artifact_id)
    if (
        artifact.digest != record.artifact_digest
        or artifact.origin.get("kind") != "context"
        or artifact.origin.get("session_id") != record.session_id
        or artifact.origin.get("purpose") != "summary"
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The cached summary artifact changed or has another scope.",
            409,
        )
    payload = json.loads(data)
    if [ContextSource.model_validate(item) for item in payload["sources"]] != record.sources:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The summary index differs from its immutable sources.",
            409,
        )
    native = messages_from_dict([payload["message"]])[0]
    if not isinstance(native, HumanMessage):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The cached summary is not a native summary message.",
            409,
        )
    return native.model_copy(
        update={
            "id": "summary_cache_" + artifact.id,
            "additional_kwargs": {
                **native.additional_kwargs,
                "zeek_summary_artifact": artifact.id,
                "zeek_summary_session": record.session_id,
                "zeek_summary_epoch": record.context_epoch,
                "zeek_summary_sources": [
                    source.model_dump(mode="json") for source in record.sources
                ],
                **(
                    {"zeek_summary_original_tokens": payload["original_input_tokens"]}
                    if type(payload.get("original_input_tokens")) is int
                    and payload["original_input_tokens"] > 0
                    else {}
                ),
            },
        }
    )
