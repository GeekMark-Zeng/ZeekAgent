"""Native model-to-file-to-model execution with durable permission boundaries."""

import asyncio
import json
import threading

import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.integration.test_models import chat_stream, event
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.domain.resources import SessionCreate, WorkspaceCreate
from zeekagent.domain.runs import RunCancel


async def workspace_session(execution, root, backend="trusted_local", *, key_suffix=""):
    """Create a ready direct-workspace session for current tool execution."""
    runs, driver, _, requests, config_path, document = execution
    root.mkdir()
    if not driver.settings.working_copies.include:
        driver.settings.working_copies.include = ["file.txt"]
    (root / "file.txt").write_text("copy content")
    jobs = JobService(runs.database)
    copies = WorkspaceFileService(
        runs.database, driver.settings, jobs, ArtifactService(runs.database, driver.settings)
    )
    resources = ResourceService(
        runs.database,
        prepare_copy=copies.allocate,
        verify_agent=AgentService(runs.database, driver.settings).validate_main,
    )
    workspace = await resources.create_workspace(
        WorkspaceCreate(root_path=str(root)), "workspace" + key_suffix
    )
    session = await resources.create_session(
        SessionCreate(
            workspace_id=workspace.body["id"],
            execution_mode=backend,
            permission_level="full",
        ),
        "copy-session" + key_suffix,
    )
    lease = await jobs.claim_next({"working_copy"})
    result = await copies.execute(lease)
    await jobs.finish(lease, "succeeded", result=result)
    return session.body["id"]


def tool_stream(calls):
    base = {
        "id": "tool_response",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "test-model",
    }
    return (
        event(
            {
                **base,
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "index": index,
                                    "id": "call_" + str(index),
                                    "type": "function",
                                    "function": {"name": name, "arguments": json.dumps(arguments)},
                                }
                                for index, (name, arguments) in enumerate(calls)
                            ],
                        },
                        "finish_reason": None,
                    }
                ],
            }
        )
        + event({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
        + "data: [DONE]\n\n"
    )


def install_transport(execution, calls, before_tool=None, *, resolve_intent=False):
    runs, driver, _, requests, _, _ = execution

    def handle(request):
        payload = json.loads(request.content)
        if resolve_intent:
            from tests.runtime.test_intent_pipeline import decision, json_stream
            from tests.runtime.test_verification_pipeline import schema_name

            if schema_name(payload) == "IntentDecision":
                value = decision(intent="question")
                content = (
                    json_stream(value)
                    if payload.get("response_format")
                    else tool_stream([("IntentDecision", value)])
                )
                return httpx2.Response(
                    200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
                )
        requests.append(payload)
        first = len(requests) == 1
        if first and before_tool is not None:
            before_tool()
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=(tool_stream(calls) if first and calls else chat_stream()).encode(),
        )

    credentials = driver.factory_builder(driver.policy.authorize).credentials
    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    return requests


async def messages(runs, session_id):
    page = await HistoryService(runs.database).list_messages(
        session_id,
        role=None,
        invocation_id=None,
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    return page.items


async def test_native_tools_read_workspace_persist_results_and_reuse_complete_groups(
    execution, tmp_path
):
    runs, driver, _, _, _, _ = execution
    session = await workspace_session(
        execution,
        tmp_path / "project",
    )
    requests = install_transport(
        execution,
        [
            ("read_file", {"path": "file.txt"}),
            ("list_directory", {}),
            ("search_files", {"pattern": "*.txt"}),
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(requests) == 2
    results = [item for item in requests[-1]["messages"] if item["role"] == "tool"]
    assert len(results) == 3
    assert "copy content" in json.dumps(results)
    history = await messages(runs, session)
    assert [item["role"] for item in history] == [
        "user",
        "assistant",
        "tool",
        "tool",
        "tool",
        "assistant",
    ]
    assert all(item["status"] == "completed" for item in history)
    context = await ContextService(runs.database).get(session_id=session)
    assert set(context.message_ids) == {item["id"] for item in history[:-1]}
    actual = {item["id"]: item for item in history}
    assert all(
        source.version == actual[source.id]["version"]
        and source.digest == actual[source.id]["content_digest"]
        for source in context.message_sources
    )
    await accept(runs, session, "next")
    await driver.execute(await runs.claim("worker"))
    assert len([item for item in requests[-1]["messages"] if item["role"] == "tool"]) == 3
    log = EventLog(runs.database)
    scope = EventScope(run_id=run.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    tools = [item for item in events if item.type == "tool.execution"]
    assert len(tools) == 6
    for item in tools:
        assert_design_schema("ToolExecutionEvent", item.model_dump(mode="json"))


async def test_live_tool_revocation_returns_error_without_file_content(execution, tmp_path):
    runs, driver, _, _, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")

    agent_path = path.parent / "agents/zeekagent.yaml"
    agent_path.parent.mkdir(exist_ok=True)
    declaration = "name: zeekagent\ntype: main\nextends: builtin\ntools: "
    agent_path.write_text(declaration + "[read_file]\n")

    def revoke():
        agent_path.write_text(declaration + "[]\n")

    requests = install_transport(execution, [("read_file", {"path": "file.txt"})], revoke)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    result = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert "does not allow" in result["content"] and "copy content" not in result["content"]
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"


async def test_read_file_delivers_the_requested_page_without_an_extra_artifact_roundtrip(
    execution, tmp_path
):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(
        execution,
        root,
    )
    lines = [f"value_{index} = 'bounded file page content'\n" for index in range(150)]
    (root / "file.txt").write_bytes("".join(lines).encode("utf-8"))
    requests = install_transport(execution, [("read_file", {"path": "file.txt", "max_lines": 120})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("page"))
    assert (await runs.get(run.id)).status == "succeeded"
    result = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    page = json.loads(result["content"])
    assert page["text"] == "".join(lines[:120])
    assert page["next_line"] == 121
    assert "artifact_id" not in page


@pytest.mark.parametrize("tool_name", ["list_directory", "read_file"])
async def test_missing_relative_path_feedback_does_not_suggest_host_access(
    execution, tmp_path, tool_name
):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    requests = install_transport(execution, [(tool_name, {"path": "new-game"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("missing-path"))
    assert (await runs.get(run.id)).status == "succeeded"
    result = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert "relative path does not exist" in result["content"]
    assert "write_file" in result["content"]
    assert "absolute paths are required" not in result["content"]
    assert not (root / "new-game").exists()


async def test_frozen_tool_deny_is_not_broadened_by_live_configuration(execution, tmp_path):
    runs, driver, _, requests, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    agent_path = path.parent / "agents/zeekagent.yaml"
    agent_path.parent.mkdir(exist_ok=True)
    declaration = "name: zeekagent\ntype: main\nextends: builtin\ntools: "
    agent_path.write_text(declaration + "[]\n")
    run = await accept(runs, session)
    agent_path.write_text(declaration + "[read_file]\n")
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert not requests[0].get("tools")


@pytest.mark.parametrize(
    "arguments", [{"path": "../outside"}, {"path": "file.txt", "max_lines": True}]
)
async def test_invalid_or_outside_tool_input_is_persisted_as_an_error(
    execution, tmp_path, arguments
):
    runs, driver, _, _, _, _ = execution
    session = await workspace_session(execution, tmp_path / "project")
    requests = install_transport(execution, [("read_file", arguments)])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"
    assert "copy content" not in json.dumps(requests[-1]["messages"])


async def test_run_cancel_joins_the_file_worker_before_finishing(execution, tmp_path, monkeypatch):
    runs, driver, _, _, _, _ = execution
    session = await workspace_session(
        execution,
        tmp_path / "project",
    )
    entered, exited = threading.Event(), threading.Event()

    def slow_read(self, path, start_line, max_lines, control):
        entered.set()
        try:
            while not control.stop.wait(0.01):
                control.check()
            control.check()
        finally:
            exited.set()

    monkeypatch.setattr(ReadOnlyFiles, "read_file", slow_read)
    requests = install_transport(execution, [("read_file", {"path": "file.txt"})])
    run = await accept(runs, session)
    task = asyncio.create_task(driver.execute(await runs.claim("worker")))
    try:
        async with asyncio.timeout(10):
            assert await asyncio.to_thread(entered.wait, 5)
            current = await runs.get(run.id)
            await runs.cancel(
                run.id,
                RunCancel(expected_version=current.version, expected_generation=current.generation),
                current.version,
                "cancel",
            )
            await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert exited.is_set()
    assert (await runs.get(run.id)).status == "cancelled"
    assert len(requests) == 1


@pytest.mark.parametrize("next_turn", [False, True])
async def test_tool_sources_are_preserved_in_answers_and_later_context(
    execution, tmp_path, next_turn
):
    runs, driver, _, _, _, _ = execution
    session = await workspace_session(execution, tmp_path / "project")
    install_transport(execution, [("read_file", {"path": "file.txt"})])
    await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    if next_turn:
        await accept(runs, session, "next")
        await driver.execute(await runs.claim("worker"))
    history = await messages(runs, session)
    expected = {item["id"] for item in history[:-1]}
    if next_turn:
        context = await ContextService(runs.database).get(session_id=session)
        assert set(context.message_ids) == expected
    else:
        assert set(history[-1]["source_ids"]) == expected
