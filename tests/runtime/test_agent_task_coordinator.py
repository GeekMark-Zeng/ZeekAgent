"""Durable task coordination observes independent completion and never replays effects blindly."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_coordinator import (
    AgentTaskCoordinator,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import (
    agent_task_events,
    agent_tasks,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_file_reservations,
    developments,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership import claim_files, records
from zeekagent.adapters.storage.internal.persistence.file_ownership_tables import file_ownership
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.developments import Development
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.steering import TaskContractUpdate


@pytest.fixture
async def repository(tmp_path):
    engine = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "tasks.db"))
    async with engine.begin() as connection:
        await connection.run_sync(agent_tasks.create)
        await connection.run_sync(agent_task_events.create)
        await connection.run_sync(file_ownership.create)
        for table in (developments, development_file_reservations):
            await connection.run_sync(table.create)
        for table in (operations, processes, working_copies):
            await connection.run_sync(table.create)
        legacy = Development(
            id="development-1",
            session_id="session-1",
            goal="Exercise coordination independently of the verification strategy.",
            created_at="2026-11-03T00:00:00+00:00",
            updated_at="2026-11-03T00:00:00+00:00",
        )
        await connection.execute(
            developments.insert().values(
                id=legacy.id,
                session_id=legacy.session_id,
                status=legacy.status,
                revision=legacy.revision,
                snapshot_json=legacy.model_dump(mode="json"),
            )
        )
    yield AgentTaskRepository(Database(engine), "development-1")
    await engine.dispose()


def contract(name):
    return AgentTaskContract(
        task=name,
        acceptance_criteria=["A verified result"],
        writable_paths=[name + ".py"],
        title="Focused task",
        purpose="implementation",
    )


def verification_contract(name):
    return AgentTaskContract(
        task=name,
        acceptance_criteria=["Verify the fixed module inputs"],
        title="tester",
        purpose="verification",
    )


async def test_contract_conflict_requires_clarification_without_restarting_the_task(repository):
    task = await repository.create("conflict", contract("conflict"), "run-1", 1)
    task = await repository.change(
        task.id, task.revision, status="blocked", result={"reason": "contract_conflict"}
    )
    executed = AsyncMock()
    coordinator = AgentTaskCoordinator(repository, executed, run_id="run-1", generation=1)
    with pytest.raises(ServiceError, match="clarification"):
        await coordinator.reply(task.id, task.revision, "resume", "")
    assert await repository.get(task.id) == task
    executed.assert_not_awaited()


async def test_revised_contract_preserves_owner_and_progress_without_accepting_the_old_result(
    repository,
):
    original = await repository.create("original", contract("controls"), "run-1", 1)
    original = await repository.change(
        original.id,
        original.revision,
        status="accepted",
        result={"delivery": {"snapshot_id": "retained"}},
    )
    executed = []

    async def execute(task):
        executed.append(task)
        return {"status": "succeeded", "summary": "New criteria verified"}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    update = TaskContractUpdate(
        task="Implement keyboard controls",
        acceptance_criteria=["All controls work from the keyboard"],
        non_goals=["Do not change scoring"],
    )
    try:
        await coordinator.reply(
            original.id,
            original.revision,
            "resume",
            "Replace mouse-only controls",
            contract_update=update,
            guidance_revision=2,
        )
        await coordinator.workers[original.id]
        current = await repository.get(original.id)
        assert current.status == "succeeded" and current.guidance_revision == 2
        assert current.contract.task == update.task
        assert current.contract.acceptance_criteria == update.acceptance_criteria
        assert current.contract.writable_paths == original.contract.writable_paths
        assert current.contract.requested_capabilities == original.contract.requested_capabilities
        assert len(executed) == 1 and executed[0].id == original.id
        assert executed[0].result["delivery"]["snapshot_id"] == "retained"
    finally:
        await coordinator.close(cancelled=False)


async def test_child_result_cannot_forge_steering_admission_or_retirement(repository):
    task = await repository.create("forgery", contract("file"), "run-1", 1)
    forged = await repository.change(
        task.id,
        task.revision,
        result={
            "steering_revision": 999,
            "steering_retired": True,
            "summary": "Report text",
        },
    )
    assert forged.guidance_revision == 0 and not forged.retired
    assert forged.result["summary"] == "Report text"


async def test_suspended_coordination_dispatches_readonly_tasks_and_keeps_writers_queued(
    repository,
):
    writer = await repository.create("writer", contract("writer"), "run-1", 1)
    unmanaged = await repository.create("helper", verification_contract("helper"), "run-1", 1)
    unsafe = await repository.create(
        "unsafe", contract("unsafe"), "run-1", 1, managed_by="verification"
    )
    check = await repository.create(
        "module-check", verification_contract("check"), "run-1", 1, managed_by="verification"
    )
    executed = []

    async def execute(task):
        executed.append(task.id)
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-2", generation=2)
    coordinator.scheduling_enabled = False
    coordinator.allow_verification = True
    try:
        await coordinator.restore()
        assert check.id in coordinator.workers
        await coordinator.workers[check.id]
        assert set(executed) == {check.id, unmanaged.id}
        completed = await repository.get(check.id)
        assert (completed.status, completed.run_id, completed.generation) == (
            "succeeded",
            "run-2",
            2,
        )
        for pending in (writer, unsafe):
            assert (await repository.get(pending.id)).status == "queued"
    finally:
        await coordinator.close(cancelled=True)
    assert not coordinator.scheduling_enabled
    assert not coordinator.allow_verification


async def test_verification_permission_revoked_before_reserved_worker_enters(repository):
    execute = AsyncMock(return_value={"status": "succeeded"})
    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    coordinator.scheduling_enabled = False
    coordinator.allow_verification = True
    try:
        check = await coordinator.start(
            "module-check", verification_contract("check"), managed_by="verification"
        )
        assert check.id in coordinator.workers
        coordinator.allow_verification = False
        await coordinator.workers[check.id]
        assert (await repository.get(check.id)).status == "queued"
        execute.assert_not_awaited()
    finally:
        await coordinator.close(cancelled=True)


@pytest.mark.parametrize(
    "has_pipeline,managed_by,writes,allowed",
    [
        (True, "verification", [], True),
        (True, "coordinator", [], True),
        (True, "verification", ["app.py"], False),
        (False, "verification", [], True),
    ],
)
async def test_service_verification_admission_accepts_readonly_contracts_and_denies_source_writers(
    repository, tmp_path, monkeypatch, has_pipeline, managed_by, writes, allowed
):
    configuration = SimpleNamespace(
        development_id=repository.development_id,
        harness=None,
        limits={},
        task_scope_required=True,
        workflow_parent=False,
        execution_definition=SimpleNamespace(delegation=SimpleNamespace(enabled=True)),
    )
    parent = SimpleNamespace(
        journal=SimpleNamespace(database=repository.database),
        configuration=configuration,
        run=SimpleNamespace(id="run-1", generation=1),
        files=ReadOnlyFiles(tmp_path),
        file_lock=asyncio.Lock(),
        has_module_pipeline=has_pipeline,
    )
    delegation = SimpleNamespace(
        driver=SimpleNamespace(task_scheduler=SimpleNamespace(attach=Mock(), notify=AsyncMock())),
        parent=parent,
        configuration=configuration,
        capacity=asyncio.Semaphore(1),
        select=lambda name: SimpleNamespace(
            agent=SimpleNamespace(definition=SimpleNamespace(name=name))
        ),
    )
    tools = AgentTaskTools(delegation)
    request = verification_contract("check").model_copy(
        update={"writable_paths": writes, "purpose": "implementation" if writes else "verification"}
    )
    saved = await repository.create("saved", request, "run-1", 1, managed_by=managed_by)
    admission = AsyncMock(return_value=saved)
    monkeypatch.setattr(tools.coordinator, "start", admission)
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings.prepare_binding",
        AsyncMock(return_value=SimpleNamespace(model_dump=lambda **kwargs: {})),
    )
    if allowed:
        result = await tools.start(
            FileMutationCall(logical_key="new-check"),
            request.model_dump(mode="json"),
            baseline_snapshot_id="fixed-input",
            managed_by=managed_by,
        )
        assert result["task_id"] == saved.id
        assert result["writable_paths"] == []
    else:
        with pytest.raises(ServiceError) as error:
            await tools.start(
                FileMutationCall(logical_key="new-check"),
                request.model_dump(mode="json"),
                baseline_snapshot_id="fixed-input",
                managed_by=managed_by,
            )
        assert error.value.code == ErrorCode.PERMISSION_DENIED
        admission.assert_not_awaited()


async def test_independent_checks_do_not_jump_ahead_of_older_work_by_role(repository):
    entered, release = asyncio.Queue(), asyncio.Queue()

    async def execute(task):
        await entered.put(task.contract.task)
        await release.get()
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(
        repository, execute, run_id="run-1", generation=1, capacity=1
    )
    coordinator.scheduling_enabled = False
    await coordinator.start("oldest", contract("oldest"))
    for index in range(5):
        await coordinator.start(
            "module-check-" + str(index),
            verification_contract(f"check-{index}"),
            managed_by="verification",
        )
    coordinator.scheduling_enabled = True
    try:
        await coordinator.restore()
        assert await asyncio.wait_for(entered.get(), 2) == "oldest"
        for index in range(3):
            await release.put(None)
            assert await asyncio.wait_for(entered.get(), 2) == f"check-{index}"
    finally:
        await coordinator.close(cancelled=True)


@pytest.mark.parametrize("request_kind", ["replay", "mismatch", "new"])
async def test_task_handle_replay_does_not_repeat_workspace_admission(
    repository, tmp_path, monkeypatch, request_kind
):
    original = contract("first")
    saved = await repository.create("same-call", original, "run-1", 1)
    saved = await repository.change(saved.id, saved.revision, status="accepted")
    configuration = SimpleNamespace(
        development_id=repository.development_id,
        harness=None,
        limits={},
        task_scope_required=True,
        workflow_parent=False,
        execution_definition=SimpleNamespace(delegation=SimpleNamespace(enabled=True)),
    )
    parent = SimpleNamespace(
        journal=SimpleNamespace(database=repository.database),
        configuration=configuration,
        run=SimpleNamespace(id="run-1", generation=1),
        files=ReadOnlyFiles(tmp_path),
        file_lock=asyncio.Lock(),
    )
    delegation = SimpleNamespace(
        driver=SimpleNamespace(task_scheduler=SimpleNamespace(attach=Mock(), notify=AsyncMock())),
        parent=parent,
        configuration=configuration,
        capacity=asyncio.Semaphore(1),
        select=lambda name: SimpleNamespace(
            agent=SimpleNamespace(definition=SimpleNamespace(name=name))
        ),
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings.prepare_binding",
        AsyncMock(return_value=SimpleNamespace(model_dump=lambda **kwargs: {})),
    )
    tools = AgentTaskTools(delegation)
    blocked_admission = AsyncMock(
        side_effect=ServiceError(
            ErrorCode.OPERATION_RESULT_UNKNOWN, "An unrelated process needs reconciliation.", 409
        )
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools.task_baseline",
        blocked_admission,
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools.helper_baseline",
        blocked_admission,
    )
    requested = original if request_kind != "mismatch" else contract("changed")
    call = FileMutationCall(logical_key="new-call" if request_kind == "new" else "same-call")
    if request_kind == "replay":
        result = await tools.start(call, requested.model_dump(mode="json"))
        assert result["task_id"] == saved.id
        assert result["status"] == "accepted"
    else:
        with pytest.raises(ServiceError) as error:
            await tools.start(call, requested.model_dump(mode="json"))
        assert error.value.code == (
            ErrorCode.IDEMPOTENCY_CONFLICT
            if request_kind == "mismatch"
            else ErrorCode.OPERATION_RESULT_UNKNOWN
        )
    assert len(await repository.list()) == 1
    assert not tools.coordinator.workers


async def test_first_completion_is_observable_while_sibling_still_runs(repository):
    release = asyncio.Event()

    async def execute(task):
        if task.contract.task == "slow":
            await release.wait()
        return {"status": "succeeded", "summary": task.contract.task}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    slow = await coordinator.start("slow-call", contract("slow"))
    fast = await coordinator.start("fast-call", contract("fast"))
    await asyncio.wait_for(coordinator.workers[fast.id], 2)
    events = await coordinator.wait(0, 0)
    assert any(
        event["task_id"] == fast.id and event["status"] == "succeeded" for event in events["events"]
    )
    assert (await repository.get(slow.id)).status == "running"
    release.set()
    await coordinator.close(cancelled=False)


async def test_ready_queue_reserves_only_available_shared_capacity(repository):
    release = asyncio.Event()

    async def execute(task):
        await release.wait()
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(
        repository, execute, run_id="run-1", generation=1, capacity=2
    )
    # A synchronous specialist already occupies one of the shared child slots.
    await coordinator.capacity.acquire()
    try:
        for index in range(6):
            await coordinator.start(str(index), contract(str(index)))
        assert len(coordinator.workers) == 1
        assert sum(task.status == "queued" for task in await repository.list()) >= 5
        coordinator.capacity.release()
        async with coordinator.lock:
            await coordinator._schedule()
        assert len(coordinator.workers) == 2
    finally:
        release.set()
        await coordinator.close(cancelled=True)


async def test_rebinding_preserves_live_worker_settlement_and_routes_future_work(repository):
    started, release = asyncio.Event(), asyncio.Event()
    settlements = []

    async def execute(task):
        started.set()
        await release.wait()
        return {"status": "succeeded"}

    async def settle_first(connection, task):
        settlements.append(("first", task.id))

    async def settle_second(connection, task):
        settlements.append(("second", task.id))

    first = AgentTaskCoordinator(
        repository, execute, run_id="root", generation=1, settle_result=settle_first
    )
    worker = AsyncMock(return_value={"status": "succeeded"})
    second = AgentTaskCoordinator(
        repository, worker, run_id="root", generation=2, settle_result=settle_second
    )
    try:
        earlier = await first.start("first", contract("earlier"))
        await asyncio.wait_for(started.wait(), 2)
        first.rebind(second)
        release.set()
        await first.workers[earlier.id]
        newer = await first.start("second", contract("newer"))
        await first.workers[newer.id]
        assert settlements == [("first", earlier.id), ("second", newer.id)]
        worker.assert_awaited_once()
        assert (await repository.get(newer.id)).generation == 2
    finally:
        release.set()
        await first.close()


@pytest.mark.parametrize("run_id,generation", [("another", 2), ("root", 1)])
def test_rebinding_never_transfers_control_to_another_run_or_prior_generation(
    repository, run_id, generation
):
    current = AgentTaskCoordinator(repository, AsyncMock(), run_id="root", generation=2)
    other = AgentTaskCoordinator(repository, AsyncMock(), run_id=run_id, generation=generation)
    with pytest.raises(ServiceError) as conflict:
        current.rebind(other)
    assert conflict.value.code == ErrorCode.RUN_GENERATION_CONFLICT


async def test_worker_rechecks_dependencies_when_the_execution_lease_is_acquired(repository):
    prerequisite = await repository.create("input", contract("input"), "run-1", 1)
    prerequisite = await repository.change(
        prerequisite.id, prerequisite.revision, status="accepted"
    )
    current = prerequisite

    async def acquire(identifier, *, reconciled):
        nonlocal current
        if current == prerequisite:
            current = await repository.change(current.id, current.revision, status="blocked")
        return SimpleNamespace(token=current.revision)

    execute = AsyncMock(return_value={"status": "succeeded"})
    leases = SimpleNamespace(
        acquire=acquire, seconds=30, valid=AsyncMock(return_value=True), release=AsyncMock()
    )
    coordinator = AgentTaskCoordinator(
        repository, execute, run_id="run-1", generation=1, capacity=1, leases=leases
    )
    try:
        task = await coordinator.start(
            "consumer", contract("consumer").model_copy(update={"depends_on": [current.id]})
        )
        await coordinator.workers[task.id]
        assert (await repository.get(task.id)).status == "queued"
        execute.assert_not_called()
        leases.release.assert_awaited_once()
        await repository.change(current.id, current.revision, status="accepted")
        await coordinator.restore()
        await coordinator.workers[task.id]
        assert (await repository.get(task.id)).status == "succeeded"
        execute.assert_awaited_once()
    finally:
        await coordinator.close()


@pytest.mark.parametrize("change", ["revised", "disabled"])
async def test_obsolete_admission_cannot_execute_or_fail_the_new_queue_entry(repository, change):
    held = False

    async def acquire(identifier, *, reconciled):
        nonlocal held
        if held:
            return None
        held = True
        if change == "revised":
            queued = await repository.get(identifier)
            await repository.change(identifier, queued.revision, message="Use the revised scope.")
        else:
            coordinator.scheduling_enabled = False
        return SimpleNamespace(token=1)

    execute = AsyncMock(return_value={"status": "succeeded"})
    leases = SimpleNamespace(
        acquire=acquire, seconds=30, valid=AsyncMock(return_value=True), release=AsyncMock()
    )
    coordinator = AgentTaskCoordinator(
        repository, execute, run_id="run-1", generation=1, capacity=1, leases=leases
    )
    try:
        task = await coordinator.start("work", contract("work"))
        await coordinator.workers[task.id]
        pending = await repository.get(task.id)
        assert pending.status == "queued"
        assert pending.execution_epoch == 0
        if change == "revised":
            assert pending.message == "Use the revised scope."
        execute.assert_not_called()
        leases.release.assert_awaited_once()
    finally:
        await coordinator.close()


@pytest.mark.parametrize("result", ["return", "raise"])
async def test_late_worker_result_never_overwrites_unknown_effects(repository, result):
    async def execute(task):
        await repository.change(
            task.id, task.revision, status="unknown", result={"operation_id": "unsettled"}
        )
        if result == "raise":
            raise RuntimeError("worker cleanup failed")
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    try:
        task = await coordinator.start("operation", contract("operation"))
        await coordinator.workers[task.id]
        current = await repository.get(task.id)
        assert current.status == "unknown"
        assert current.result["operation_id"] == "unsettled"
    finally:
        await coordinator.close()


async def test_ready_queue_prioritizes_dependency_chain_then_fills_released_slot(repository):
    entered = asyncio.Queue()
    release = asyncio.Event()

    async def execute(task):
        await entered.put(task.contract.task)
        await release.wait()
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(
        repository, execute, run_id="run-1", generation=1, capacity=1
    )
    coordinator.scheduling_enabled = False
    await coordinator.start("independent", contract("independent"))
    critical = await coordinator.start("critical", contract("critical"))
    await coordinator.start(
        "downstream", contract("downstream").model_copy(update={"depends_on": [critical.id]})
    )
    coordinator.scheduling_enabled = True
    try:
        await coordinator.restore()
        assert await asyncio.wait_for(entered.get(), 2) == "critical"
        assert len(coordinator.workers) == 1
        release.set()
        assert await asyncio.wait_for(entered.get(), 2) == "independent"
        # Completion alone must never release the dependent assignment.
        assert entered.empty()
    finally:
        await coordinator.close(cancelled=True)


async def test_task_listing_preserves_creation_order_instead_of_random_identifiers(
    repository, monkeypatch
):
    identifiers = iter(["task-z", "task-a", "task-m"])
    monkeypatch.setattr(
        "zeekagent.adapters.storage.internal.persistence.agent_task_repository.new_id",
        lambda _: next(identifiers),
    )
    for name in ("oldest", "middle", "newest"):
        await repository.create(name, contract(name), "run-1", 1)
    assert [task.contract.task for task in await repository.list()] == [
        "oldest",
        "middle",
        "newest",
    ]


async def test_priority_cannot_starve_an_older_independent_assignment(repository):
    entered, release = asyncio.Queue(), asyncio.Queue()

    async def execute(task):
        await entered.put(task.contract.task)
        await release.get()
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(
        repository, execute, run_id="run-1", generation=1, capacity=1
    )
    coordinator.scheduling_enabled = False
    await coordinator.start("oldest", contract("oldest"))
    for index in range(5):
        upstream = await coordinator.start(str(index), contract(f"upstream-{index}"))
        await coordinator.start(
            "dependent-" + str(index),
            contract(f"dependent-{index}").model_copy(update={"depends_on": [upstream.id]}),
        )
    coordinator.scheduling_enabled = True
    try:
        await coordinator.restore()
        for index in range(3):
            assert await asyncio.wait_for(entered.get(), 2) == f"upstream-{index}"
            await release.put(None)
        assert await asyncio.wait_for(entered.get(), 2) == "oldest"
    finally:
        await coordinator.close(cancelled=True)


async def test_cancelling_before_worker_enters_releases_reserved_capacity(repository):
    coordinator = AgentTaskCoordinator(
        repository, AsyncMock(), run_id="run-1", generation=1, capacity=1
    )
    task = await coordinator.start("one", contract("one"))
    coordinator.scheduling_enabled = False
    coordinator.workers[task.id].cancel()
    await asyncio.gather(coordinator.workers[task.id], return_exceptions=True)
    assert not coordinator.capacity.locked()
    await coordinator.close(cancelled=True)


async def test_unavailable_execution_lease_does_not_spin_the_local_ready_queue(repository):
    leases = SimpleNamespace(acquire=AsyncMock(return_value=None))
    changed = AsyncMock()
    coordinator = AgentTaskCoordinator(
        repository,
        AsyncMock(),
        run_id="run-1",
        generation=1,
        capacity=1,
        leases=leases,
        on_changed=changed,
    )
    task = await coordinator.start("one", contract("one"))
    worker = coordinator.workers[task.id]
    try:
        await worker
        if coordinator.dispatcher is not None:
            await coordinator.dispatcher
        assert coordinator.workers[task.id] is worker
        assert leases.acquire.await_count == 1
        assert changed.await_count == 1
    finally:
        await coordinator.close(cancelled=True)


async def test_replayed_start_does_not_launch_a_second_child(repository):
    calls = []

    async def execute(task):
        calls.append(task.id)
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    first = await coordinator.start("same-call", contract("one"))
    replay = await coordinator.start("same-call", contract("one"))
    await coordinator.workers[first.id]
    await coordinator.close(cancelled=False)
    assert first.id == replay.id
    assert calls == [first.id]


async def test_repair_keeps_task_identity_and_rejects_stale_reply(repository):
    seen = []

    async def execute(task):
        seen.append((task.id, task.execution_epoch, task.message))
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    task = await coordinator.start("one", contract("one"))
    await coordinator.workers[task.id]
    completed = await repository.get(task.id)
    await coordinator.reply(task.id, completed.revision, "resume", "Fix the failing case")
    await coordinator.workers[task.id]
    with pytest.raises(ServiceError):
        await coordinator.reply(task.id, completed.revision, "resume", "stale duplicate")
    assert seen == [(task.id, 1, ""), (task.id, 2, "Fix the failing case")]
    await coordinator.close(cancelled=False)


async def test_cancel_settles_worker_before_reporting_cancelled(repository):
    entered, settled = asyncio.Event(), asyncio.Event()

    async def execute(task):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            settled.set()

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    task = await coordinator.start("one", contract("one"))
    await entered.wait()
    current = await repository.get(task.id)
    await coordinator.cancel(task.id, current.revision)
    assert settled.is_set()
    assert (await repository.get(task.id)).status == "cancelled"
    with pytest.raises(ServiceError):
        await coordinator.barrier()
    await coordinator.close(cancelled=False)


async def test_committed_cancel_is_not_overwritten_by_a_late_success_result(repository):
    entered, release = asyncio.Event(), asyncio.Event()

    async def execute(task):
        entered.set()
        await release.wait()
        return {"status": "succeeded", "summary": "Completed before cancellation reached worker"}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    task = await coordinator.start("one", contract("one"))
    await entered.wait()
    current = await repository.get(task.id)
    await repository.change(current.id, current.revision, status="cancelling")
    release.set()
    await coordinator.workers[task.id]
    assert (await repository.get(task.id)).status == "cancelled"
    await coordinator.close(cancelled=False)


async def test_recovery_of_inflight_task_fails_closed(repository):
    task = await repository.create("old-call", contract("one"), "run-1", 1)
    await repository.change(task.id, task.revision, status="running", execution_epoch=1)

    async def execute(task):
        pytest.fail("An uncertain child must not be relaunched")

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=2)
    await coordinator.restore()
    assert (await repository.get(task.id)).status == "unknown"
    with pytest.raises(ServiceError):
        await coordinator.barrier()


async def test_dependency_starts_only_after_explicit_acceptance(repository):
    executed = []

    async def execute(task):
        executed.append(task.contract.task)
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    first = await coordinator.start("first", contract("first"))
    dependent = contract("dependent").model_copy(update={"depends_on": [first.id]})
    second = await coordinator.start("second", dependent)
    await coordinator.workers[first.id]
    assert executed == ["first"]
    assert (await repository.get(second.id)).status == "queued"
    ready = await repository.get(first.id)
    await coordinator.reply(first.id, ready.revision, "accept", "Evidence reviewed")
    await coordinator.workers[second.id]
    assert executed == ["first", "dependent"]
    await coordinator.close(cancelled=False)


async def test_wait_returns_only_actionable_changes(repository):
    task = await repository.create("call", contract("one"), "run-1", 1)
    await repository.change(task.id, task.revision, status="running", execution_epoch=1)
    coordinator = AgentTaskCoordinator(repository, None, run_id="run-1", generation=1)
    result = await coordinator.wait(0, 0)
    assert result["events"] == []
    assert result["cursor"] > 0


async def test_revising_accepted_input_invalidates_dependent_acceptance(repository):
    async def execute(task):
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-1", generation=1)
    first = await coordinator.start("first", contract("first"))
    await coordinator.workers[first.id]
    first = await repository.get(first.id)
    first = await coordinator.reply(first.id, first.revision, "accept", "")
    second = await coordinator.start(
        "second", contract("second").model_copy(update={"depends_on": [first.id]})
    )
    await coordinator.workers[second.id]
    second = await repository.get(second.id)
    await coordinator.reply(second.id, second.revision, "accept", "")
    await coordinator.reply(first.id, first.revision, "resume", "Repair the shared contract")
    assert (await repository.get(second.id)).status == "blocked"
    await coordinator.close(cancelled=False)


async def test_resume_adds_owned_files_atomically_and_rejects_another_owner(repository, tmp_path):
    async def admit(connection, task):
        await claim_files(
            connection, task.development_id, task.id, tmp_path, task.contract.writable_paths
        )

    async def execute(task):
        return {"status": "succeeded"}

    coordinator = AgentTaskCoordinator(
        repository, execute, run_id="run-1", generation=1, admit=admit
    )
    first = await coordinator.start("first", contract("first"))
    second = await coordinator.start("second", contract("second"))
    await coordinator.workers[first.id]
    await coordinator.workers[second.id]
    first = await repository.get(first.id)
    await coordinator.reply(
        first.id, first.revision, "resume", "Also handle the helper", writable_paths=["helper.py"]
    )
    await coordinator.workers[first.id]
    first = await repository.get(first.id)
    assert first.contract.writable_paths == ["first.py", "helper.py"]
    replayed = await coordinator.start("first", contract("first"))
    assert replayed.id == first.id
    assert replayed.contract.writable_paths == ["first.py", "helper.py"]
    with pytest.raises(ServiceError, match="belongs"):
        await coordinator.reply(
            first.id,
            first.revision,
            "resume",
            "Conflicting request",
            writable_paths=["second.py", "must-not-leak.py"],
        )
    assert (await repository.get(first.id)).revision == first.revision
    async with repository.database.engine.connect() as connection:
        owned = await records(connection, repository.development_id, tmp_path)
    assert {row["path"]: row["task_id"] for row in owned} == {
        "first.py": first.id,
        "helper.py": first.id,
        "second.py": second.id,
    }
    await coordinator.close(cancelled=False)


async def test_reaccepting_main_owned_output_invalidates_dependents_without_resuming_owner(
    repository,
):
    accepted = []

    async def execute(task):
        return {"status": "succeeded"}

    async def pin(connection, task):
        accepted.append(task.id)

    coordinator = AgentTaskCoordinator(
        repository, execute, run_id="run-1", generation=1, accept_main=pin
    )
    first = await coordinator.start("first", contract("first"))
    await coordinator.workers[first.id]
    first = await repository.get(first.id)
    first = await repository.change(
        first.id, first.revision, status="cancelled", result={"main_takeover": True}
    )
    with pytest.raises(ServiceError, match="Explicitly accept"):
        await coordinator.barrier()
    second = await coordinator.start(
        "second", contract("second").model_copy(update={"depends_on": [first.id]})
    )
    assert second.id not in coordinator.workers
    first = await coordinator.reply(
        first.id, first.revision, "accept", "Main implementation tested"
    )
    await coordinator.workers[second.id]
    second = await repository.get(second.id)
    await coordinator.reply(second.id, second.revision, "accept", "Validated dependency use")
    await coordinator.barrier()
    first = await coordinator.reply(first.id, first.revision, "accept", "Main revised its output")
    assert (await repository.get(second.id)).status == "blocked"
    assert accepted == [first.id, first.id]
    with pytest.raises(ServiceError, match="permanently taken over"):
        await coordinator.reply(first.id, first.revision, "resume", "Cannot revive previous child")
    assert first.execution_epoch == 1
    await coordinator.close(cancelled=False)


async def test_failed_task_retains_the_public_error_code_without_private_details(repository):
    async def fail(task):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The attachment is outside this turn.",
            403,
            details={"private_content": "must not be disclosed"},
        )

    coordinator = AgentTaskCoordinator(repository, fail, run_id="run-1", generation=1)
    try:
        task = await coordinator.start(
            "failure-feedback", verification_contract("Inspect attachment")
        )
        await coordinator.workers[task.id]
        failed = await repository.get(task.id)
        assert failed.status == "failed"
        assert failed.result["error"]["code"] == "permission_denied"
        assert failed.result["error"]["message"] == "The attachment is outside this turn."
        assert "must not be disclosed" not in str(failed.result)
    finally:
        await coordinator.close(cancelled=True)
