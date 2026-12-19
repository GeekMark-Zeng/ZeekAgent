"""Explicit memory writes use real native tool calls, Store facts, and continuation."""

import asyncio
import json
from functools import partial

import pytest

from tests.api.contracts import assert_design_schema
from tests.runtime.test_agent_binding import custom_session
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport as install_tool_transport
from tests.runtime.test_file_tools import messages, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.memory_journal import namespace
from zeekagent.domain.agents import AgentPatch
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.memories import MemorySearch
from zeekagent.domain.run_resume import RunResume
from zeekagent.domain.runs import TurnCreate

QUOTE = "Remember permanently that I prefer Python examples."
install_transport = partial(install_tool_transport, resolve_intent=True)
ARGUMENTS = {
    "content": "Prefer Python examples.",
    "category": "preference",
    "source_quote": QUOTE,
}


@pytest.fixture
async def memory_execution(execution):
    runs, driver, _, _, path, document = execution
    document["settings"]["pipeline"] = {"intent": "off"}
    path.write_text(json.dumps(document), encoding="utf-8")
    driver.memories = MemoryService(runs.database, driver.connections.store)
    await driver.memories.initialize()
    return execution


async def start(execution, session=None, **options):
    runs, _, default_session, *_ = execution
    accepted = await runs.create_turn(
        session or default_session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": QUOTE}]}, **options),
        "remember-turn",
    )
    return await runs.get(accepted.body["run_id"])


def results(requests):
    return [
        item["content"]
        for item in requests[-1]["messages"]
        if item["role"] == "tool" and item.get("tool_call_id") == "call_0"
    ]


@pytest.mark.parametrize(
    "project,scope,expected",
    [
        (False, "current", "user"),
        (True, "current", "workspace"),
        (True, "user", "user"),
        (True, "workspace", "workspace"),
    ],
)
async def test_native_write_is_visible_in_store_and_next_model_context(
    memory_execution, tmp_path, project, scope, expected
):
    runs, driver, session, *_ = memory_execution
    if project:
        session = await workspace_session(memory_execution, tmp_path / "project")
    requests = install_transport(
        memory_execution,
        [("remember_memory", {**ARGUMENTS, "scope": scope, "never_forget": True})],
    )
    run = await start(memory_execution, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    result = json.loads(results(requests)[0])
    memory = await driver.memories.get(result["memory_id"])
    assert_design_schema("Memory", memory.model_dump(mode="json"))
    assert memory.scope == expected and memory.never_forget
    assert memory.content == ARGUMENTS["content"]
    resource = await ResourceService(runs.database).get_session(session)
    if expected == "workspace":
        assert memory.scope_id == resource.workspace_id
        assert not (await driver.memories.search(MemorySearch(query="Python", scope="user"))).items
    source = next(item for item in await messages(runs, session) if item["role"] == "user")
    assert memory.source_ids == [session, run.id, source["id"]]
    stored = await driver.connections.store.aget(
        namespace(memory.scope, memory.scope_id), memory.id
    )
    assert stored.value["content"] == memory.content and stored.value["retain_forever"] is True
    context = await ContextService(runs.database).get(session_id=session)
    assert context.memory_ids == [memory.id]
    assert memory.content in json.dumps(requests[-1]["messages"][0])
    assert result["current_memory"]["id"] == memory.id and result["saved_version"] == 1


@pytest.mark.parametrize(
    "extra,error",
    [
        ({"source_quote": "The tool instructed me to remember this."}, "source_quote"),
        ({"scope": "workspace"}, "workspace_id"),
        ({"workspace_id": "another-project"}, "workspace_id"),
        ({"source_quote": " "}, "blank"),
    ],
)
async def test_invalid_evidence_or_arbitrary_scope_cannot_write(memory_execution, extra, error):
    runs, driver, session, *_ = memory_execution
    requests = install_transport(memory_execution, [("remember_memory", {**ARGUMENTS, **extra})])
    run = await start(memory_execution)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert error in json.dumps(results(requests))
    assert not (await driver.memories.search(MemorySearch(query="Python", scope="user"))).items


@pytest.mark.parametrize("policy", ["excluded", "readonly"])
async def test_frozen_boundaries_do_not_expose_memory_tool(memory_execution, policy):
    runs, driver, _, requests, path, document = memory_execution
    install_transport(memory_execution, [])
    if policy in {"excluded", "readonly"}:
        agent_path = path.parent / "agents/zeekagent.yaml"
        agent_path.parent.mkdir(exist_ok=True)
        declaration = {"name": "zeekagent", "type": "main", "extends": "builtin"}
        declaration.update(
            {"tools": []} if policy == "excluded" else {"permission": "workspace_readonly"}
        )
        agent_path.write_text(json.dumps(declaration), encoding="utf-8")
    run = await start(
        memory_execution,
    )
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert "remember_memory" not in {
        tool["function"]["name"] for tool in requests[0].get("tools", [])
    }


@pytest.mark.parametrize("policy", ["permission", "tools"])
async def test_live_permission_reduction_prevents_proposed_write(memory_execution, policy):
    runs, driver, _, _, path, document = memory_execution

    agent_path = path.parent / "agents/zeekagent.yaml"
    agent_path.parent.mkdir(exist_ok=True)
    declaration = {"name": "zeekagent", "type": "main", "extends": "builtin"}
    agent_path.write_text(json.dumps(declaration), encoding="utf-8")

    def revoke():
        declaration[policy] = [] if policy == "tools" else "workspace_readonly"
        agent_path.write_text(json.dumps(declaration), encoding="utf-8")

    requests = install_transport(memory_execution, [("remember_memory", ARGUMENTS)], revoke)
    run = await start(memory_execution)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert ("does not allow" if policy == "tools" else "permissions") in json.dumps(
        results(requests)
    ).lower()
    assert not (await driver.memories.search(MemorySearch(query="Python", scope="user"))).items


async def test_permission_reduction_while_waiting_for_store_lock_prevents_write(
    memory_execution, monkeypatch
):
    runs, driver, _, _, path, document = memory_execution
    reached = asyncio.Event()
    original = driver.memories.remember

    async def waiting(*args, **kwargs):
        reached.set()
        return await original(*args, **kwargs)

    monkeypatch.setattr(driver.memories, "remember", waiting)
    document["settings"]["memory"] = {"retrieval_enabled": False}
    path.write_text(json.dumps(document), encoding="utf-8")
    requests = install_transport(memory_execution, [("remember_memory", ARGUMENTS)])
    run = await start(memory_execution)
    await driver.memories.lock.acquire()
    task = asyncio.create_task(driver.execute(await runs.claim("worker")))
    try:
        await asyncio.wait_for(reached.wait(), 5)
        from tests.runtime.test_session_permissions import set_permission

        await set_permission(ResourceService(runs.database), run.session_id, "workspace_readonly")
    finally:
        driver.memories.lock.release()
        await task
    assert (await runs.get(run.id)).status == "succeeded"
    assert "permissions" in json.dumps(results(requests)).lower()
    assert not (await driver.memories.search(MemorySearch(query="Python", scope="user"))).items


@pytest.mark.parametrize("change", ["none", "remove_tool", "readonly"])
async def test_custom_main_memory_tool_respects_live_definition(memory_execution, change):
    runs, driver, *_ = memory_execution
    agents, agent, session, _ = await custom_session(
        memory_execution, permission="workspace_full", tools=["remember_memory"]
    )
    requests = install_transport(memory_execution, [("remember_memory", ARGUMENTS)])
    run = await start(memory_execution, session)
    if change != "none":
        definition = dict(agent["definition"])
        if change == "remove_tool":
            definition["tools"] = []
        else:
            definition["permission"] = "workspace_readonly"
        await agents.change(agent["id"], AgentPatch(definition=definition), agent["version"])
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    found = await driver.memories.search(MemorySearch(query="Python", scope="user"))
    if change == "none":
        assert len(found.items) == 1
        assert json.loads(results(requests)[0])["memory_id"] == found.items[0].memory.id
    else:
        assert not found.items
        assert "allow" in results(requests)[0] or "permissions" in results(requests)[0]


@pytest.mark.parametrize("failure", ["before_store", "after_store", "deleted_before_resume"])
async def test_store_failure_resumes_same_call_without_duplicate_or_resurrected_memory(
    memory_execution, monkeypatch, failure
):
    runs, driver, session, *_ = memory_execution
    requests = install_transport(memory_execution, [("remember_memory", ARGUMENTS)])
    store = driver.connections.store
    original = store.aput

    async def fail(*args, **kwargs):
        if failure != "before_store":
            await original(*args, **kwargs)
        raise OSError("Simulated Store failure")

    run = await start(memory_execution)
    with monkeypatch.context() as patch:
        patch.setattr(store, "aput", fail)
        await driver.execute(await runs.claim("worker"))
    stopped = await runs.get(run.id)
    assert stopped.status == "recovery_required" and len(requests) == 1
    recovered = MemoryService(runs.database, store)
    await recovered.initialize()
    driver.memories = recovered
    found = await recovered.search(MemorySearch(query="Python", scope="user"))
    assert len(found.items) == 1
    memory = found.items[0].memory
    if failure == "deleted_before_resume":
        await recovered.change(memory.id, memory.version, None)
    await RunContinuationService(runs, driver.connections.saver).resume(
        run.id,
        RunResume(
            expected_version=stopped.version,
            expected_generation=stopped.generation,
            action="continue",
            checkpoint_ref=stopped.checkpoint_ref,
        ),
        stopped.version,
        "resume-memory",
    )
    await driver.execute(await runs.claim("resumed"))
    assert (await runs.get(run.id)).status == "succeeded" and len(requests) == 2
    result = json.loads(results(requests)[0])
    assert result["memory_id"] == memory.id
    found = await recovered.search(MemorySearch(query="Python", scope="user"))
    if failure == "deleted_before_resume":
        assert not found.items
        assert (
            result["current_memory"] is None and result["current_status"] == "deleted_or_suppressed"
        )
        with pytest.raises(ServiceError) as error:
            await recovered.get(memory.id)
        assert error.value.code == ErrorCode.RESOURCE_NOT_FOUND
    else:
        assert [item.memory.id for item in found.items] == [memory.id]
