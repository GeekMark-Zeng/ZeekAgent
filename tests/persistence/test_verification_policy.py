"""Independent review admission is shared by task, module and continuation entry points."""

import asyncio

import pytest

from tests.api.test_agent_task_controls import assigned as assigned
from tests.api.test_artifacts import app as app
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    get_development,
    save,
)
from zeekagent.adapters.storage.internal.persistence.verification_policy import (
    change_policy,
    review_usage,
)
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ServiceError


def review() -> AgentTaskContract:
    return AgentTaskContract(
        title="Review the current implementation",
        purpose="verification",
        task="Check the required result using current evidence.",
        acceptance_criteria=["The required behavior is supported by evidence."],
    )


async def test_standard_reviews_share_two_admissions_across_entry_points_and_replays(assigned):
    tasks, parent = assigned
    first = await tasks.create("module-check", review(), parent.run_id, 1)
    assert await tasks.create("module-check", review(), parent.run_id, 1) == first
    await tasks.create("final-check", review(), parent.run_id, 1)
    with pytest.raises(ServiceError) as error:
        await tasks.create("recovery-check", review(), parent.run_id, 1)
    assert error.value.details["reason"] == "independent_review_limit"
    assert (
        len([task for task in await tasks.list() if task.contract.purpose == "verification"]) == 2
    )


async def test_parallel_entry_points_cannot_both_reserve_the_last_review(assigned):
    tasks, parent = assigned
    await tasks.create("first", review(), parent.run_id, 1)
    results = await asyncio.gather(
        tasks.create("module", review(), parent.run_id, 1, managed_by="verification"),
        tasks.create("final", review(), parent.run_id, 1),
        return_exceptions=True,
    )
    assert sum(not isinstance(item, Exception) for item in results) == 1
    errors = [item for item in results if isinstance(item, ServiceError)]
    assert len(errors) == 1
    assert errors[0].details["reason"] == "independent_review_limit"


async def test_cancel_releases_only_reviews_that_never_started(assigned):
    tasks, parent = assigned
    unused = await tasks.create("unused", review(), parent.run_id, 1)
    await tasks.change(unused.id, unused.revision, status="cancelled")
    started = await tasks.create("started", review(), parent.run_id, 1)
    started = await tasks.change(started.id, started.revision, status="running", execution_epoch=1)
    await tasks.change(started.id, started.revision, status="cancelled")
    await tasks.create("replacement", review(), parent.run_id, 1)
    with pytest.raises(ServiceError) as error:
        await tasks.create("third-start", review(), parent.run_id, 1)
    assert error.value.details["reason"] == "independent_review_limit"


async def test_goal_admits_more_reviews_and_disabling_preserves_usage(assigned):
    tasks, parent = assigned
    async with tasks.database.transaction() as transaction:
        changed = await change_policy(
            transaction.connection, parent.development_id, "goal", 1, "user:on"
        )
    for index in range(4):
        task = await tasks.create(str(index), review(), parent.run_id, 1)
        assert task.verification_strategy == "goal"
        task = await tasks.change(task.id, task.revision, status="running", execution_epoch=1)
        await tasks.change(task.id, task.revision, status="succeeded")
    async with tasks.database.transaction() as transaction:
        assert await review_usage(transaction.connection, parent.development_id) == 4
        await change_policy(
            transaction.connection,
            parent.development_id,
            "standard",
            changed.verification_policy.revision,
            "user:off",
        )
    with pytest.raises(ServiceError) as error:
        await tasks.create("fifth", review(), parent.run_id, 1)
    assert error.value.details["admissions_used"] == 4


async def test_new_execution_epoch_costs_a_review_but_result_updates_do_not(assigned):
    tasks, parent = assigned
    task = await tasks.create("same-task", review(), parent.run_id, 1)
    task = await tasks.change(task.id, task.revision, status="running", execution_epoch=1)
    task = await tasks.change(task.id, task.revision, status="blocked")
    task = await tasks.change(task.id, task.revision, status="queued")
    task = await tasks.change(task.id, task.revision, status="running", execution_epoch=2)
    task = await tasks.change(task.id, task.revision, status="succeeded")
    with pytest.raises(ServiceError) as error:
        await tasks.change(task.id, task.revision, status="running", execution_epoch=3)
    assert error.value.details["reason"] == "independent_review_limit"
    assert error.value.details["admissions_used"] == 2
    assert (await tasks.get(task.id)).status == "succeeded"


async def test_configured_command_checks_do_not_consume_independent_model_reviews(assigned):
    tasks, parent = assigned
    for index in range(3):
        await tasks.create(
            f"command-{index}",
            review(),
            parent.run_id,
            1,
            managed_by="verification",
            command_check={"name": f"command-{index}", "executor": "command"},
        )
    await tasks.create("first-worker", review(), parent.run_id, 1)
    await tasks.create("second-worker", review(), parent.run_id, 1)
    async with tasks.database.engine.connect() as connection:
        assert await review_usage(connection, parent.development_id) == 2


async def test_legacy_development_keeps_its_frozen_admission_behavior(assigned):
    tasks, parent = assigned
    async with tasks.database.transaction() as transaction:
        current = await get_development(transaction.connection, parent.development_id)
        await save(transaction.connection, current, verification_policy=None)
    for index in range(3):
        await tasks.create(str(index), review(), parent.run_id, 1)
    assert (
        len([task for task in await tasks.list() if task.contract.purpose == "verification"]) == 3
    )


async def test_stale_goal_toggle_cannot_overwrite_a_newer_user_choice(assigned):
    tasks, parent = assigned
    async with tasks.database.transaction() as transaction:
        await change_policy(transaction.connection, parent.development_id, "goal", 1, "user:on")
    with pytest.raises(ServiceError) as error:
        async with tasks.database.transaction() as transaction:
            await change_policy(
                transaction.connection, parent.development_id, "standard", 1, "stale:off"
            )
    assert error.value.status_code == 412
    async with tasks.database.engine.connect() as connection:
        current = await get_development(connection, parent.development_id)
    assert current.verification_policy.strategy == "goal"


async def test_next_explicit_turn_can_select_goal_for_the_same_task_with_a_target_revision(
    assigned,
):
    from zeekagent.adapters.storage.api.development_repository import admit_development
    from zeekagent.domain.verification_policy import VerificationPolicyTarget

    tasks, parent = assigned
    async with tasks.database.transaction() as transaction:
        current = await get_development(transaction.connection, parent.development_id)
        admitted = await admit_development(
            transaction.connection,
            session_id=current.session_id,
            run_id="next-goal-run",
            action="continue",
            requested_id=current.id,
            verification_strategy="goal",
            verification_policy_target=VerificationPolicyTarget(
                development_id=current.id, expected_revision=1
            ),
        )
        updated = await get_development(transaction.connection, current.id)
    assert admitted.development_id == parent.development_id
    assert updated.verification_policy.strategy == "goal"
    assert updated.verification_policy.revision == 2
    with pytest.raises(ServiceError) as error:
        async with tasks.database.transaction() as transaction:
            await admit_development(
                transaction.connection,
                session_id=current.session_id,
                run_id="stale-goal-run",
                action="continue",
                requested_id=current.id,
                verification_strategy="standard",
                verification_policy_target=VerificationPolicyTarget(
                    development_id=current.id, expected_revision=1
                ),
            )
    assert error.value.status_code == 412


async def test_a_task_key_cannot_reserve_the_closing_review(assigned):
    tasks, parent = assigned
    await tasks.create("first", review(), parent.run_id, 1)
    await tasks.create("second", review(), parent.run_id, 1)
    with pytest.raises(ServiceError) as denied:
        await tasks.create(
            "verify:closing:1:sha256:" + "a" * 64,
            review(),
            parent.run_id,
            1,
            managed_by="verification",
            baseline_snapshot_id="snapshot_untrusted",
        )
    assert denied.value.details["reason"] == "independent_review_limit"
    async with tasks.database.engine.connect() as connection:
        assert await review_usage(connection, parent.development_id) == 2
