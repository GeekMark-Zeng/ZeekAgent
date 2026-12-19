"""Publish immutable context-derived artifacts owned by a real execution."""

import asyncio
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution_repository import get_invocation
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import sha256_hex, utc_now


async def publish_context_artifact(
    service: ArtifactService,
    run: Run,
    invocation_id: str,
    key: str,
    data: bytes,
    purpose: Literal[
        "tool_output", "tool_input", "tool_result", "summary", "instructions", "task_history"
    ],
) -> Artifact:
    identifier = "artifact_" + sha256_hex({"run": run.id, "key": key, "purpose": purpose})
    digest = await asyncio.to_thread(service.blobs.put, data)
    async with service.database.transaction() as transaction:
        owner = await get_invocation(transaction.connection, invocation_id)
        if owner.run_id != run.id or owner.generation != run.generation:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The artifact invocation has another execution scope.",
                409,
            )
        existing = await transaction.connection.scalar(
            select(artifacts.c.snapshot_json).where(artifacts.c.id == identifier)
        )
        if existing is not None:
            artifact = Artifact.model_validate(existing)
            if artifact.digest != digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The context artifact identity was reused for different content.",
                    409,
                )
            return artifact
        now = utc_now()
        artifact = Artifact(
            id=identifier,
            created_at=now,
            updated_at=now,
            digest=digest,
            byte_length=len(data),
            media_type="application/json"
            if purpose in {"summary", "tool_input", "tool_result"}
            else "text/plain",
            filename="context-summary.json"
            if purpose == "summary"
            else "tool-input.json"
            if purpose == "tool_input"
            else "tool-result.json"
            if purpose == "tool_result"
            else "AGENTS.md"
            if purpose == "instructions"
            else "task-history.txt"
            if purpose == "task_history"
            else "tool-output.txt",
            status="ready",
            content_url=f"/api/v1/artifacts/{identifier}/content",
            origin={
                "kind": "context",
                "purpose": purpose,
                "run_id": run.id,
                "session_id": run.session_id,
                "invocation_id": invocation_id,
            },
        )
        await transaction.connection.execute(
            insert(artifacts).values(id=identifier, snapshot_json=artifact.model_dump(mode="json"))
        )
        await transaction.connection.execute(
            insert(retention_pins).values(
                target_kind="artifact",
                target_id=identifier,
                owner_kind="run",
                owner_id=run.id,
                reason="Observed context source",
            )
        )
        await transaction.append_event(
            EventDraft(
                type="artifact.created",
                run_id=run.id,
                session_id=run.session_id,
                turn_id=run.turn_id,
                generation=run.generation,
                invocation_id=invocation_id,
                payload={
                    "artifact_id": identifier,
                    "digest": digest,
                    "byte_length": len(data),
                    "media_type": artifact.media_type,
                },
            )
        )
        return artifact
