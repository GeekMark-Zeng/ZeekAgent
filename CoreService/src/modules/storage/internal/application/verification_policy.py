"""Atomically store trusted policy commands with execution fencing and idempotent replay."""

from pydantic import JsonValue

from zeekagent.domain.commands import GoalArguments
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.storage.api.development_repository import get_development
from zeekagent.modules.storage.api.run_repository import run_record, run_row
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.modules.storage.internal.persistence.verification_policy import (
    change_policy,
    current_policy_execution,
    review_usage,
)


class VerificationPolicyRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def execute(
        self, session_id: str, request: GoalArguments, key: str
    ) -> dict[str, JsonValue]:
        async def mutate(transaction: Transaction) -> MutationResult:
            connection = transaction.connection
            development = await get_development(connection, request.development_id)
            if development.session_id != session_id:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "Task not found in this session.", 404
                )
            if request.action != "status":
                assert request.run_id is not None
                run = run_record(await run_row(connection, request.run_id))
                if any(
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
            return MutationResult(
                status_code=200,
                body={
                    "development_id": development.id,
                    "policy": policy.model_dump(mode="json") if policy else None,
                    "admissions_used": await review_usage(connection, development.id),
                    "effective_at": "next_safe_boundary",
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
