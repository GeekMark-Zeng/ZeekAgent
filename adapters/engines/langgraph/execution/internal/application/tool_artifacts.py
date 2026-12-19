"""Publish stable immutable output owned by one managed tool operation."""

import asyncio
from typing import Literal

from sqlalchemy import insert, select

from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.operations import Operation
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import sha256_hex, utc_now


async def publish_tool_artifact(
    service: ArtifactService,
    operation: Operation,
    run: Run,
    data: bytes,
    media_type: str,
    filename: str,
    *,
    role: Literal["output", "before", "after"] = "output",
) -> Artifact:
    identifier = "artifact_" + sha256_hex({"operation": operation.id, "role": role})
    digest = await asyncio.to_thread(service.blobs.put, data)
    async with service.database.transaction() as transaction:
        existing = await transaction.connection.scalar(
            select(artifacts.c.snapshot_json).where(artifacts.c.id == identifier)
        )
        if existing is not None:
            resource = Artifact.model_validate(existing)
            if resource.digest != digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The saved tool output changed.", 409
                )
            return resource
        now = utc_now()
        resource = Artifact(
            id=identifier,
            created_at=now,
            updated_at=now,
            digest=digest,
            byte_length=len(data),
            media_type=media_type,
            filename=filename,
            status="ready",
            content_url=f"/api/v1/artifacts/{identifier}/content",
            origin={
                "kind": "tool",
                "operation_id": operation.id,
                "run_id": run.id,
                "session_id": run.session_id,
                **({"file_stage": role} if role != "output" else {}),
            },
        )
        await transaction.connection.execute(
            insert(artifacts).values(id=identifier, snapshot_json=resource.model_dump(mode="json"))
        )
        await transaction.connection.execute(
            insert(retention_pins).values(
                target_kind="artifact",
                target_id=identifier,
                owner_kind="operation",
                owner_id=operation.id,
                reason="Immutable tool output",
            )
        )
        await transaction.append_event(
            EventDraft(
                type="artifact.created",
                run_id=run.id,
                session_id=run.session_id,
                turn_id=run.turn_id,
                generation=operation.generation,
                invocation_id=operation.invocation_id,
                payload={
                    "artifact_id": identifier,
                    "digest": digest,
                    "byte_length": len(data),
                    "media_type": media_type,
                },
            )
        )
        return resource
