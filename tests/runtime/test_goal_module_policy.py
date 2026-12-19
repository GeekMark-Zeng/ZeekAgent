"""Module checks share task policy without hiding unresolved evidence or live effects."""

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.storage.api.verification_policy import VerificationPolicyRepository
from zeekagent.adapters.storage.internal.persistence.verification_policy import change_policy
from zeekagent.domain.errors import ServiceError


async def test_standard_module_limit_retains_evidence_and_allows_only_a_settled_incomplete_handoff(
    pipeline,
):
    async with pipeline.repository.database.transaction() as transaction:
        await change_policy(
            transaction.connection, pipeline.parent.run.development_id, "standard", 0, "on"
        )
    await pipeline.pipeline.configure(architecture(), None)
    owners = [await pipeline.owner(name) for name in ("a", "b")]
    for name, (tools, _) in zip(("a", "b"), owners, strict=True):
        await pipeline.publish(tools, name)
    await pipeline.pipeline.reconcile()
    for name in ("a", "b"):
        await pipeline.finish_check(name + "-local")
        await pipeline.pipeline.accept(name, 1)
    await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    assert state.checks["ab-group"].policy_blocked
    assert state.checks["ab-group"].report.status == "blocked"
    assert all(state.checks[name + "-local"].status == "passed" for name in ("a", "b"))
    assert (
        len(
            [
                task
                for task in await pipeline.repository.list()
                if task.contract.purpose == "verification"
            ]
        )
        == 2
    )
    policy = VerificationPolicyRepository(pipeline.repository.database)
    assert await policy.limited_module_completion(pipeline.parent.run.development_id) is None
    for _, identifier in owners:
        await pipeline.settle_owner(identifier)
    limited = await policy.limited_module_completion(pipeline.parent.run.development_id)
    assert limited["checks"] == ["ab-group"]
    assert not (await pipeline.pipeline.completion())["complete"]


async def test_goal_module_pipeline_does_not_keep_the_legacy_three_repair_ceiling(pipeline):
    async with pipeline.repository.database.transaction() as transaction:
        await change_policy(
            transaction.connection, pipeline.parent.run.development_id, "goal", 0, "on"
        )
    await pipeline.pipeline.configure(architecture(), None)
    assert (await pipeline.pipeline.load()).repair_limit is None


async def test_goal_module_retains_failed_requirements_when_a_later_report_omits_them(pipeline):
    async with pipeline.repository.database.transaction() as transaction:
        await change_policy(
            transaction.connection, pipeline.parent.run.development_id, "goal", 0, "on"
        )
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, _ = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    await pipeline.finish_check("a-local", "failed")
    original = (await pipeline.pipeline.load()).checks["a-local"].report.acceptance_items[0]
    await pipeline.write(tools, "a.py", b"a = 1\n")
    await pipeline.publish(tools, "a", "second-a")
    await pipeline.pipeline.reconcile()
    await pipeline.finish_check("a-local", "passed")
    current = (await pipeline.pipeline.load()).checks["a-local"].report
    assert current.status == "failed"
    assert original.requirement in current.summary
    assert not current.user_answer
    assert current.acceptance_items[0].criterion_id == original.criterion_id
    assert current.acceptance_items[0].status == "failed"


async def test_goal_module_can_make_four_distinct_repairs_with_the_same_original_owner(pipeline):
    async with pipeline.repository.database.transaction() as transaction:
        await change_policy(
            transaction.connection, pipeline.parent.run.development_id, "goal", 0, "on"
        )
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, identifier = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    for revision in range(5):
        items = [
            {
                "requirement": f"Required outcome {index} works.",
                "status": "passed" if index < revision else "failed",
                "evidence": "Observed the stated outcome in the module.",
                "dependency_paths": ["a.py"],
                "process_ids": [],
            }
            for index in range(4)
        ]
        await pipeline.finish_check(
            "a-local", "passed" if revision == 4 else "failed", acceptance_items=items
        )
        if revision == 4:
            break
        await pipeline.pipeline.repair(["a"], f"Correct required outcome {revision}.")
        owner = await pipeline.repository.get(identifier)
        await pipeline.repository.change(owner.id, owner.revision, status="running")
        await pipeline.write(tools, "a.py", f"a = {revision + 1}\n".encode())
        await pipeline.publish(tools, "a", f"repaired-a-{revision}")
        await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    assert len(state.repair_batches) == 4
    assert state.checks["a-local"].report.status == "passed"
    tasks = await pipeline.repository.list()
    assert len([task for task in tasks if task.contract.purpose == "verification"]) == 5
    assert state.owners["shared"] == identifier


async def test_goal_module_stops_oscillating_defects_after_one_strategy_adjustment(pipeline):
    async with pipeline.repository.database.transaction() as transaction:
        await change_policy(
            transaction.connection, pipeline.parent.run.development_id, "goal", 0, "on"
        )
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, identifier = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    for revision in range(4):
        await pipeline.finish_check(
            "a-local",
            "failed",
            acceptance_items=[
                {
                    "requirement": f"Required outcome {index} works.",
                    "status": "failed" if index == revision % 2 else "passed",
                    "evidence": "Observed the current module outcome.",
                    "dependency_paths": ["a.py"],
                    "process_ids": [],
                }
                for index in range(2)
            ],
        )
        if revision == 3:
            with pytest.raises(ServiceError) as failure:
                await pipeline.pipeline.repair(["a"], "Reassess the unresolved behavior.")
            assert failure.value.details["reason"] == "goal_no_progress"
            break
        await pipeline.pipeline.repair(["a"], "Reassess the unresolved behavior.")
        owner = await pipeline.repository.get(identifier)
        await pipeline.repository.change(owner.id, owner.revision, status="running")
        await pipeline.write(tools, "a.py", f"a = {revision + 1}\n".encode())
        await pipeline.publish(tools, "a", f"oscillating-{revision}")
        await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    assert len(state.repair_batches) == 3
    assert state.repair_batches[-1].strategy_adjustment
    assert not (await pipeline.pipeline.completion())["complete"]
    policy = VerificationPolicyRepository(pipeline.repository.database)
    assert await policy.limited_module_completion(pipeline.parent.run.development_id) is None
    await pipeline.settle_owner(identifier)
    limited = await policy.limited_module_completion(pipeline.parent.run.development_id)
    assert limited["reason"] == "goal_no_progress"
