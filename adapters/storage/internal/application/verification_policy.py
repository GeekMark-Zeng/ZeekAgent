"""Atomically store trusted policy commands with execution fencing and idempotent replay."""

from typing import cast

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.storage.api.development_repository import get_development
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.adapters.storage.internal.persistence.verification_policy import (
    change_policy,
    current_policy_execution,
    review_usage,
)
from zeekagent.domain.commands import GoalArguments
from zeekagent.domain.errors import ErrorCode, ServiceError


class VerificationPolicyRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def limited_module_completion(self, development_id: str) -> dict[str, JsonValue] | None:
        from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
        from zeekagent.adapters.storage.internal.persistence.development_repository import (
            require_settled,
        )

        async with self.database.transaction() as transaction:
            active = await transaction.connection.scalar(
                select(agent_tasks.c.id)
                .where(
                    agent_tasks.c.development_id == development_id,
                    agent_tasks.c.snapshot_json["status"]
                    .as_string()
                    .in_(["queued", "running", "cancelling", "unknown"]),
                )
                .limit(1)
            )
            if active is not None:
                return None
            development = await get_development(transaction.connection, development_id)
            policy, pipeline = development.verification_policy, development.module_pipeline
            if policy is None or pipeline is None:
                return None
            from zeekagent.domain.module_goal_progress import goal_repair_progress

            stalled_goal = policy.strategy == "goal" and goal_repair_progress(pipeline)[1] == "stop"
            if not stalled_goal and (
                policy.strategy != "standard"
                or await review_usage(transaction.connection, development_id) < 2
            ):
                return None
            missing = [
                scope.id
                for scope in pipeline.plan.scopes
                if scope.check.enabled
                and scope.check.required
                and (record := pipeline.checks.get(scope.id)) is not None
                and (
                    record.policy_blocked
                    or (stalled_goal and record.status in {"failed", "blocked"})
                )
            ]
            if not missing:
                return None
            # This authorizes only an honest incomplete handoff, never module acceptance.
            # No live owner, unknown effect or active file lease may cross this boundary.
            await require_settled(transaction.connection, development_id)
            return {
                "checks": cast(list[JsonValue], missing),
                "revision": pipeline.revision,
                "policy_revision": policy.revision,
                "reason": "goal_no_progress" if stalled_goal else "independent_review_limit",
            }

    async def execute(
        self, session_id: str, request: GoalArguments, key: str
    ) -> dict[str, JsonValue]:
        async def mutate(transaction: Transaction) -> MutationResult:
            connection = transaction.connection
            effective_at = "next_safe_boundary"
            development = await get_development(connection, request.development_id)
            if development.session_id != session_id:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "Task not found in this session.", 404
                )
            if request.action != "status":
                assert request.run_id is not None
                run = run_record(await run_row(connection, request.run_id))
                next_task = (
                    run.status == "succeeded"
                    and development.status == "paused"
                    and development.active_run_id is None
                )
                if not next_task and any(
                    phase.phase == "response" and phase.generation in {None, run.generation}
                    for phase in run.phases
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Final delivery has already been prepared. Goal can be selected with "
                        "the next explicit task; this command does not restart completed work.",
                        409,
                        details={"reason": "goal_delivery_started"},
                    )
                if next_task:
                    effective_at = "next_explicit_task"
                if (
                    run.session_id != session_id
                    or run.development_id != development.id
                    or run.generation != request.expected_generation
                    or not await current_policy_execution(connection, development, run.id)
                    or development.status in {"completed", "cancelled"}
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The task execution changed or ended. Refresh before changing Goal; "
                        "a policy command never resumes a finished execution.",
                        409,
                        details={"reason": "goal_execution_changed"},
                    )
                assert request.expected_policy_revision is not None
                development = await change_policy(
                    connection,
                    development.id,
                    "goal" if request.action == "on" else "standard",
                    request.expected_policy_revision,
                    key,
                )
            policy = development.verification_policy
            from zeekagent.adapters.storage.internal.persistence.development_tables import (
                development_executions,
            )

            latest_run_id = await connection.scalar(
                select(development_executions.c.run_id)
                .where(
                    development_executions.c.development_id == development.id,
                    development_executions.c.epoch == development.execution_epoch,
                )
                .limit(1)
            )
            latest = run_record(await run_row(connection, latest_run_id)) if latest_run_id else None
            phase = (
                next(
                    (
                        item
                        for item in reversed(latest.phases)
                        if item.phase == "verify" and item.generation in {None, latest.generation}
                    ),
                    None,
                )
                if latest
                else None
            )
            reports = phase.details.get("reports", {}) if phase else {}
            raw_required = phase.details.get("required_checks", []) if phase else []
            required = (
                {name for name in raw_required if isinstance(name, str)}
                if isinstance(raw_required, list)
                else set()
            )
            items: list[dict[str, JsonValue]] = []
            if isinstance(reports, dict):
                for name, entry in reports.items():
                    if (required and name not in required) or not isinstance(entry, dict):
                        continue
                    report = entry.get("report")
                    values = report.get("acceptance_items", []) if isinstance(report, dict) else []
                    if isinstance(values, list):
                        items.extend(value for value in values if isinstance(value, dict))
            return MutationResult(
                status_code=200,
                body={
                    "development_id": development.id,
                    "policy": policy.model_dump(mode="json") if policy else None,
                    "admissions_used": await review_usage(connection, development.id),
                    "effective_at": effective_at,
                    "progress": {
                        "status": development.status,
                        "verification": phase.status if phase else "pending",
                        "total": len(items),
                        "passed": sum(item.get("status") == "passed" for item in items),
                        "blocked": sum(item.get("status") == "blocked" for item in items),
                    },
                },
            )

        result = await self.database.mutate(
            "POST",
            "/internal/verification-policy",
            key,
            {"session_id": session_id, **request.model_dump(mode="json", exclude_none=True)},
            mutate,
        )

        return result.body
