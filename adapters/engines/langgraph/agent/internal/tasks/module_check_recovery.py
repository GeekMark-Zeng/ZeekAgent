"""Admit bounded verification recovery only after execution state and inputs are reconciled."""

import asyncio
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from sqlalchemy import or_, select

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import current_scope
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import shell_command
from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.langgraph.verification.validation_failures import (
    blocked_commands,
    environment_digest,
)
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    valid_snapshot_receipt,
)
from zeekagent.adapters.storage.api.agent_task_lease_tables import agent_task_leases
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.module_pipeline_state import ModuleCheckRecord
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process, ShellInput
from zeekagent.domain.serialization import content_digest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

MAX_CHECK_ATTEMPTS = 4


@dataclass(frozen=True)
class CheckRetryDecision:
    allowed: bool
    reason: str
    context_digest: str | None = None
    settled_process_ids: tuple[str, ...] = ()


async def recovery_context(parent: "FileToolMiddleware", task: AgentTask) -> str:
    """Hash meaningful recovery inputs, excluding run IDs, generations and event counters."""
    configuration = parent.configuration
    live = await current_permissions(parent.resolver, parent.run.session_id, parent.run.id)
    copy = await parent.copy()
    capture_policy = None
    if copy is not None:
        _, capture_policy = await PipelineSnapshots(parent).capture_configuration(copy.workspace_id)
    # The old invocation remains the source of blockers after a safe run continuation.
    source: Any = SimpleNamespace(
        journal=parent.journal,
        run=SimpleNamespace(id=task.run_id, session_id=parent.run.session_id),
    )
    blockers = await blocked_commands(source, task.invocation_id) if task.invocation_id else []
    runtimes: dict[str, Any] = {}
    for blocker in blockers:
        arguments = blocker.get("arguments", {})
        key = content_digest(arguments)
        try:
            request = ShellInput.model_validate(arguments)
            argv = await asyncio.to_thread(shell_command, request)
            runtimes[key] = await asyncio.to_thread(environment_digest, argv)
        except (OSError, ServiceError, ValueError) as error:
            runtimes[key] = {"unavailable": type(error).__name__, "reason": str(error)}
    scope = await current_scope(parent)
    specialist: dict[str, Any] = {}
    try:
        from zeekagent.domain.task_execution import TaskExecutionBinding

        binding = TaskExecutionBinding.model_validate(task.execution_binding)
        limit = await AgentPolicy(
            parent.journal.database, parent.settings, configuration
        ).current_limit()
        specialist["permissions"] = limit.model_dump(mode="json") if limit is not None else None
        if not blockers:
            specialist["model"] = binding.model.model_dump(
                mode="json", include={"model_ref", "profile"}
            )
    except ServiceError as error:
        specialist["unavailable"] = {"code": error.code, "reason": error.message}
    return content_digest(
        {
            "live_permissions": live.model_dump(mode="json"),
            "frozen_permissions": configuration.tool_permissions,
            "execution_mode": configuration.execution_mode,
            "sandbox": configuration.sandbox,
            "capture_policy": capture_policy,
            "specialist": specialist,
            "constraint": {
                "pending": scope.pending if scope is not None else False,
                "restrictions": [
                    item.write_scope.model_dump(mode="json") for item in scope.restrictions
                ]
                if scope is not None
                else [],
            },
            "blocked_command_runtimes": runtimes,
        }
    )


async def retryable_check(
    parent: "FileToolMiddleware", record: ModuleCheckRecord, task: AgentTask
) -> CheckRetryDecision:
    """Inspect recovery eligibility; never resume a worker, launch a process or replay an effect."""
    if (
        record.task_id != task.id
        or record.run_id != task.run_id
        or task.development_id != parent.configuration.development_id
        or task.baseline_snapshot_id != record.snapshot.get("snapshot_id")
        or task.managed_by != "verification"
        or task.contract.result_format != "verification"
        or task.contract.writable_paths
    ):
        return CheckRetryDecision(False, "The saved check does not identify this read-only worker.")
    if record.attempts >= MAX_CHECK_ATTEMPTS:
        return CheckRetryDecision(False, "The bounded verification recovery limit is exhausted.")
    if record.status != "blocked":
        return CheckRetryDecision(False, "Only a blocked check can enter verification recovery.")
    if task.status in {"queued", "running", "cancelling", "unknown"}:
        return CheckRetryDecision(False, "Settle and reconcile the original verification worker.")
    database = parent.journal.database
    identities = [
        operations.c.snapshot_json["normalized_action"]["delegation_task_id"].as_string() == task.id
    ]
    if task.invocation_id is not None:
        identities.append(
            operations.c.snapshot_json["invocation_id"].as_string() == task.invocation_id
        )
    async with database.engine.connect() as connection:
        current = await connection.scalar(
            select(agent_tasks.c.snapshot_json).where(
                agent_tasks.c.id == task.id,
                agent_tasks.c.development_id == task.development_id,
            )
        )
        if current is None or AgentTask.model_validate(current) != task:
            return CheckRetryDecision(False, "The original task changed; reload its current state.")
        lease = await connection.scalar(
            select(agent_task_leases.c.owner).where(
                agent_task_leases.c.task_id == task.id,
            )
        )
        if lease is not None:
            return CheckRetryDecision(False, "The original worker lease requires reconciliation.")
        invocation = (
            await connection.scalar(
                select(invocations.c.snapshot_json).where(
                    invocations.c.id == task.invocation_id,
                )
            )
            if task.invocation_id
            else None
        )
        if task.invocation_id and (
            not invocation
            or invocation.get("run_id") != task.run_id
            or invocation.get("generation") != task.generation
            or invocation.get("kind") != "subagent"
            or invocation.get("status") not in {"succeeded", "failed", "cancelled"}
        ):
            return CheckRetryDecision(False, "The original invocation has not been safely settled.")
        values = list(
            await connection.scalars(
                select(operations.c.snapshot_json).where(
                    or_(*identities),
                )
            )
        )
        if any(value.get("status") in {"running", "unknown"} for value in values):
            return CheckRetryDecision(False, "Reconcile in-flight or unknown verification effects.")
        operation_ids = [value["id"] for value in values]
        process_values = (
            list(
                await connection.scalars(
                    select(processes.c.snapshot_json).where(
                        processes.c.operation_id.in_(operation_ids),
                    )
                )
            )
            if operation_ids
            else []
        )
    if any(
        value.get("status") not in {"exited", "failed"}
        or value.get("termination_reason") == "unknown"
        for value in process_values
    ):
        return CheckRetryDecision(False, "Reconcile the original verification processes first.")
    context = await recovery_context(parent, task)
    recovered_cancellation = task.status in {"cancelled", "blocked"} and any(
        task.result.get(flag) is True
        for flag in (
            "service_shutdown",
            "parent_waiting",
            "restart_reconciled",
        )
    )
    if not recovered_cancellation and (
        record.recovery_context_digest is None or record.recovery_context_digest == context
    ):
        return CheckRetryDecision(
            False,
            "No changed environment, permissions or configuration justifies another check.",
            context,
        )
    retained: list[str] = []
    by_operation = {value["id"]: value for value in values}
    copy = await parent.copy()
    policy = None
    if copy is not None:
        _, policy = await PipelineSnapshots(parent).capture_configuration(copy.workspace_id)
    for value in process_values:
        try:
            process = Process.model_validate(value)
            operation = Operation.model_validate(by_operation[process.operation_id])
        except (ValueError, KeyError):
            continue
        action = operation.normalized_action
        argv = action.get("argv")
        if (
            (process.run_id, process.generation, process.invocation_id)
            != (task.run_id, task.generation, task.invocation_id)
            or (operation.run_id, operation.generation, operation.invocation_id)
            != (task.run_id, task.generation, task.invocation_id)
            or action.get("delegation_task_id") != task.id
            or action.get("delegation_epoch") != task.execution_epoch
            or action.get("tool") != "run_validation"
            or process.status != "exited"
            or process.exit_code != 0
            or process.termination_reason != "completed"
            or process.finished_at is None
            or action.get("verification_capture_config_digest") != policy
            or not isinstance(argv, list)
            or not argv
            or not all(isinstance(argument, str) for argument in argv)
            or not valid_snapshot_receipt(
                process, by_operation[process.operation_id], record.snapshot["digest"]
            )
        ):
            continue
        if action.get("environment_digest") == await asyncio.to_thread(
            environment_digest, [str(argument) for argument in argv]
        ):
            retained.append(process.id)
    return CheckRetryDecision(
        True,
        "The settled check has a bounded, evidence-backed recovery path.",
        context,
        tuple(sorted(retained)),
    )
