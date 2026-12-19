"""Read source identities without materializing historical message bodies."""

import json
from dataclasses import dataclass

from sqlalchemy import LargeBinary, cast, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.engines.langgraph.ports.api.context_limits import ContextProjectionLimit
from zeekagent.adapters.storage.internal.persistence import conversation_tables as history
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message


@dataclass(frozen=True)
class ContextRecord:
    id: str
    version: int
    content_digest: str
    turn_id: str | None
    artifact_ids: list[str]
    role: str | None = None
    invocation_id: str | None = None


async def context_records(
    connection: AsyncConnection, session_id: str, epoch: int
) -> dict[str, ContextRecord]:
    snapshot = history.message_versions.c.snapshot_json
    blocks = func.json_each(snapshot, "$.content_blocks").table_valued("value")
    artifact = func.json_extract(blocks.c.value, "$.artifact_id")
    references = (
        select(func.json_group_array(artifact))
        .select_from(blocks)
        .where(artifact.is_not(None))
        .correlate(history.message_versions)
        .scalar_subquery()
    )
    query = (
        message_view(session_id)
        .with_only_columns(
            history.messages.c.id,
            history.message_versions.c.version,
            snapshot["content_digest"].as_string(),
            history.messages.c.turn_id,
            references,
            history.messages.c.role,
            history.messages.c.invocation_id,
        )
        .where(
            history.session_messages.c.context_epoch == epoch,
            snapshot["status"].as_string() == "completed",
        )
    )
    rows = await connection.execute(query)
    return {
        identifier: ContextRecord(
            identifier, version, digest, turn, json.loads(artifacts), role, invocation
        )
        for identifier, version, digest, turn, artifacts, role, invocation in rows
    }


async def hydrate_records(
    database: Database, records: list[Message | ContextRecord], max_bytes: int
) -> list[Message]:
    result = []
    remaining = max_bytes
    async with database.engine.connect() as connection:
        await connection.exec_driver_sql("BEGIN")
        for record in records:
            if isinstance(record, Message):
                remaining -= len(record.model_dump_json().encode("utf-8"))
                if remaining < 0:
                    raise ContextProjectionLimit(
                        "Pinned history exceeds its projection limit.", max_bytes
                    )
                result.append(record)
                continue
            snapshot = history.message_versions.c.snapshot_json
            query = select(snapshot).where(
                history.message_versions.c.message_id == record.id,
                history.message_versions.c.version == record.version,
            )
            size = await connection.scalar(
                query.with_only_columns(func.length(cast(snapshot, LargeBinary)))
            )
            if size is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The exact pinned history is unavailable.", 409
                )
            remaining -= size
            if remaining < 0:
                raise ContextProjectionLimit(
                    "Pinned history exceeds its projection limit.", max_bytes
                )
            full = Message.model_validate(await connection.scalar(query))
            if full.content_digest != record.content_digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The pinned source digest changed.", 409
                )
            result.append(full)
    return result
