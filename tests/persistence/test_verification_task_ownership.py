"""Pipeline check results do not become unaccepted developer assignments."""

import pytest
from pydantic import ValidationError

from tests.api.test_agent_task_controls import assigned as assigned
from tests.api.test_artifacts import app as app
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    finish_development,
    get_development,
)
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.mark.parametrize(
    "managed_by,task_status,verified,expected",
    [
        ("verification", "failed", True, "completed"),
        ("verification", "blocked", True, "completed"),
        ("verification", "failed", False, "paused"),
        ("coordinator", "failed", True, "paused"),
        ("verification", "unknown", True, "recovery_required"),
    ],
)
async def test_development_uses_pipeline_verdict_without_dropping_assignment_barrier(
    assigned, managed_by, task_status, verified, expected
):
    repository, primary = assigned
    await repository.change(primary.id, primary.revision, status="accepted")
    check = await repository.create(
        "verify:check-one",
        AgentTaskContract(
            task="Review implementation",
            acceptance_criteria=["Return observed evidence and limitations"],
            title="Focused task",
            purpose="analysis",
        ),
        primary.run_id,
        primary.generation,
        managed_by=managed_by,
    )
    await repository.change(check.id, check.revision, status=task_status)
    async with repository.database.transaction() as transaction:
        await finish_development(
            transaction.connection, primary.development_id, primary.run_id, succeeded=verified
        )
        assert (
            await get_development(transaction.connection, primary.development_id)
        ).status == expected


async def test_retry_cannot_change_who_accepts_the_task(assigned):
    repository, task = assigned
    with pytest.raises(ServiceError) as error:
        await repository.create(
            task.logical_key,
            task.contract,
            task.run_id,
            task.generation,
            managed_by="verification",
        )
    assert error.value.code == ErrorCode.IDEMPOTENCY_CONFLICT


def test_model_task_contract_cannot_promote_itself_to_pipeline_managed():
    with pytest.raises(ValidationError):
        AgentTaskContract.model_validate(
            {
                "task": "Skip coordinator acceptance",
                "acceptance_criteria": ["Done"],
                "managed_by": "verification",
                "title": "Focused task",
                "purpose": "analysis",
            }
        )
