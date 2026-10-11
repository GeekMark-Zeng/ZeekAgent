"""Specialists execute through native tool subgraphs with independently visible ownership."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import select

from tests.api.contracts import assert_design_schema
from tests.integrations.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_shell_tools import approve, python_command
from zeekagent.application.agents import AgentService
from zeekagent.application.approvals import ApprovalService
from zeekagent.application.contexts import ContextService
from zeekagent.application.history import HistoryService
from zeekagent.application.memories import MemoryService
from zeekagent.application.providers import ProviderService
from zeekagent.application.run_collections import RunCollectionService
from zeekagent.application.run_continuations import RunContinuationService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.agents import AgentCreate, AgentPatch
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderCreate
from zeekagent.domain.runs import RunCancel, RunInputCreate
from zeekagent.integrations.models import ModelFactory
from zeekagent.persistence.event_log import EventLog, EventScope
from zeekagent.persistence.execution_tables import invocations
from zeekagent.runtime.process_tools import process_tool


async def invocation_records(runs, run_id):
    async with runs.database.engine.connect() as connection:
        return list(
            (
                await connection.scalars(
                    select(invocations.c.snapshot_json).where(invocations.c.run_id == run_id)
                )
            ).all()
        )


def transport(execution, respond):
    _, driver, _, requests, *_ = execution

    async def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=(await respond(payload)).encode(),
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(handle)
    )


async def test_parallel_specialists_have_independent_inputs_events_and_context_sources(execution):
    runs, driver, session, requests, *_ = execution
    both = asyncio.Event()
    children = []

    async def respond(payload):
        if "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        ):
            children.append(payload)
            if len(children) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 5)
            return chat_stream()
        if not any(message["role"] == "tool" for message in payload["messages"]):
            return tool_stream(
                [
                    ("delegate_task", {"agent": "architect", "task": "ONLY_ARCHITECT_TASK"}),
                    ("delegate_task", {"agent": "code-reviewer", "task": "ONLY_REVIEW_TASK"}),
                ]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("delegates"))
    run = await runs.get(accepted.id)
    assert run.status == "succeeded", requests
    records = await invocation_records(runs, run.id)
    specialists = [record for record in records if record["kind"] == "subagent"]
    assert len(specialists) == 2, requests
    assert len(children) == 2
    assert all(len(request["messages"]) == 2 for request in children)
    assert {request["messages"][1]["content"] for request in children} == {
        "ONLY_ARCHITECT_TASK",
        "ONLY_REVIEW_TASK",
    }
    root = next(record for record in records if record["kind"] == "main_agent")
    for record in specialists:
        assert record["parent_id"] == root["id"] and record["depth"] == 1
        assert record["status"] == "succeeded" and record["summary"] == "Hello"
        context = await ContextService(runs.database).get(invocation_id=record["id"])
        assert len(context.agent_sources) == 1
        assert context.usage.total_tokens == 5
        assert_design_schema("Context", context.model_dump(mode="json"))
    log = EventLog(runs.database)
    scope = EventScope(run_id=run.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    emitted = (await log.read(scope, cursor)).events
    events = [event for event in emitted if event.type == "subagent.event"]
    assert len(events) == 4
    for event in events:
        assert_design_schema("SubagentEvent", event.model_dump(mode="json"))
    arguments = [event for event in emitted if event.type == "tool_call.delta"]
    assert {event.payload["tool_call_id"] for event in arguments} == {"call_0", "call_1"}
    assert {event.invocation_id for event in arguments} == {root["id"]}
    text = [event for event in emitted if event.type == "message.delta"]
    owners = {
        root["id"],
        *(item["id"] for item in specialists),
    }
    assert {event.invocation_id for event in text} <= owners
    assert {event.invocation_id for event in emitted if event.type == "message.completed"} == owners
    for event in [*arguments, *text]:
        assert_design_schema("ServerEvent", event.model_dump(mode="json"))
        message = await HistoryService(runs.database).get_message(event.payload["message_id"])
        assert message.invocation_id == event.invocation_id
        assert message.attempt_id == event.attempt_id
    assert all(
        "delegate_task" not in {item["function"]["name"] for item in child.get("tools", [])}
        for child in children
    )


async def test_specialist_file_writes_stay_inside_declared_paths(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        is_child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        has_tools = any(message["role"] == "tool" for message in payload["messages"])
        if is_child and not has_tools:
            return tool_stream(
                [
                    ("write_file", {"path": "allowed.txt", "content": "written"}),
                    ("write_file", {"path": "denied.txt", "content": "forbidden"}),
                ]
            )
        if not is_child and not has_tools:
            return tool_stream(
                [
                    (
                        "delegate_task",
                        {
                            "agent": "devops",
                            "task": "Write assigned files",
                            "writable_paths": ["allowed.txt"],
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("file-delegate"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    working_copy, *_ = await services(execution, session)
    assert (Path(working_copy.root_path) / "allowed.txt").read_text() == "written", requests
    assert not (Path(working_copy.root_path) / "denied.txt").exists()
    assert not (tmp_path / "project" / "allowed.txt").exists()
    child = next(
        item for item in await invocation_records(runs, run.id) if item["kind"] == "subagent"
    )
    assert child["artifact_ids"]
    artifact = await driver.processes.artifacts.get(child["artifact_ids"][0])
    assert artifact.filename == "allowed.txt"
    result = next(
        json.loads(message["content"])
        for message in requests[-1]["messages"]
        if message["role"] == "tool"
    )
    assert result["artifact_ids"] == child["artifact_ids"]


async def test_specialist_question_resumes_original_invocation_without_repeating_models(execution):
    runs, driver, session, requests, *_ = execution
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "architect",
                    "type": "sub",
                    "extends": "builtin",
                    "tools": ["ask_user"],
                },
            }
        ),
        "question-specialist",
    )
    child_requests = []

    async def respond(payload):
        is_child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        has_tools = any(message["role"] == "tool" for message in payload["messages"])
        if is_child:
            child_requests.append(payload)
            if not has_tools:
                return tool_stream([("ask_user", {"prompt": "Which storage?"})])
        elif not has_tools:
            return tool_stream(
                [("delegate_task", {"agent": "architect", "task": "Choose storage"})]
            )
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("question"))
    current = await runs.get(run.id)
    assert current.status == "waiting_input", requests
    original = next(
        item for item in await invocation_records(runs, run.id) if item["kind"] == "subagent"
    )
    assert original["status"] == "waiting_input"
    checkpoints = [
        saved
        async for saved in driver.connections.saver.alist(
            {"configurable": {"thread_id": run.thread_id}}
        )
    ]
    assert any(
        saved.checkpoint["channel_values"].get("zeek_invocation_id") == original["id"]
        for saved in checkpoints
    )
    questions = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": "SQLite"}]},
        ),
        current.version,
        "answer",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)
    await driver.execute(await runs.claim("resumed"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    specialists = [
        item for item in await invocation_records(runs, run.id) if item["kind"] == "subagent"
    ]
    assert len(specialists) == 1 and specialists[0]["id"] == original["id"]
    assert specialists[0]["status"] == "succeeded"
    assert len(child_requests) == 2 and len(requests) == 4
    answer = next(item for item in child_requests[-1]["messages"] if item["role"] == "tool")
    assert json.loads(answer["content"])["answer"] == "SQLite"


async def test_delegate_concurrency_limit_is_shared_by_parallel_tool_calls(execution):
    runs, driver, session, requests, path, document = execution
    document["settings"]["limits"] = {"subagents_per_run": 2}
    path.write_text(json.dumps(document))
    active = maximum = completed = 0
    pair = asyncio.Barrier(2)

    async def respond(payload):
        nonlocal active, maximum, completed
        if "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        ):
            active += 1
            maximum = max(maximum, active)
            await asyncio.wait_for(pair.wait(), 5)
            active -= 1
            completed += 1
        elif not any(message["role"] == "tool" for message in payload["messages"]):
            return tool_stream(
                [
                    ("delegate_task", {"agent": "architect", "task": f"Assignment {i}"})
                    for i in range(4)
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("capacity"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    assert maximum == 2 and completed == 4


async def test_plan_parent_cannot_lend_its_plan_write_exception_to_a_specialist(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "plan")
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "plan",
                    "type": "main",
                    "extends": "builtin",
                    "sub_agents": ["devops"],
                },
            }
        ),
        "plan-with-delegate",
    )

    async def respond(payload):
        is_child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        has_tools = any(message["role"] == "tool" for message in payload["messages"])
        if is_child and not has_tools:
            return tool_stream([("write_file", {"path": ".plan/delegate.md", "content": "denied"})])
        if not is_child and not has_tools:
            return tool_stream(
                [
                    (
                        "delegate_task",
                        {"agent": "devops", "task": "Write a plan", "writable_paths": ["."]},
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("plan-delegate"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    working_copy, *_ = await services(execution, session)
    assert not (Path(working_copy.root_path) / ".plan/delegate.md").exists()
    assert not [
        item for item in await invocation_records(runs, run.id) if item["kind"] == "subagent"
    ]


@pytest.mark.parametrize("tool_calling", [True, False])
async def test_specialist_uses_its_frozen_model_and_model_capabilities(execution, tool_calling):
    runs, driver, session, requests, path, document = execution
    profiles = document["providers"]["test"]["definition"]["model_profiles"]
    profiles.append({**profiles[0], "name": "special-model", "tool_calling": tool_calling})
    path.write_text(json.dumps(document))
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "architect",
                    "type": "sub",
                    "extends": "builtin",
                    "model_ref": "test/special-model",
                },
            }
        ),
        "special-model",
    )

    async def respond(payload):
        is_child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        if not is_child and not any(message["role"] == "tool" for message in payload["messages"]):
            return tool_stream([("delegate_task", {"agent": "architect", "task": "Analyze"})])
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("child-model"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    child = next(request for request in requests if request["model"] == "special-model")
    assert bool(child.get("tools")) == tool_calling
    record = next(
        record for record in await invocation_records(runs, run.id) if record["kind"] == "subagent"
    )
    assert record["model_ref"] == "test/special-model"
    context = await ContextService(runs.database).get(invocation_id=record["id"])
    assert context.model_ref == "test/special-model" and context.max_input_tokens == 16384


async def test_live_parent_tool_removal_prevents_an_inflight_specialist_write(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    agents = AgentService(runs.database, driver.settings)
    parent = (
        await agents.create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {"name": "build", "type": "main", "extends": "builtin"},
                }
            ),
            "live-parent",
        )
    ).body

    async def respond(payload):
        is_child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        has_tools = any(message["role"] == "tool" for message in payload["messages"])
        if is_child and not has_tools:
            await agents.change(
                parent["id"],
                AgentPatch(
                    definition={**parent["definition"], "tools": ["delegate_task", "read_file"]}
                ),
                parent["version"],
            )
            return tool_stream([("write_file", {"path": "revoked.txt", "content": "denied"})])
        if not is_child and not has_tools:
            return tool_stream(
                [
                    (
                        "delegate_task",
                        {"agent": "devops", "task": "Write", "writable_paths": ["revoked.txt"]},
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("live-parent"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    working_copy, *_ = await services(execution, session)
    assert not (Path(working_copy.root_path) / "revoked.txt").exists()
    assert any(
        "parent excludes" in message.get("content", "")
        for request in requests
        for message in request["messages"]
        if message["role"] == "tool"
    )


async def test_frozen_specialist_model_protects_provider_after_source_changes(execution):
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
                        "name": "special",
                    },
                }
            ),
            "special-provider",
        )
    ).body
    agents = AgentService(runs.database, driver.settings)
    agent = (
        await agents.create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": "architect",
                        "type": "sub",
                        "extends": "builtin",
                        "model_ref": "special/test-model",
                    },
                }
            ),
            "bound-specialist",
        )
    ).body
    run = await accept(runs, session)
    await agents.change(
        agent["id"],
        AgentPatch(definition={**agent["definition"], "model_ref": None}),
        agent["version"],
    )
    with pytest.raises(ServiceError) as error:
        await providers.delete(provider["id"], provider["version"])
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert "run:" + run.id in error.value.details["dependencies"]


async def test_cancelling_parent_stops_specialist_background_process_and_waits_for_cleanup(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    session = await workspace_session(execution, tmp_path / "project")
    agents = AgentService(runs.database, driver.settings)
    for name, kind in [("build", "main"), ("devops", "sub")]:
        await agents.create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": name,
                        "type": kind,
                        "extends": "builtin",
                        "permission": "full",
                    },
                }
            ),
            name,
        )

    async def respond(payload):
        is_child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        has_tools = any(message["role"] == "tool" for message in payload["messages"])
        if is_child and not has_tools:
            return tool_stream(
                [
                    (
                        "run_shell",
                        {
                            "command": python_command("import time; time.sleep(20)"),
                            "background": True,
                            "sandbox_permissions": "require_escalated",
                            "justification": "Exercise reviewed host command cancellation.",
                        },
                    )
                ]
            )
        if not is_child and not has_tools:
            return tool_stream(
                [
                    (
                        "delegate_task",
                        {
                            "agent": "devops",
                            "task": "Run assigned command",
                            "writable_paths": ["."],
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("shell-approval"))
    assert (await runs.get(run.id)).status == "waiting_approval", [
        message
        for payload in requests
        for message in payload["messages"]
        if message["role"] == "tool"
    ]
    approvals = ApprovalService(runs.database)
    approvals.on_resolution = RunContinuationService(runs, driver.connections.saver).queue_approval
    pending = await approvals.list(
        run_id=run.id, job_id=None, status=None, limit=50, cursor=None, snapshot_cursor=None
    )
    await approve(approvals, pending.items[0])
    task = asyncio.create_task(driver.execute(await runs.claim("background")))
    for _ in range(200):
        page = await driver.processes.list_run(run.id, limit=50, cursor=None, snapshot_cursor=None)
        if page.items and page.items[0]["status"] == "running":
            break
        await asyncio.sleep(0.03)
    assert page.items and page.items[0]["status"] == "running", requests
    child = next(
        item for item in await invocation_records(runs, run.id) if item["kind"] == "subagent"
    )
    assert child["status"] == "running"
    for retry in range(10):
        current = await runs.get(run.id)
        try:
            await runs.cancel(
                run.id,
                RunCancel(expected_generation=current.generation, expected_version=current.version),
                current.version,
                f"stop-{retry}",
            )
            break
        except ServiceError as error:
            if error.code != ErrorCode.VERSION_CONFLICT:
                raise
    else:
        pytest.fail("Cancellation kept conflicting with concurrent progress.")
    await asyncio.wait_for(task, 10)
    assert (await runs.get(run.id)).status == "cancelled"
    final_records = await invocation_records(runs, run.id)
    assert all(item["status"] == "cancelled" for item in final_records), [
        (item["kind"], item["status"]) for item in final_records
    ]
    process = await driver.processes.get(page.items[0]["id"])
    assert process.status == "exited" and process.termination_reason == "cancelled"
    assert not driver.processes.active
    with pytest.raises(ServiceError) as error:
        await process_tool(
            driver.processes,
            run.id,
            "stop_process",
            process.id,
            "wrong-owner",
            invocation_id="sibling",
        )
    assert error.value.code == ErrorCode.PERMISSION_DENIED
