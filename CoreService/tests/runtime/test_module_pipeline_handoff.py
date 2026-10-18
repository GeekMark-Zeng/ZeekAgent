"""Build continues an admitted pipeline through read-only durable verification."""

import asyncio
import tempfile

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_module_pipeline_graph import (
    diagnostics,
    documentation_plan,
    drive,
    wait_for_check,
)
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name
from zeekagent.application.mode_handoffs import ModeSwitchService
from zeekagent.domain.mode_handoffs import RunModeSwitch
from zeekagent.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.persistence.module_pipeline import load_pipeline


async def test_build_handoff_finishes_pipeline_without_public_developer_dispatch(
    execution, tmp_path, monkeypatch
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    session = await configure(execution, tmp_path, mode="ultrabuild", max_repairs=0, checks=[])
    (tmp_path / "project" / "guide.md").write_text("Current documented behavior.", encoding="utf-8")
    runs, driver, *_ = execution
    source = await accept(runs, session)
    source_boundary, release_source = asyncio.Event(), asyncio.Event()
    parent_calls = verifier_calls = 0

    async def respond(payload):
        nonlocal parent_calls, verifier_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        available = {item["function"]["name"] for item in payload.get("tools", [])}
        if schema_name(payload) == "VerificationReport":
            verifier_calls += 1
            assert not {"write_file", "start_agent_task", "configure_module_pipeline"} & available
            if not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            assert "Current documented behavior." in str(payload["messages"])
            return json_stream(report(dependencies=["guide.md"]))
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream([("configure_module_pipeline", {"plan": documentation_plan()})])
        if parent_calls == 2:
            source_boundary.set()
            await release_source.wait()
            return chat_stream()
        assert "configure_module_pipeline" not in available
        steps = {
            3: ("publish_module_delivery", {"module_id": "guide", "summary": "Guide ready."}),
            4: ("get_module_pipeline", {}),
            5: ("accept_module_delivery", {"module_id": "guide", "version": 1}),
        }
        if parent_calls == 5:
            await wait_for_check(runs.database, source.development_id, "guide-review")
        if parent_calls in steps:
            assert {
                "get_module_pipeline",
                "publish_module_delivery",
                "accept_module_delivery",
            } <= available
            return tool_stream([steps[parent_calls]])
        assert parent_calls <= 8, str(payload["messages"][-4:])
        return chat_stream()

    transport(execution, respond)
    worker = asyncio.create_task(driver.execute(await runs.claim("source")))
    try:
        await asyncio.wait_for(source_boundary.wait(), 20)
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
            "continue-in-build",
        )
        await service.advance(source.id)
        release_source.set()
        await asyncio.wait_for(worker, 20)
        await service.advance(source.id)
        switched = await service.get(source.id)
        assert switched.status == "completed"
        target = await runs.get(switched.target_run_id)
        run = await drive(execution, target)
        assert run.status == "succeeded", str(await diagnostics(execution, run))
        assert run.mode == "deepbuild"
        assert run.development_id == source.development_id
        tasks = await AgentTaskRepository(runs.database, run.development_id).list()
        assert len(tasks) == 1
        assert tasks[0].managed_by == "verification"
        assert tasks[0].contract.writable_paths == []
        assert tasks[0].run_id == target.id
        assert verifier_calls == 2
        async with runs.database.engine.connect() as connection:
            state = await load_pipeline(connection, run.development_id)
        assert state.deliveries["guide"].status == "accepted"
        assert state.checks["guide-review"].status == "passed"
        assert not state.repair_batches
    finally:
        release_source.set()
        if not worker.done():
            worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
