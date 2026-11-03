"""Expose trusted task-policy controls through the typed persistence port."""

from zeekagent.domain.commands import CommandResult, GoalArguments
from zeekagent.modules.storage.api.verification_policy import VerificationPolicyRepository


class VerificationPolicyService:
    def __init__(self, repository: VerificationPolicyRepository) -> None:
        self.repository = repository

    async def execute(self, session_id: str, request: GoalArguments, key: str) -> CommandResult:
        return CommandResult(
            data=await self.repository.execute(session_id, request, key),
            resource_url=f"/api/v1/sessions/{session_id}/developments",
        )
