"""Development identity and durable mode handoffs preserve accepted work."""

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.persistence.development_repository import get_development, require_execution


async def test_modern_admission_freezes_development_and_claim_activates_its_epoch(execution):
    runs, _, session_id, *_ = execution
    first = await accept(runs, session_id, mode="ultrabuild")
    configuration = await runs.configuration(first.id)
    assert first.mode == "ultrabuild"
    assert first.development_id == configuration.development_id
    assert configuration.development_epoch == 1
    async with runs.database.engine.connect() as connection:
        development = await get_development(connection, first.development_id)
        assert development.active_run_id is None
    await runs.claim("worker")
    async with runs.database.engine.connect() as connection:
        await require_execution(connection, first.development_id, first.id, 1)
    second = await accept(runs, session_id, "followup", mode="deepbuild")
    assert second.development_id == first.development_id
    async with runs.database.engine.connect() as connection:
        await require_execution(connection, first.development_id, first.id, 1)
    await runs.finish(first.id, 1, "succeeded")
    assert (await runs.claim("worker")).id == second.id
    async with runs.database.engine.connect() as connection:
        await require_execution(connection, second.development_id, second.id, 2)


async def test_queued_mode_switch_reuses_goal_and_freezes_new_execution_without_model_reset(
    execution,
):
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.mode_handoffs import RunModeSwitch

    runs, driver, session_id, *_ = execution
    source = await accept(runs, session_id, mode="ultrabuild")
    original = await runs.configuration(source.id)
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    request = RunModeSwitch(
        expected_version=source.version, expected_generation=1, target_mode="deepbuild"
    )
    response = await service.request(source.id, request, source.version, "switch")
    await service.advance(source.id)
    switched = await service.get(source.id)
    assert switched.status == "completed"
    assert switched.id == response.body["id"]
    target = await runs.get(switched.target_run_id)
    frozen = await runs.configuration(target.id)
    assert target.id != source.id and target.turn_id == source.turn_id
    assert target.development_id == source.development_id
    assert target.mode == "deepbuild"
    assert target.generation == source.generation + 1
    assert frozen.model_binding == original.model_binding
    assert frozen.limits == original.limits
    assert frozen.execution_mode == original.execution_mode
    assert {
        "get_module_pipeline",
        "publish_module_delivery",
        "accept_module_delivery",
        "repair_module_deliveries",
    } <= set(frozen.tool_permissions["agent"]["allowed_tools"])
    assert "configure_module_pipeline" not in frozen.tool_permissions["agent"]["allowed_tools"]
    assert await runs.configuration(source.id) == original
    replay = await service.request(source.id, request, source.version, "switch")
    await service.advance(source.id)
    assert replay.body == response.body
    assert (await service.get(source.id)).target_run_id == target.id
    assert (await runs.claim("worker")).id == target.id


async def test_running_handoff_drains_model_then_preserves_written_file_without_old_tool_replay(
    execution,
    tmp_path,
):
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.mode_handoffs import RunModeSwitch

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    boundary, finish_model = asyncio.Event(), asyncio.Event()
    model_calls = 0

    async def respond(payload):
        nonlocal model_calls
        model_calls += 1
        if model_calls == 1:
            return tool_stream([("write_file", {"path": "complete.txt", "content": "preserve"})])
        if model_calls == 2:
            boundary.set()
            await asyncio.wait_for(finish_model.wait(), 10)
            return tool_stream([("write_file", {"path": "never.txt", "content": "obsolete"})])
        assert "SAME development task" in str(payload["messages"])
        assert "complete.txt" in str(payload["messages"])
        return chat_stream()

    transport(execution, respond)
    source = await accept(runs, session)
    worker = asyncio.create_task(driver.execute(await runs.claim("source")))
    await asyncio.wait_for(boundary.wait(), 10)
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    current = await runs.get(source.id)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=current.version,
            expected_generation=current.generation,
            target_mode="deepbuild",
        ),
        current.version,
        "switch",
    )
    await service.advance(source.id)
    assert (await service.get(source.id)).status == "draining"
    finish_model.set()
    await asyncio.wait_for(worker, 10)
    assert (await runs.get(source.id)).status == "paused"
    copy, *_ = await services(execution, session)
    assert (Path(copy.root_path) / "complete.txt").read_text() == "preserve"
    assert not (Path(copy.root_path) / "never.txt").exists()
    await service.advance(source.id)
    switched = await service.get(source.id)
    assert switched.status == "completed"
    await driver.execute(await runs.claim("target"))
    assert (await runs.get(switched.target_run_id)).status == "succeeded"
    assert model_calls == 3
    assert not (Path(copy.root_path) / "never.txt").exists()


async def test_unknown_effect_keeps_source_epoch_and_prevents_target_creation(execution):
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.mode_handoffs import RunModeSwitch
    from zeekagent.domain.operations import ExecutionContext

    runs, driver, session, *_ = execution
    source = await accept(runs, session, mode="ultrabuild")
    source = await runs.claim("source")
    operation = await driver.processes.operations.register(
        "effect",
        {"write": "unknown"},
        {},
        ExecutionContext(mode="trusted_local"),
        run_id=source.id,
        generation=source.generation,
    )
    lease = await driver.processes.operations.record_start(operation.id, operation.version)
    await driver.processes.operations.record_result(lease, "unknown", None)
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=source.version,
            expected_generation=source.generation,
            target_mode="deepbuild",
        ),
        source.version,
        "switch",
    )
    await service.advance(source.id)
    current = await service.get(source.id)
    assert current.status == "recovery_required" and current.target_run_id is None
    async with runs.database.engine.connect() as connection:
        await require_execution(connection, source.development_id, source.id, 1)


async def test_failed_commit_rolls_back_epoch_and_restart_creates_only_one_target(
    execution, monkeypatch
):
    import zeekagent.application.mode_handoff_inputs as pending
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.mode_handoffs import RunModeSwitch
    from zeekagent.persistence.run_tables import runs as run_table

    runs, driver, session, *_ = execution
    source = await accept(runs, session, mode="ultrabuild")
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=source.version,
            expected_generation=source.generation,
            target_mode="deepbuild",
        ),
        source.version,
        "switch",
    )
    transfer = pending.transfer_pending

    async def fail(*args):
        await transfer(*args)
        raise OSError("Simulated storage failure before commit")

    monkeypatch.setattr(pending, "transfer_pending", fail)
    with pytest.raises(OSError, match="storage failure"):
        await service.advance(source.id)
    assert (await service.get(source.id)).target_run_id is None
    assert (await runs.get(source.id)).status == "queued"
    async with runs.database.engine.connect() as connection:
        assert (await get_development(connection, source.development_id)).execution_epoch == 1
        assert len(list(await connection.scalars(select(run_table.c.id)))) == 1
    monkeypatch.setattr(pending, "transfer_pending", transfer)
    restarted = ModeSwitchService(runs, driver.connections.saver, driver)
    await restarted.advance(source.id)
    await restarted.advance(source.id)
    assert (await restarted.get(source.id)).status == "completed"
    async with runs.database.engine.connect() as connection:
        assert len(list(await connection.scalars(select(run_table.c.id)))) == 2


async def test_handoff_waits_for_command_receipt_without_stopping_or_relaunching_it(
    execution, tmp_path, monkeypatch
):
    from tests.runtime.test_shell_tools import python_command
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.application.resources import ResourceService
    from zeekagent.domain.mode_handoffs import RunModeSwitch
    from zeekagent.domain.resources import SessionPatch

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    resources = ResourceService(runs.database)
    saved_session = await resources.get_session(session)
    await resources.update_session(
        session, SessionPatch(permission_level="full"), saved_session.version
    )
    calls = 0
    launched = asyncio.Event()
    launch = driver.processes.launch

    async def observe_launch(*args, **kwargs):
        process = await launch(*args, **kwargs)
        launched.set()
        return process

    monkeypatch.setattr(driver.processes, "launch", observe_launch)

    async def respond(payload):
        nonlocal calls
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    (
                        "run_shell",
                        {
                            "command": python_command(
                                "import time; from pathlib import Path; "
                                'Path("started.txt").write_text("ready"); time.sleep(2); '
                                'Path("command.txt").write_text("completed once")'
                            ),
                            "background": True,
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    source = await accept(runs, session)
    worker = asyncio.create_task(driver.execute(await runs.claim("command")))
    try:
        await asyncio.wait_for(launched.wait(), 20)
    except TimeoutError:
        current = await runs.get(source.id)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        pytest.fail(str((calls, current)))
    process_id = next(iter(driver.processes.active))
    copy, *_ = await services(execution, session)

    async def started():
        while not (Path(copy.root_path) / "started.txt").exists():
            await driver.processes.get(process_id)
            await asyncio.sleep(0.02)

    await asyncio.wait_for(started(), 10)
    current = await runs.get(source.id)
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=current.version,
            expected_generation=current.generation,
            target_mode="deepbuild",
        ),
        current.version,
        "switch",
    )
    await service.advance(source.id)
    switch = await service.get(source.id)
    assert switch.status == "waiting_processes" and switch.pending_process_ids == [process_id]
    await asyncio.wait_for(worker, 15)
    process = await driver.processes.get(process_id)
    assert process.status == "exited" and process.exit_code == 0
    assert process.termination_reason == "completed"
    copy, *_ = await services(execution, session)
    assert (Path(copy.root_path) / "command.txt").read_text() == "completed once"
    await service.advance(source.id)
    assert (await service.get(source.id)).status == "completed"
    await driver.execute(await runs.claim("continued"))
    records = await driver.processes.list_run(
        source.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert [item["id"] for item in records.items] == [process_id]
    assert (await runs.get((await service.get(source.id)).target_run_id)).status == "succeeded"


async def test_handoff_keeps_custom_readonly_ceiling_and_explicit_specialist_request(execution):
    from zeekagent.application.agents import AgentService
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.agents import AgentCreate
    from zeekagent.domain.mode_handoffs import RunModeSwitch
    from zeekagent.domain.runs import TurnCreate

    runs, driver, session, *_ = execution
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "handoff-review",
                    "type": "sub",
                    "description": "Explicit read-only handoff template.",
                    "system_prompt": "Review the assigned evidence and return supported findings.",
                    "permission": "workspace_readonly",
                    "tools": ["read_file"],
                },
            }
        ),
        "handoff-review",
    )
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "deepbuild",
                    "type": "main",
                    "extends": "builtin",
                    "permission": "workspace_readonly",
                    "delegation": {
                        "enabled": True,
                        "template_refs": ["user:handoff-review"],
                    },
                },
            }
        ),
        "readonly-deep",
    )
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            mode="deepbuild",
            input={
                "content_blocks": [{"type": "text", "text": "Review this task"}],
                "mentioned_agents": ["user:handoff-review"],
            },
        ),
        "source",
    )
    source = await runs.get(accepted.body["run_id"])
    original = await runs.configuration(source.id)
    from zeekagent.runtime.requested_tasks import requested_task_set

    original_tasks = await requested_task_set(runs.database, source, original)
    assert original_tasks.targets == ["user:handoff-review"]
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=source.version,
            expected_generation=source.generation,
            target_mode="ultrabuild",
        ),
        source.version,
        "switch",
    )
    await service.advance(source.id)
    target = await runs.get((await service.get(source.id)).target_run_id)
    frozen = await runs.configuration(target.id)
    assert frozen.tool_permissions["agent"]["permission"] == "workspace_readonly"
    assert {
        "configure_module_pipeline",
        "get_module_pipeline",
        "publish_module_delivery",
        "accept_module_delivery",
        "repair_module_deliveries",
    } <= set(frozen.tool_permissions["agent"]["allowed_tools"])
    assert (
        await requested_task_set(runs.database, target, frozen)
    ).targets == original_tasks.targets


async def test_mode_switch_keeps_cumulative_time_and_repair_budget_across_segments(execution):
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.mode_handoffs import RunModeSwitch
    from zeekagent.domain.runs import PhaseSummary

    runs, driver, session, *_ = execution
    clock = [0]
    runs.clock_ns = lambda: clock[0]
    await accept(runs, session, mode="ultrabuild")
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    for mode, elapsed, repairs in [("deepbuild", 1000, 2), ("ultrabuild", 500, 1)]:
        source = await runs.claim("segment")
        clock[0] += elapsed * 1_000_000
        await runs.account_active_time(source.id, source.generation)
        await driver.journal.phase(
            source.id,
            source.generation,
            PhaseSummary(phase="fix", status="started", iteration=repairs),
        )
        await driver.journal.phase(
            source.id,
            source.generation,
            PhaseSummary(
                phase="verify",
                status="started",
                details={
                    "reports": {},
                    "recovery_round": 2,
                    "recovered_failures": ["retained-failure"],
                },
            ),
        )
        current = await runs.get(source.id)
        await service.request(
            source.id,
            RunModeSwitch(
                expected_version=current.version,
                expected_generation=current.generation,
                target_mode=mode,
            ),
            current.version,
            mode,
        )
        await service.advance(source.id)
        target = await runs.get((await service.get(source.id)).target_run_id)
    frozen = await runs.configuration(target.id)
    assert target.prior_elapsed_ms == 1500
    assert frozen.handoff_context["used_repairs"] == 3
    assert frozen.handoff_context["recovery_round"] == 2
    assert frozen.handoff_context["recovered_failures"] == ["retained-failure"]
    assert target.elapsed_ms == 0


async def test_progress_during_preparation_does_not_invalidate_a_verified_switch(
    execution, monkeypatch
):
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.mode_handoffs import RunModeSwitch
    from zeekagent.domain.runs import PhaseSummary

    runs, driver, session, *_ = execution
    await accept(runs, session, mode="ultrabuild")
    source = await runs.claim("source")
    prepare = runs.prepare_configuration

    async def progress(session, request):
        frozen = await prepare(session, request)
        await driver.journal.phase(
            source.id, source.generation, PhaseSummary(phase="execute", status="started")
        )
        return frozen

    monkeypatch.setattr(runs, "prepare_configuration", progress)
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    result = await service.request(
        source.id,
        RunModeSwitch(
            expected_version=source.version,
            expected_generation=source.generation,
            target_mode="deepbuild",
        ),
        source.version,
        "switch",
    )
    assert result.status_code == 202
    assert (await runs.get(source.id)).version > source.version
    await service.advance(source.id)
    assert (await service.get(source.id)).status == "completed"


async def test_switching_an_unstarted_handoff_preserves_inherited_evidence(execution, monkeypatch):
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.mode_handoffs import RunModeSwitch

    runs, driver, session, *_ = execution
    prepare = runs.prepare_configuration
    inherited = {
        "verification_baseline": {"snapshot_id": "original"},
        "completed_specialist_reports": [
            {"invocation_id": "original-review", "status": "succeeded"}
        ],
        "completed_operations": [{"id": "original-effect", "status": "succeeded"}],
        "verification_reports": {"test": {"report": {"status": "failed"}}},
        "used_repairs": 2,
    }

    async def prepared(session, request):
        return (await prepare(session, request)).model_copy(update={"handoff_context": inherited})

    monkeypatch.setattr(runs, "prepare_configuration", prepared)
    source = await accept(runs, session, mode="deepbuild")
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    for mode in ["ultrabuild", "deepbuild"]:
        await service.request(
            source.id,
            RunModeSwitch(
                expected_version=source.version,
                expected_generation=source.generation,
                target_mode=mode,
            ),
            source.version,
            mode,
        )
        await service.advance(source.id)
        source = await runs.get((await service.get(source.id)).target_run_id)
    context = (await runs.configuration(source.id)).handoff_context
    assert {key: context[key] for key in inherited} == inherited


async def test_explicit_continuation_survives_switch_without_resetting_display_time(
    execution, monkeypatch
):
    from tests.runtime.test_run_continuation import continuation, fail_then_resume
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.application.run_continuations import RunContinuationService
    from zeekagent.domain.mode_handoffs import RunModeSwitch

    runs, driver, session, *_ = execution
    fail_then_resume(execution, monkeypatch)
    original = await accept(runs, session, mode="ultrabuild")
    await driver.execute(await runs.claim("original"))
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    source = await runs.get(original.id)
    assert source.status == "paused" and source.elapsed_ms > 0
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=source.version,
            expected_generation=source.generation,
            target_mode="deepbuild",
        ),
        source.version,
        "first",
    )
    await service.advance(source.id)
    target_id = (await service.get(source.id)).target_run_id
    await driver.execute(await runs.claim("second"))
    second = await runs.get(target_id)
    assert second.status == "paused" and second.elapsed_ms > 0
    await RunContinuationService(runs, driver.connections.saver).resume(
        second.id, continuation(second), second.version, "explicit-continuation"
    )
    second = await runs.get(second.id)
    await service.request(
        second.id,
        RunModeSwitch(
            expected_version=second.version,
            expected_generation=second.generation,
            target_mode="ultrabuild",
        ),
        second.version,
        "second",
    )
    await service.advance(second.id)
    target = await runs.get((await service.get(second.id)).target_run_id)
    assert target.prior_elapsed_ms == source.elapsed_ms + second.elapsed_ms


async def test_cancellation_after_switch_request_does_not_start_a_replacement_run(execution):
    from zeekagent.application.mode_handoffs import ModeSwitchService
    from zeekagent.domain.mode_handoffs import RunModeSwitch
    from zeekagent.domain.runs import RunCancel

    runs, driver, session, *_ = execution
    source = await accept(runs, session, mode="ultrabuild")
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=source.version,
            expected_generation=source.generation,
            target_mode="deepbuild",
        ),
        source.version,
        "switch",
    )
    await runs.cancel(
        source.id,
        RunCancel(expected_version=source.version, expected_generation=source.generation),
        source.version,
        "cancel",
    )
    await service.advance(source.id)
    switch = await service.get(source.id)
    assert switch.status == "failed" and switch.target_run_id is None
