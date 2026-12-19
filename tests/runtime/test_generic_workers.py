"""Native generic workers keep durable ownership without built-in role resources."""

import asyncio
import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.delivery_streams import delivery_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)


async def test_generic_analysis_runs_without_catalog_subagents(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    child_done = asyncio.Event()
    parent_calls = 0

    async def respond(payload):
        nonlocal parent_calls
        system = json.dumps(payload["messages"][0]["content"])
        if "Complete this one admitted assignment" in system:
            assert not {"start_agent_task", "run_shell", "write_file"}.intersection(
                tool["function"]["name"] for tool in payload.get("tools", [])
            )
            child_done.set()
            return chat_stream()
        parent_calls += 1
        assert parent_calls < 5
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Inspect a focused question",
                            "purpose": "analysis",
                            "task": "Explain the supplied fixed interface.",
                            "acceptance_criteria": ["Return a supported explanation."],
                        },
                    )
                ]
            )
        await asyncio.wait_for(child_done.wait(), 5)
        tasks = driver.task_scheduler.entries[accepted.id]
        cursor = 0
        while True:
            rows = await repository.list()
            if rows and rows[0].status in {"succeeded", "accepted"}:
                task = rows[0]
                break
            cursor = (await tasks.coordinator.wait(cursor, 5))["cursor"]
        if parent_calls == 2:
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("generic-worker")), 20)
    tasks = await repository.list()
    assert (await runs.get(accepted.id)).status == "succeeded", [task.result for task in tasks]
    assert len(tasks) == 1
    assert tasks[0].status == "accepted"
    assert tasks[0].execution_binding["task_id"] == tasks[0].id
    assert tasks[0].contract.template_ref is None


async def test_implementation_does_not_publish_before_explicit_acceptance(execution, tmp_path):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    parent_calls = child_calls = 0
    child_tools = set()

    async def respond(payload):
        nonlocal parent_calls, child_calls
        if "Complete this one admitted assignment" in json.dumps(payload["messages"][0]):
            child_calls += 1
            child_tools.update(tool["function"]["name"] for tool in payload.get("tools", []))
            if child_calls == 1:
                return tool_stream(
                    [("write_file", {"path": "logic.py", "content": "value = 42\n"})]
                )
            return delivery_stream()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Implement the value",
                            "purpose": "implementation",
                            "task": "Create logic.py with value 42.",
                            "writable_paths": ["logic.py"],
                            "acceptance_criteria": ["The value equals 42."],
                        },
                    )
                ]
            )
        coordinator = driver.task_scheduler.entries[accepted.id].coordinator
        cursor = 0
        while True:
            task = (await repository.list())[0]
            if task.status not in {"running", "queued"}:
                break
            cursor = (await coordinator.wait(cursor, 5))["cursor"]
        assert task.status in {"succeeded", "accepted"}, task.result
        if parent_calls == 2:
            assert not (root / "logic.py").exists()
            assert task.result["delivery"]["snapshot_id"]
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("private-delivery")), 25)
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert (root / "logic.py").read_text() == "value = 42\n"
    assert (await repository.list())[0].status == "accepted"
    assert "write_file" in child_tools
    assert "publish_module_delivery" not in child_tools
    from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
    from zeekagent.adapters.storage.internal.persistence.file_ownership import records

    async with runs.database.engine.connect() as connection:
        ownership = await records(connection, accepted.development_id, root)
    assert ownership[0]["settled_digest"] == content_digest(b"value = 42\n")


async def test_missing_candidate_cache_rebuilds_confirmed_edits_on_the_original_checkpoint(
    execution, tmp_path
):
    from sqlalchemy import select

    from zeekagent.adapters.storage.internal.persistence.operation_tables import operations

    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    run = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, run.development_id)
    resumed = []

    async def respond(payload):
        messages = payload["messages"]
        if "Complete this one admitted assignment" in json.dumps(messages[0]):
            results = [item for item in messages if item["role"] == "tool"]
            if not results:
                return tool_stream([("write_file", {"path": "saved.py", "content": "value = 7\n"})])
            if len(results) == 1:
                return tool_stream(
                    [("report_agent_blocked", {"message": "Confirm the existing value."})]
                )
            if len(results) == 2:
                assert "Keep the saved value" in json.dumps(results)
                return tool_stream([("read_file", {"path": "saved.py"})])
            assert "value = 7" in results[-1]["content"]
            return delivery_stream()
        tasks = await repository.list()
        if not tasks:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Implement saved state",
                            "purpose": "implementation",
                            "task": "Create saved.py, confirm the value, then deliver it.",
                            "writable_paths": ["saved.py"],
                            "acceptance_criteria": ["The saved value is retained."],
                        },
                    )
                ]
            )
        task = tasks[0]
        if task.status == "blocked":
            assert not resumed
            resumed.append(task.invocation_id)
            cache = driver.settings.data_dir / "task-workspaces" / task.id / "saved.py"
            assert cache.read_text() == "value = 7\n"
            cache.unlink()
            assert not (root / "saved.py").exists()
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "resume",
                            "message": "Keep the saved value.",
                        },
                    )
                ]
            )
        if task.status == "succeeded":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        if task.status == "accepted":
            return chat_stream()
        assert task.status in {"running", "queued"}, task.result
        return tool_stream(
            [
                (
                    "wait_agent_tasks",
                    {
                        "after_cursor": (await repository.events(0))["cursor"],
                        "timeout_seconds": 5,
                    },
                )
            ]
        )

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("rebuild-candidate")), 40)
    from tests.runtime.background_runs import finish_background_run

    await finish_background_run(runs, driver, run.id)
    task = (await repository.list())[0]
    assert (await runs.get(run.id)).status == "succeeded"
    assert task.status == "accepted" and task.execution_epoch == 2
    assert resumed == [task.invocation_id]
    assert (root / "saved.py").read_text() == "value = 7\n"
    async with runs.database.engine.connect() as connection:
        writes = list(
            await connection.scalars(
                select(operations.c.snapshot_json).where(
                    operations.c.snapshot_json["normalized_action"][
                        "delegation_task_id"
                    ].as_string()
                    == task.id,
                    operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                    == "write_file",
                )
            )
        )
    assert len(writes) == 1 and writes[0]["status"] == "succeeded"


async def test_main_can_acknowledge_a_blocked_readonly_task_without_a_workspace(execution):
    from tests.runtime.background_runs import finish_background_run
    from tests.runtime.task_responses import settle_tasks

    runs, driver, session, *_ = execution
    run = await accept(runs, session)
    parents = 0

    async def respond(payload):
        nonlocal parents
        if "Complete this one admitted assignment" in json.dumps(payload["messages"][0]):
            return tool_stream(
                [("report_agent_blocked", {"message": "The external evidence is unavailable."})]
            )
        parents += 1
        assert parents < 10
        if parents == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Inspect supplied facts",
                            "purpose": "analysis",
                            "task": "Assess the supplied evidence.",
                            "acceptance_criteria": [
                                "Return findings or the explicit missing input."
                            ],
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("readonly-blocker")), 30)
    await finish_background_run(runs, driver, run.id)
    assert (await runs.get(run.id)).status == "succeeded"
    task = (await AgentTaskRepository(runs.database, run.development_id).list())[0]
    assert task.status == "accepted" and task.result["main_takeover"]
    assert "external evidence" in task.result["questions"][0]["message"]
    assert task.contract.writable_paths == []


async def test_active_task_keeps_its_frozen_template_model_after_the_template_changes(execution):
    from tests.runtime.background_runs import finish_background_run
    from tests.runtime.task_responses import settle_tasks
    from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
    from zeekagent.adapters.engines.runtime.execution.internal.application.providers import (
        ProviderService,
    )
    from zeekagent.domain.agents import AgentCreate, AgentPatch
    from zeekagent.domain.errors import ServiceError
    from zeekagent.domain.providers import ProviderCreate

    runs, driver, session, _, _, document = execution
    providers = ProviderService(runs.database, driver.settings, driver.credentials)
    provider = (
        await providers.create(
            ProviderCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "enabled": True,
                    "definition": {
                        **document["providers"]["test"]["definition"],
                        "name": "focused",
                    },
                }
            ),
            "focused-provider",
        )
    ).body
    agents = AgentService(runs.database, driver.settings)
    template = (
        await agents.create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": "focused-facts",
                        "type": "sub",
                        "description": "Read supplied facts.",
                        "system_prompt": "Return supported findings or an explicit missing input.",
                        "tools": ["report_agent_blocked"],
                        "model_ref": "focused/test-model",
                    },
                }
            ),
            "focused-template",
        )
    ).body
    await agents.create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "zeekagent",
                    "type": "main",
                    "extends": "builtin",
                    "delegation": {"enabled": True, "template_refs": ["user:focused-facts"]},
                },
            }
        ),
        "template-coordinator",
    )
    run = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, run.development_id)
    protected = []

    async def respond(payload):
        if "Complete this one admitted assignment" in json.dumps(payload["messages"][0]):
            return tool_stream([("report_agent_blocked", {"message": "Evidence is missing."})])
        tasks = await repository.list()
        if not tasks:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Inspect facts",
                            "purpose": "analysis",
                            "template_ref": "user:focused-facts",
                            "task": "Inspect the supplied facts.",
                            "acceptance_criteria": ["Report findings or missing evidence."],
                        },
                    )
                ]
            )
        if tasks[0].status == "blocked" and not protected:
            await agents.change(
                template["id"],
                AgentPatch(definition={**template["definition"], "model_ref": None}),
                template["version"],
            )
            with pytest.raises(ServiceError) as caught:
                await providers.delete(provider["id"], provider["version"])
            assert caught.value.code == "dependency_conflict"
            assert any(tasks[0].id in str(item) for item in caught.value.details["dependencies"])
            protected.append(tasks[0].id)
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("frozen-template-model")), 30)
    await finish_background_run(runs, driver, run.id)
    task = (await repository.list())[0]
    assert protected == [task.id]
    assert task.execution_binding["model"]["model_ref"] == "focused/test-model"
    assert task.status == "accepted"
