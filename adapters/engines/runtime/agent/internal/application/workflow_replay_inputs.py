"""Freeze workflow replay guidance without requiring an unrelated chat model."""

from datetime import datetime
from typing import Any

from sqlalchemy import select

from zeekagent.adapters.storage.api.conversation_tables import message_versions, messages, turns
from zeekagent.adapters.storage.api.replay_tables import replay_previews
from zeekagent.adapters.storage.api.run_tables import run_inputs
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message, UserInput
from zeekagent.domain.runs import Run, RunConfiguration, RunInput
from zeekagent.domain.serialization import canonical_json


async def freeze_workflow_input(
    database: Database, run: Run, configuration: RunConfiguration, saved: Any, max_bytes: int
) -> dict[str, Any]:
    boundary = datetime.fromisoformat(saved.checkpoint["ts"])
    async with database.transaction() as transaction:
        connection = transaction.connection
        original = UserInput.model_validate(
            await connection.scalar(select(turns.c.input_json).where(turns.c.id == run.turn_id))
        )
        inputs = {
            applied.id
            for value in await connection.scalars(
                select(run_inputs.c.snapshot_json).where(run_inputs.c.run_id == run.id)
            )
            if (applied := RunInput.model_validate(value)).kind == "steer"
            and applied.status == "applied"
        }
        records: list[Message] = []
        seen = set()
        total = 0
        if configuration.replay_preview_id is not None:
            prior = await connection.scalar(
                select(replay_previews.c.payload_json).where(
                    replay_previews.c.id == configuration.replay_preview_id
                )
            )
            if prior is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The source replay context is unavailable.", 409
                )
            for raw in prior.get("workflow_guidance", []):
                historical = Message.model_validate(raw)
                if historical.id not in seen and historical.updated_at <= boundary:
                    records.append(historical)
                    seen.add(historical.id)
                    total += len(canonical_json(raw).encode("utf-8"))
            if total > max_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "Workflow replay guidance exceeds its byte limit.",
                    413,
                )
        values = await connection.stream_scalars(
            select(message_versions.c.snapshot_json)
            .join(messages, messages.c.id == message_versions.c.message_id)
            .where(messages.c.turn_id == run.turn_id, messages.c.role == "user")
            .order_by(message_versions.c.message_id, message_versions.c.version.desc())
        )
        async for value in values:
            item = Message.model_validate(value)
            if (
                item.id in seen
                or item.updated_at > boundary
                or not inputs.intersection(item.source_ids)
            ):
                continue
            seen.add(item.id)
            total += len(canonical_json(value).encode("utf-8"))
            if total > max_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "Workflow replay guidance exceeds its byte limit.",
                    413,
                )
            records.append(item)
    records.sort(key=lambda item: (item.created_at, item.id))
    artifact_ids = set(original.attachments)
    artifact_ids.update(
        block.artifact_id for block in original.content_blocks if block.type == "image"
    )
    artifact_ids.update(
        block.artifact_id
        for item in records
        for block in item.content_blocks
        if block.artifact_id is not None
    )
    return {
        "messages": [],
        "message_sources": [],
        "source_aliases": {},
        "input": original.model_dump(mode="json"),
        "required_delegations": [],
        "diagnostics": [],
        "workflow_guidance": [item.model_dump(mode="json") for item in records],
        "workflow_inherited_records": sorted(
            saved.checkpoint["channel_values"].get("workflow_records", {})
        ),
        "artifact_ids": sorted(artifact_ids),
    }
