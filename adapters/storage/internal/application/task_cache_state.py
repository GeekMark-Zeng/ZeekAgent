"""Prove that a retired candidate has no active effects and can be reconstructed."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.agent_task_lease_tables import (
    agent_task_leases,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.file_ownership_tables import file_ownership
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.operations import Operation
from zeekagent.domain.publication_receipts import publication_receipt
from zeekagent.domain.task_execution import TaskExecutionBinding


@dataclass(frozen=True)
class CacheState:
    task: AgentTask
    snapshots: tuple[SnapshotBlob, ...]
    retired: bool
    last_used: float = 0


async def inspect_cache(connection: AsyncConnection, identifier: str) -> CacheState | None:
    value = await connection.scalar(
        select(agent_tasks.c.snapshot_json).where(agent_tasks.c.id == identifier)
    )
    if value is None:
        return None
    task = AgentTask.model_validate(value)
    if task.execution_binding is None:
        return None
    binding = TaskExecutionBinding.model_validate(task.execution_binding)
    if binding.task_id != task.id or binding.contract_digest != task.admission_digest:
        return None
    if task.status in {"queued", "running", "cancelling", "unknown"}:
        return None
    lease = (
        await connection.execute(
            select(agent_task_leases.c.owner, agent_task_leases.c.updated_at).where(
                agent_task_leases.c.task_id == identifier
            )
        )
    ).first()
    if lease is not None and lease.owner is not None:
        return None
    if (
        await connection.scalar(
            select(file_ownership.c.task_id)
            .where(file_ownership.c.task_id == identifier, file_ownership.c.active.is_(True))
            .limit(1)
        )
        is not None
    ):
        return None
    owned_invocations = select(invocations.c.id).where(
        or_(
            invocations.c.id == task.invocation_id,
            invocations.c.snapshot_json["task_id"].as_string() == identifier,
        )
    )
    if (
        await connection.scalar(
            select(invocations.c.id)
            .where(
                invocations.c.id.in_(owned_invocations),
                invocations.c.status.in_(["queued", "running", "cancelling"]),
            )
            .limit(1)
        )
        is not None
    ):
        return None
    relevant = or_(
        operations.c.snapshot_json["invocation_id"].as_string().in_(owned_invocations),
        operations.c.snapshot_json["normalized_action"]["delegation_task_id"].as_string()
        == identifier,
        operations.c.snapshot_json["normalized_action"]["source_task_id"].as_string() == identifier,
        operations.c.snapshot_json["normalized_action"]["arguments"]["task_id"].as_string()
        == identifier,
    )
    if (
        await connection.scalar(
            select(operations.c.id)
            .where(relevant, operations.c.status.in_(["running", "unknown"]))
            .limit(1)
        )
        is not None
    ):
        return None
    if (
        await connection.scalar(
            select(operations.c.id)
            .where(
                relevant,
                operations.c.snapshot_json["status"].as_string().in_(["running", "unknown"]),
            )
            .limit(1)
        )
        is not None
    ):
        return None
    if (
        await connection.scalar(
            select(processes.c.id)
            .where(
                processes.c.operation_id.in_(select(operations.c.id).where(relevant)),
                processes.c.status.not_in(["exited", "failed", "cancelled"]),
            )
            .limit(1)
        )
        is not None
    ):
        return None
    if not task.baseline_snapshot_id:
        return None
    identities = {task.baseline_snapshot_id}
    latest = (
        await connection.execute(
            select(operations.c.snapshot_json["normalized_action"]["after_snapshot_id"].as_string())
            .where(
                relevant,
                operations.c.status == "succeeded",
                operations.c.snapshot_json["normalized_action"]["task_candidate"]
                .as_boolean()
                .is_(True),
            )
            .order_by(operations.c.snapshot_json["created_at"].as_string().desc())
            .limit(1)
        )
    ).first()
    if latest is not None:
        if not isinstance(latest[0], str):
            return None
        identities.add(latest[0])
    retained = task.result.get("delivery")
    delivery = retained.get("snapshot_id") if isinstance(retained, dict) else None
    if isinstance(delivery, str):
        identities.add(delivery)
    snapshots: dict[str, dict[str, Any]] = {
        key: value
        for key, value in await connection.execute(
            select(file_snapshots.c.id, file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id.in_(identities)
            )
        )
    }
    if set(snapshots) != identities:
        return None
    published = task.contract.purpose != "implementation"
    if not published:
        paths: set[str] = set()
        publications = await connection.scalars(
            select(operations.c.snapshot_json).where(
                relevant,
                operations.c.status == "succeeded",
                operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                == "apply_task_changes",
                operations.c.snapshot_json["normalized_action"]["source_task_id"].as_string()
                == task.id,
                operations.c.snapshot_json["normalized_action"]["source_epoch"].as_integer()
                == task.execution_epoch,
            )
        )
        for row in publications:
            action = row["normalized_action"]
            if (
                row["status"] == "succeeded"
                and action.get("tool") == "apply_task_changes"
                and action.get("source_task_id") == task.id
                and action.get("source_epoch") == task.execution_epoch
            ):
                operation = Operation.model_validate(row)
                publication_receipt(operation.result, operation)
                paths.update(action.get("write_paths", []))
        published = set(task.contract.writable_paths) <= paths
    if task.status == "accepted" and not published:
        return None
    return CacheState(
        task,
        tuple(
            SnapshotBlob.model_validate(snapshots[key]["manifest"]) for key in sorted(identities)
        ),
        task.status == "accepted"
        or task.managed_by == "verification"
        and task.status == "succeeded",
        datetime.fromisoformat(lease.updated_at).timestamp() if lease is not None else 0,
    )
