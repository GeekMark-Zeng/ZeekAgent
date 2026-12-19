"""Publish immutable process output and status in the same view as their events."""

import asyncio
from typing import Any

from sqlalchemy import insert, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.operation_tables import (
    operations,
    retention_pins,
)
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.adapters.storage.internal.persistence.validation_boundaries import (
    source_writer_process_ids,
)
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.processes import Process, validation_launch_ref
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import new_id, utc_now


async def require_idle_processes(connection: AsyncConnection, copy_id: str) -> None:
    writers = await source_writer_process_ids(connection, copy_id)
    if writers:
        uncertain = await connection.scalar(
            select(processes.c.id)
            .join(operations, operations.c.id == processes.c.operation_id)
            .where(
                processes.c.id.in_(writers),
                or_(
                    processes.c.status == "recovery_required",
                    operations.c.status == "unknown",
                ),
            )
            .limit(1)
        )
        if uncertain is not None:
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the copy's unsettled process before another write.",
                409,
                details={"recovery_required": True},
            )
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Wait for the copy's active process before another write.",
            409,
        )


async def get_process(transaction: Transaction, identifier: str) -> Process:
    value = await transaction.connection.scalar(
        select(processes.c.snapshot_json).where(processes.c.id == identifier)
    )
    if value is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Process not found.", 404)
    return Process.model_validate(value)


async def save_process(transaction: Transaction, current: Process, **values: Any) -> Process:
    updated = current.model_copy(
        update={
            **values,
            "version": current.version + 1,
            "updated_at": utc_now(),
        }
    )
    await transaction.update_versioned(
        processes,
        current.id,
        current.version,
        {
            "status": updated.status,
            "snapshot_json": updated.model_dump(mode="json"),
        },
    )
    return updated


async def process_event(
    transaction: Transaction,
    process: Process,
    run: Run,
    attempt_id: str | None,
    *,
    output: dict[str, Any] | None = None,
) -> None:
    stored = await transaction.append_event(
        EventDraft(
            type="process.output" if output is not None else "process.status",
            run_id=run.id,
            session_id=run.session_id,
            turn_id=run.turn_id,
            generation=process.generation,
            invocation_id=process.invocation_id,
            attempt_id=attempt_id,
            payload=output
            if output is not None
            else {
                "process_id": process.id,
                "status": process.status,
                "version": process.version,
                "exit_code": process.exit_code,
                "termination_reason": process.termination_reason,
            },
        )
    )
    if (
        output is None
        and process.status == "exited"
        and process.joint_browser is not None
        and process.joint_browser.checks
        and run.execution_limit is not None
    ):
        from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_events import (
            report_event,
        )

        await report_event(
            transaction,
            stored,
            work_item_id=run.execution_limit.work_item_id,
            limit_id=run.execution_limit.id,
            status=run.status,
            version=process.version,
            subject="joint_verification",
            source_id=process.id,
        )


async def output_artifact(
    service: ArtifactService,
    data: bytes,
    process: Process,
    stream: str,
    transaction: Transaction,
    *,
    complete: bool = False,
    launches: tuple[tuple[str, str, int], ...] = (),
) -> str:
    digest = await asyncio.to_thread(service.blobs.put, data)
    now = utc_now()
    identifier = new_id("artifact")
    resource = Artifact(
        id=identifier,
        created_at=now,
        updated_at=now,
        digest=digest,
        byte_length=len(data),
        filename=f"{process.id}-{stream}.log",
        media_type="application/octet-stream",
        status="ready",
        content_url=f"/api/v1/artifacts/{identifier}/content",
        origin={
            "kind": "process",
            "process_id": process.id,
            "stream": stream,
            "run_id": process.run_id,
            "complete": complete,
            **(
                {
                    "unittest_launch_refs": [
                        validation_launch_ref(process, digest, name, path, count)
                        for name, path, count in launches
                    ]
                }
                if complete and stream == "stderr" and launches
                else {}
            ),
        },
    )
    await transaction.connection.execute(
        insert(artifacts).values(
            id=identifier,
            snapshot_json=resource.model_dump(mode="json"),
        )
    )
    await transaction.connection.execute(
        insert(retention_pins).values(
            target_kind="artifact",
            target_id=identifier,
            owner_kind="process",
            owner_id=process.id,
            reason="Managed process output",
        )
    )
    return identifier


async def publish_reconciled_output(
    transaction: Transaction, process: Process, stream: str, source: Artifact
) -> Artifact:
    identifier, now = new_id("artifact"), utc_now()
    artifact = source.model_copy(
        update={
            "id": identifier,
            "version": 1,
            "created_at": now,
            "updated_at": now,
            "filename": f"{process.id}-{stream}.log",
            "content_url": f"/api/v1/artifacts/{identifier}/content",
            "origin": {
                "kind": "process",
                "process_id": process.id,
                "stream": stream,
                "run_id": process.run_id,
                "complete": True,
                "reconciled_from": source.id,
            },
        }
    )
    await transaction.connection.execute(
        insert(artifacts).values(id=artifact.id, snapshot_json=artifact.model_dump(mode="json"))
    )
    return artifact
