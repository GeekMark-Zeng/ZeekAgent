"""Capture public history and immutable artifact references in one transaction."""

from typing import Any

from pydantic import JsonValue
from sqlalchemy import LargeBinary, Select, cast, func, select

from zeekagent.adapters.storage.api.resource_records import session_record
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, turns
from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts, invocations
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Attempt, Invocation
from zeekagent.domain.exports import ExportDocument, ExportOptions
from zeekagent.domain.operations import Operation
from zeekagent.domain.resources import Message
from zeekagent.domain.serialization import utc_now


class BoundedReader:
    def __init__(self, transaction: Transaction, max_bytes: int) -> None:
        self.transaction = transaction
        self.remaining = max_bytes

    async def rows(self, query: Select[Any]) -> list[Any]:
        source = query.subquery()
        size = int(
            await self.transaction.connection.scalar(
                select(
                    func.coalesce(func.sum(func.length(cast(list(source.c)[0], LargeBinary))), 0)
                )
            )
            or 0
        )
        self.remaining -= size
        if self.remaining < 0:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE,
                "The export source exceeds the configured size limit.",
                413,
            )
        return list((await self.transaction.connection.execute(query)).scalars())


async def capture_export(
    transaction: Transaction, session_id: str, options: ExportOptions, max_bytes: int
) -> tuple[ExportDocument, list[Artifact], list[str]]:
    row = (
        (await transaction.connection.execute(select(sessions).where(sessions.c.id == session_id)))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
    reader = BoundedReader(transaction, max_bytes)
    messages = [
        Message.model_validate(value) for value in await reader.rows(message_view(session_id))
    ]
    turn_ids = {message.turn_id for message in messages if message.turn_id is not None}
    run_ids = select(runs.c.id).where(runs.c.turn_id.in_(turn_ids))
    calls = [
        Invocation.model_validate(value)
        for value in await reader.rows(
            select(invocations.c.snapshot_json)
            .where(invocations.c.run_id.in_(run_ids))
            .order_by(invocations.c.created_at, invocations.c.ordinal)
        )
    ]
    document = ExportDocument(
        captured_at=utc_now(), session=session_record(row), messages=messages, invocations=calls
    )
    if options.include_subagent_details:
        document.attempts = [
            Attempt.model_validate(value)
            for value in await reader.rows(
                select(attempts.c.snapshot_json)
                .where(attempts.c.run_id.in_(run_ids))
                .order_by(attempts.c.created_at, attempts.c.ordinal)
            )
        ]
        document.operations = [
            Operation.model_validate(value)
            for value in await reader.rows(
                select(operations.c.snapshot_json)
                .where(operations.c.run_id.in_(run_ids))
                .order_by(operations.c.id)
            )
        ]
    references = {
        block.artifact_id
        for message in messages
        for block in message.content_blocks
        if block.artifact_id
    }
    references.update(identifier for call in calls for identifier in call.artifact_ids)
    inputs = await reader.rows(select(turns.c.input_json).where(turns.c.id.in_(turn_ids)))
    for value in inputs:
        references.update(value.get("attachments", []))
    values = await reader.rows(
        select(artifacts.c.snapshot_json)
        .where(
            artifacts.c.id.in_(references)
            | (
                (artifacts.c.snapshot_json["origin"]["kind"].as_string() == "process")
                & artifacts.c.snapshot_json["origin"]["run_id"].as_string().in_(run_ids)
                & artifacts.c.snapshot_json["origin"]["complete"].as_boolean()
            )
        )
        .order_by(artifacts.c.id)
    )
    references.update(value["id"] for value in values)
    resolved = {value["id"]: Artifact.model_validate(value) for value in values}
    if references - resolved.keys() and (options.include_artifacts or options.include_images):
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "A referenced export artifact is missing.", 503
        )
    selected = []
    excluded = []
    for identifier in sorted(references):
        artifact = resolved.get(identifier)
        wanted = artifact is not None and (
            options.include_images
            if artifact.media_type.startswith("image/")
            else options.include_artifacts
        )
        if artifact is not None and wanted:
            if artifact.status != "ready":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "A selected artifact is not ready.", 503
                )
            selected.append(artifact)
        else:
            excluded.append(identifier)
    return document, selected, excluded


def export_payload(
    document: ExportDocument, options: ExportOptions, selected: list[Artifact], excluded: list[str]
) -> dict[str, JsonValue]:
    return {
        "document": document.model_dump(mode="json"),
        "options": options.model_dump(mode="json"),
        "artifacts": [artifact.model_dump(mode="json") for artifact in selected],
        "excluded_artifact_ids": [identifier for identifier in excluded],
    }
