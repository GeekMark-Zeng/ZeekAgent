"""Authorize immutable artifact sharing through admitted contracts and durable provenance."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution_repository import get_invocation
from zeekagent.adapters.storage.api.operation_tables import operations, retention_pins
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.task_execution import TaskExecutionBinding


async def artifact_owner(connection: AsyncConnection, artifact: Artifact) -> Invocation | None:
    origin = artifact.origin
    owner_id = None
    if origin.get("kind") == "process":
        stream = origin.get("stream")
        if stream in {"stdout", "stderr"}:
            owner_id = await connection.scalar(
                select(processes.c.snapshot_json["invocation_id"].as_string()).where(
                    processes.c.id == origin.get("process_id"),
                    processes.c.snapshot_json[str(stream) + "_artifact_id"].as_string()
                    == artifact.id,
                )
            )
    elif origin.get("kind") == "context":
        pin = await connection.scalar(
            select(retention_pins.c.owner_id).where(
                retention_pins.c.target_kind == "artifact",
                retention_pins.c.target_id == artifact.id,
                retention_pins.c.owner_kind == "run",
                retention_pins.c.owner_id == origin.get("run_id"),
            )
        )
        context_owner = origin.get("invocation_id")
        if pin is not None and isinstance(context_owner, str):
            owner = await get_invocation(connection, context_owner)
            return owner if owner.run_id == pin else None
    elif origin.get("kind") == "tool" or (
        origin.get("kind") == "upload" and origin.get("purpose") == "evidence"
    ):
        # Pins are created by the service with the artifact, never by a worker's report.
        pin = await connection.scalar(
            select(retention_pins.c.owner_id).where(
                retention_pins.c.target_kind == "artifact",
                retention_pins.c.target_id == artifact.id,
                retention_pins.c.owner_kind == "operation",
                *(
                    [retention_pins.c.owner_id == origin.get("operation_id")]
                    if origin.get("kind") == "tool"
                    else []
                ),
            )
        )
        if pin is not None:
            owner_id = await connection.scalar(
                select(operations.c.snapshot_json["invocation_id"].as_string()).where(
                    operations.c.id == pin
                )
            )
    return await get_invocation(connection, owner_id) if owner_id else None


async def receipt_artifact_inputs(database: Database, process_ids: list[str]) -> set[str]:
    """Expand service-validated receipts through registered outputs, never IDs in report prose."""
    if not process_ids:
        return set()
    async with database.engine.connect() as connection:
        outputs = list(
            await connection.scalars(
                select(processes.c.snapshot_json)
                .join(operations, operations.c.id == processes.c.operation_id)
                .where(processes.c.id.in_(process_ids), operations.c.status == "succeeded")
            )
        )
        pinned = await connection.scalars(
            select(retention_pins.c.target_id)
            .join(processes, processes.c.operation_id == retention_pins.c.owner_id)
            .join(operations, operations.c.id == processes.c.operation_id)
            .where(
                processes.c.id.in_(process_ids),
                operations.c.status == "succeeded",
                retention_pins.c.owner_kind == "operation",
                retention_pins.c.target_kind == "artifact",
            )
        )
        return set(pinned) | {
            value[key]
            for value in outputs
            for key in ("stdout_artifact_id", "stderr_artifact_id")
            if isinstance(value.get(key), str)
        }


async def require_task_artifact(
    service: ArtifactService, artifact: Artifact, invocation_id: str | None
) -> None:
    if invocation_id is None:
        return
    async with service.database.engine.connect() as connection:
        caller = await get_invocation(connection, invocation_id)
        if caller.task_id is None:
            if caller.kind == "subagent":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The child has no admitted task identity.", 403
                )
            return
        raw = await connection.scalar(
            select(agent_tasks.c.snapshot_json).where(agent_tasks.c.id == caller.task_id)
        )
        task = AgentTask.model_validate(raw) if raw is not None else None
        if task is None or task.execution_binding is None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The artifact caller has no admitted task.", 403
            )
        binding = TaskExecutionBinding.model_validate(task.execution_binding)
        if (
            task.invocation_id != caller.id
            or task.run_id != caller.run_id
            or binding.contract_digest != content_digest(task.contract.model_dump(mode="json"))
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The artifact caller's assignment changed.", 403
            )
        if artifact.id in task.contract.input_artifact_ids:
            return
        owner = await artifact_owner(connection, artifact)
        if owner is not None and owner.task_id == task.id:
            return
        if owner is not None and owner.task_id in task.contract.depends_on:
            dependency = await connection.scalar(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.id == owner.task_id,
                    agent_tasks.c.development_id == task.development_id,
                )
            )
            if (
                dependency is not None
                and dependency["status"] == "accepted"
                and artifact.id in dependency["result"].get("artifact_ids", [])
            ):
                return
    raise ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "This artifact is outside the assignment. Use your own outputs, accepted declared "
        "dependency outputs, or ask the coordinator to admit this ID in input_artifact_ids. "
        "A sibling ID in prose does not grant access; retained work is unchanged.",
        403,
        details={
            "reason": "task_artifact_scope",
            "artifact_id": artifact.id,
            "task_id": caller.task_id,
        },
    )
