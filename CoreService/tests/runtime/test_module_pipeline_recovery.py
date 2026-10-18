"""Exercise durable recovery through the module coordinator's public operations."""

from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.domain.errors import ServiceError
from zeekagent.runtime.module_check_recovery import CheckRetryDecision
from zeekagent.runtime.module_pipeline import ModulePipeline
from zeekagent.runtime.module_pipeline_guard import module_task_ready

pytestmark = pytest.mark.asyncio


async def failed_delivery(harness):
    await harness.pipeline.configure(architecture(same_owner=True), None)
    tools, owner = await harness.owner("shared")
    await harness.publish(tools, "a")
    await harness.pipeline.reconcile()
    await harness.finish_check("a-local", "failed")
    await harness.settle_owner(owner)
    return tools, owner


async def test_build_repair_uses_main_takeover_without_resuming_original_child(pipeline):
    _, owner = await failed_delivery(pipeline)
    task = await pipeline.repository.get(owner)
    await pipeline.repository.change(
        owner, task.revision, result={**task.result, "temporary_main": True}
    )
    pipeline.parent.configuration.collaboration_mode = "deepbuild"
    await pipeline.pipeline.repair(["a"], "Fix the reported defect.")
    assert (await pipeline.repository.get(owner)).status == "succeeded"
    state = await pipeline.pipeline.load()
    assert state.owners["shared"] == owner
    assert state.repair_batches[0].dispatched == [owner]


async def test_build_cannot_spend_repair_budget_before_owner_takeover(pipeline):
    _, owner = await failed_delivery(pipeline)
    pipeline.parent.configuration.collaboration_mode = "deepbuild"
    with pytest.raises(ServiceError, match="takeover|original owner"):
        await pipeline.pipeline.repair(["a"], "Fix the reported defect.")
    assert not (await pipeline.pipeline.load()).repair_batches
    assert (await pipeline.repository.get(owner)).status == "succeeded"


async def test_explicit_check_retry_keeps_snapshot_and_enqueues_one_new_attempt(
    pipeline, monkeypatch
):
    await failed_delivery(pipeline)
    state = await pipeline.pipeline.load()
    previous = state.checks["a-local"].model_copy(deep=True)
    state.checks["a-local"].status = "blocked"
    await pipeline.pipeline.save(state)
    gate = AsyncMock(return_value=CheckRetryDecision(True, "Reconciled.", "changed-context"))
    monkeypatch.setattr("zeekagent.runtime.module_check_recovery.retryable_check", gate)
    await pipeline.pipeline.retry_checks(["a-local"])
    await pipeline.pipeline.reconcile()
    current = (await pipeline.pipeline.load()).checks["a-local"]
    assert current.task_id != previous.task_id
    assert current.snapshot == previous.snapshot
    assert current.attempts == previous.attempts + 1
    assert current.status == "queued"
    assert not (await pipeline.pipeline.load()).repair_batches
    await pipeline.pipeline.retry_checks(["a-local"])
    assert gate.await_count == 1
    checks = [
        task for task in await pipeline.repository.list() if task.managed_by == "verification"
    ]
    assert len(checks) == 2


async def test_unknown_check_never_replays_or_spends_repair_budget(pipeline, monkeypatch):
    await failed_delivery(pipeline)
    state = await pipeline.pipeline.load()
    state.checks["a-local"].status = "blocked"
    await pipeline.pipeline.save(state)
    gate = AsyncMock(return_value=CheckRetryDecision(False, "Reconcile unknown effects."))
    monkeypatch.setattr("zeekagent.runtime.module_check_recovery.retryable_check", gate)
    with pytest.raises(ServiceError, match="unknown effects"):
        await pipeline.pipeline.retry_checks(["a-local"])
    current = await pipeline.pipeline.load()
    assert current.checks["a-local"].task_id == state.checks["a-local"].task_id
    assert not current.repair_batches


async def test_restart_links_admitted_check_even_when_last_task_id_save_was_lost(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, _ = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    old_task_id = state.checks["a-local"].task_id
    state.checks["a-local"].task_id = None
    await pipeline.pipeline.save(state)
    pipeline.parent.run = pipeline.parent.run.model_copy(update={"id": "new-coordinator-run"})
    pipeline.pipeline = ModulePipeline(pipeline)
    await pipeline.pipeline.reconcile()
    assert (await pipeline.pipeline.load()).checks["a-local"].task_id == old_task_id
    checks = [
        task for task in await pipeline.repository.list() if task.managed_by == "verification"
    ]
    assert len(checks) == 1


async def test_completed_repair_request_replay_keeps_original_batch(pipeline):
    tools, owner = await failed_delivery(pipeline)
    call = FileMutationCall("repair-request")
    first = await pipeline.pipeline.repair(["a"], "Fix the reported defect.", call=call)
    task = await pipeline.repository.get(owner)
    await pipeline.repository.change(owner, task.revision, status="running")
    await pipeline.write(tools, "a.py", b"a = 2\n")
    await pipeline.publish(tools, "a", "second-version")
    assert await pipeline.pipeline.repair(["a"], "Fix the reported defect.", call=call) == first
    assert len((await pipeline.pipeline.load()).repair_batches) == 1


async def test_repeated_unchanged_findings_stop_before_a_third_repair(pipeline):
    tools, owner = await failed_delivery(pipeline)
    for index in range(2):
        await pipeline.pipeline.repair(["a"], "Fix the reported defect.")
        task = await pipeline.repository.get(owner)
        await pipeline.repository.change(owner, task.revision, status="running")
        await pipeline.write(tools, "a.py", f"a = {index + 2}\n".encode())
        await pipeline.publish(tools, "a", "revision-" + str(index))
        await pipeline.pipeline.reconcile()
        await pipeline.finish_check("a-local", "failed")
        await pipeline.settle_owner(owner)
    with pytest.raises(ServiceError, match="same findings"):
        await pipeline.pipeline.repair(["a"], "Try the same change again.")
    assert len((await pipeline.pipeline.load()).repair_batches) == 2


async def test_new_local_requirement_reopens_only_its_affected_delivery(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, owner = await pipeline.owner("shared")
    for module in ("a", "b"):
        await pipeline.publish(tools, module)
        await pipeline.pipeline.reconcile()
        await pipeline.finish_check(module + "-local")
        await pipeline.pipeline.accept(module, 1)
    await pipeline.settle_owner(owner)
    state = await pipeline.pipeline.load()
    plan = state.plan.model_copy(deep=True)
    extra = plan.scopes[0].model_copy(deep=True)
    extra.id = "a-extra"
    extra.check.name = "a-extra"
    extra.check.instructions = "Verify the additional boundary behavior."
    plan.scopes.append(extra)
    await pipeline.pipeline.configure(plan, state.revision)
    current = await pipeline.pipeline.load()
    assert current.deliveries["a"].status == "stale"
    assert current.deliveries["b"].status == "accepted"


async def test_reconciled_unknown_check_collects_known_result_without_another_worker(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, _ = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    identifier = state.checks["a-local"].task_id
    task = await pipeline.repository.get(identifier)
    await pipeline.repository.change(identifier, task.revision, status="unknown")
    await pipeline.pipeline.reconcile()
    assert (await pipeline.pipeline.load()).checks["a-local"].status == "blocked"
    await pipeline.finish_check("a-local")
    current = (await pipeline.pipeline.load()).checks["a-local"]
    assert current.task_id == identifier
    assert current.status == "passed"
    checks = [
        task for task in await pipeline.repository.list() if task.managed_by == "verification"
    ]
    assert len(checks) == 1


async def test_group_failure_repair_makes_original_accepted_owner_schedulable(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, owner = await pipeline.owner("shared")
    for module in ("a", "b"):
        await pipeline.publish(tools, module)
        await pipeline.pipeline.reconcile()
        await pipeline.finish_check(module + "-local")
        await pipeline.pipeline.accept(module, 1)
    await pipeline.settle_owner(owner)
    await pipeline.pipeline.reconcile()
    await pipeline.finish_check("ab-group", "failed")
    await pipeline.pipeline.repair(["a"], "Correct the group interaction in A.")
    task = await pipeline.repository.get(owner)
    assert task.status == "queued"
    async with pipeline.repository.database.engine.connect() as connection:
        assert await module_task_ready(connection, task)
    state = await pipeline.pipeline.load()
    assert state.deliveries["a"].status == "stale"
    assert state.deliveries["b"].status == "accepted"


async def test_local_process_check_does_not_replace_whole_project_verification(pipeline):
    plan = architecture(same_owner=True)
    local = plan.scopes[0].check
    local.stage, local.requires_process = "test", True
    pipeline.parent.configuration.pipeline = {"verification": {"automatic": True}}
    await pipeline.pipeline.configure(plan, None)
    state = await pipeline.pipeline.load()
    integrated_tests = [
        scope
        for scope in state.plan.scopes
        if scope.check.requires_process
        and scope.level in {"group", "overall"}
        and set(scope.module_ids) == {"a", "b"}
    ]
    assert integrated_tests
