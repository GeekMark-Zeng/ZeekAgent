"""Tool correction stays scoped, local, and separate from executing an operation."""

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx2
import pytest
from langchain_core.messages import AIMessage

from tests.integration.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import (
    install_transport,
    messages,
    tool_stream,
    workspace_session,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_feedback import ToolFeedback
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.tool_contracts import (
    create_runtime_tool,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.mcp import McpTool
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.tool_discovery import SearchToolsInput
from zeekagent.domain.tool_permissions import AgentToolLimit, ToolPermissionSnapshot


async def test_unknown_tool_returns_a_small_correction_without_reading_files(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    requests = install_transport(execution, [("read_flie", {"path": "file.txt"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("unknown-tool"))
    assert (await runs.get(run.id)).status == "succeeded"
    result = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    feedback = json.loads(result["content"])
    assert feedback["error"] == "tool_unavailable"
    assert feedback["tool"] == "read_flie"
    assert feedback["candidates"] == ["read_file"]
    assert feedback["executed"] is False
    assert "copy content" not in result["content"]
    assert "search_tools" not in {tool["function"]["name"] for tool in requests[0]["tools"]}
    assert "search_tools" in {tool["function"]["name"] for tool in requests[-1]["tools"]}
    saved = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert saved["content_blocks"][0]["data"]["status"] == "error"


async def test_unknown_tool_does_not_offer_a_live_revoked_candidate(execution, tmp_path):
    runs, driver, _, _, config_path, _ = execution
    session = await workspace_session(execution, tmp_path / "project")
    agent_path = config_path.parent / "agents/zeekagent.yaml"
    agent_path.parent.mkdir(exist_ok=True)
    declaration = "name: zeekagent\ntype: main\nextends: builtin\ntools: "
    agent_path.write_text(declaration + "[read_file, list_directory]\n")

    def revoke():
        agent_path.write_text(declaration + "[list_directory]\n")

    requests = install_transport(execution, [("read_flie", {"path": "file.txt"})], revoke)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("revoked-candidate"))
    assert (await runs.get(run.id)).status == "succeeded"
    result = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    feedback = json.loads(result["content"])
    assert feedback["candidates"] == []
    assert "read_file" not in result["content"]
    assert "search_tools" not in result["content"]


async def test_lookup_then_explicit_correction_preserves_completed_sibling_write(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    steps = [
        [("write_file", {"path": "created.txt", "content": "created once"}), ("read_flie", {})],
        [("search_tools", {"query": "read_file"})],
        [("search_tools", {"query": "read_file", "include_schema": True})],
        [("read_file", {"path": "file.txt"})],
    ]

    def handle(request):
        requests.append(json.loads(request.content))
        index = len(requests) - 1
        content = tool_stream(steps[index]) if index < len(steps) else chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    credentials = driver.factory_builder(driver.policy.authorize).credentials
    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("tool-lookup"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(requests) == 5
    assert (tmp_path / "project/created.txt").read_text() == "created once"
    results = [item for item in requests[-1]["messages"] if item["role"] == "tool"]
    assert len(results) == 5
    summary = json.loads(results[2]["content"])
    assert summary["matches"][0]["name"] == "read_file"
    assert "parameters" not in summary["matches"][0]
    schema = json.loads(results[3]["content"])
    assert len(schema["matches"]) == 1
    assert "path" in schema["matches"][0]["parameters"]["properties"]
    assert "copy content" in results[4]["content"]
    assert "search_tools" not in {tool["function"]["name"] for tool in requests[-1]["tools"]}
    saved = [item for item in await messages(runs, session) if item["role"] == "tool"]
    assert len(saved) == 5


def feedback_source(monkeypatch, names, *, advertised=None, allowed=None):
    from zeekagent.adapters.engines.langgraph.agent.internal.tools import tool_feedback

    snapshot = ToolPermissionSnapshot()
    monkeypatch.setattr(tool_feedback, "current_permissions", AsyncMock(return_value=snapshot))
    executor = AsyncMock(side_effect=AssertionError("Lookup must not invoke a tool."))
    tools = [
        create_runtime_tool(
            name=name,
            description="Inspect a diagnostic entry.",
            args_schema={"type": "object", "properties": {"path": {"type": "string"}}},
            coroutine=executor,
        )
        for name in names
    ]
    owner = tool_feedback.ObservedModelCall(
        attempt_id="help",
        tool_names=tuple(names if advertised is None else advertised),
        output=AIMessage(content="", tool_calls=[{"name": "unknown", "args": {}, "id": "call"}]),
    )
    return SimpleNamespace(
        tools=tools,
        observer=SimpleNamespace(calls={"owner": owner}),
        resolver=None,
        run=SimpleNamespace(id="run", session_id="session"),
        agent_policy=SimpleNamespace(
            current_limit=AsyncMock(
                return_value=AgentToolLimit(
                    permission="full", allowed_tools=list(names if allowed is None else allowed)
                )
            )
        ),
        frozen=ToolPermissionSnapshot(),
        files=object(),
        mcp_bindings={},
        mcp=None,
        check_generation=AsyncMock(),
    ), executor


async def test_large_catalog_returns_at_most_three_names_and_no_schema(monkeypatch):
    names = [f"inspect_record_{index}" for index in range(1000)]
    source, executor = feedback_source(monkeypatch, names)
    with pytest.raises(ServiceError) as captured:
        await ToolFeedback(source).reject("inspect_recor_999", "call")
    feedback = json.loads(captured.value.message)
    assert 1 <= len(feedback["candidates"]) <= 3
    assert "inspect_record_999" in feedback["candidates"]
    assert len(captured.value.message) < 700
    assert "properties" not in captured.value.message
    executor.assert_not_awaited()


async def test_lookup_cannot_reveal_other_stages_or_revoked_tools(monkeypatch):
    names = ["inspect_current", "inspect_hidden", "inspect_revoked"]
    source, executor = feedback_source(
        monkeypatch,
        names,
        advertised=["inspect_current", "inspect_revoked"],
        allowed=["inspect_current", "inspect_hidden"],
    )
    feedback = ToolFeedback(source)
    found = await feedback.search("call", SearchToolsInput(query="inspect"))
    assert [item["name"] for item in found["matches"]] == ["inspect_current"]
    for name in ("inspect_hidden", "inspect_revoked"):
        result = await feedback.search("call", SearchToolsInput(query=name, include_schema=True))
        assert result["matches"] == []
    assert (await feedback.search("missing-owner", SearchToolsInput(query="inspect")))[
        "matches"
    ] == []
    executor.assert_not_awaited()


async def test_unrelated_unknown_name_has_no_guess_and_keyword_lookup_is_bounded(monkeypatch):
    names = [f"inspect_record_{index}" for index in range(10)]
    source, executor = feedback_source(monkeypatch, names)
    feedback = ToolFeedback(source)
    with pytest.raises(ServiceError) as captured:
        await feedback.reject("zzzz", "call")
    assert json.loads(captured.value.message)["candidates"] == []
    result = await feedback.search("call", SearchToolsInput(query="diagnostic", limit=5))
    assert len(result["matches"]) == 5
    assert result["has_more"] is True
    assert all("parameters" not in match for match in result["matches"])
    executor.assert_not_awaited()


@pytest.mark.parametrize("action", ["browser_upload", "browser_corrupt_saved_json"])
async def test_browser_scenario_lookup_offers_one_unambiguous_download(monkeypatch, action):
    source, executor = feedback_source(monkeypatch, ["run_browser"])
    result = await ToolFeedback(source).search(
        "call", SearchToolsInput(query=f"run_browser.{action}", include_schema=True)
    )
    step = result["matches"][0]["parameters"]["properties"]["download_step"]
    numeric, selector = step["oneOf"]
    assert numeric["type"] == "integer" and numeric["minimum"] == 0
    assert selector["const"] == "only"
    executor.assert_not_awaited()


async def test_browser_action_schema_lookup_needs_no_page_or_browser_process(monkeypatch):
    source, executor = feedback_source(monkeypatch, ["run_browser", "read_file"])
    feedback = ToolFeedback(source)
    result = await feedback.search(
        "call", SearchToolsInput(query="run_browser.browser_press_key", include_schema=True)
    )
    assert len(result["matches"]) == 1
    action = result["matches"][0]
    assert action["name"] == "browser_press_key"
    assert action["parent_tool"] == "run_browser"
    assert action["parameters"]["required"] == ["key"]
    assert action["parameters"]["properties"]["key"]["type"] == "string"
    assert "calls" in result["message"]
    assert "browser_click" not in json.dumps(result)
    executor.assert_not_awaited()


@pytest.mark.parametrize("lookup_allowed", [True, False])
async def test_standalone_browser_action_feedback_keeps_execution_explicit(
    monkeypatch, lookup_allowed
):
    names = ["run_browser", *(["search_tools"] if lookup_allowed else [])]
    source, executor = feedback_source(monkeypatch, names)
    with pytest.raises(ServiceError) as captured:
        await ToolFeedback(source).reject("browser_press_key", "call")
    feedback = json.loads(captured.value.message)
    assert feedback["executed"] is False
    assert "not standalone tools" in feedback["message"]
    assert ("run_browser.browser_press_key" in feedback["message"]) is lookup_allowed
    executor.assert_not_awaited()


@pytest.mark.parametrize("advertised,allowed", [([], ["run_browser"]), (["run_browser"], [])])
async def test_browser_action_lookup_cannot_reveal_an_unavailable_parent(
    monkeypatch, advertised, allowed
):
    source, executor = feedback_source(
        monkeypatch, ["run_browser"], advertised=advertised, allowed=allowed
    )
    result = await ToolFeedback(source).search(
        "call", SearchToolsInput(query="run_browser.browser_press_key", include_schema=True)
    )
    assert result["matches"] == []
    executor.assert_not_awaited()


@pytest.mark.parametrize("level", ["workspace_readonly", "workspace_full"])
async def test_live_workspace_restriction_removes_write_suggestions_without_a_workspace(
    monkeypatch, level
):
    from zeekagent.adapters.engines.langgraph.agent.internal.tools import tool_feedback

    source, executor = feedback_source(monkeypatch, ["write_file", "read_file"])
    source.files = None
    tool_feedback.current_permissions.return_value.session.automatic_level = level
    with pytest.raises(ServiceError) as captured:
        await ToolFeedback(source).reject("write_flie", "call")
    assert json.loads(captured.value.message)["candidates"] == []
    result = await ToolFeedback(source).search("call", SearchToolsInput(query="write"))
    assert result["matches"] == []
    executor.assert_not_awaited()


@pytest.mark.parametrize(
    "change", [None, "disabled", "unapproved", "catalog", "server", "target", "missing"]
)
async def test_mcp_lookup_checks_current_catalog_without_connecting_or_executing(
    monkeypatch, change
):
    name = "mcp_tool_inspect"
    source, executor = feedback_source(monkeypatch, [name])
    frozen = McpTool(
        id=name,
        server_id="server",
        name="inspect",
        qualified_name="mcp:server/inspect",
        description="Inspect a record.",
        input_schema={"type": "object"},
        enabled=True,
        catalog_approved=True,
        catalog_digest="sha256:" + "1" * 64,
        created_at=utc_now(),
        updated_at=utc_now(),
    )
    current = frozen.model_copy(deep=True)
    server = SimpleNamespace(id="server", enabled=True, connection={"target": "frozen"})
    source.mcp_bindings = {name: SimpleNamespace(tool=frozen, server=server)}
    live_server = SimpleNamespace(enabled=change != "server", connection=server.connection)
    if change == "disabled":
        current.enabled = False
    elif change == "unapproved":
        current.catalog_approved = False
    elif change == "catalog":
        current.catalog_digest = "sha256:" + "2" * 64
    elif change == "target":
        live_server.connection = {"target": "changed"}
    connection = SimpleNamespace(
        scalars=AsyncMock(
            return_value=([] if change == "missing" else [current.model_dump(mode="json")])
        )
    )

    @asynccontextmanager
    async def connect():
        yield connection

    source.journal = SimpleNamespace(
        database=SimpleNamespace(engine=SimpleNamespace(connect=connect))
    )
    manager = SimpleNamespace(
        servers=SimpleNamespace(get=AsyncMock(return_value=live_server)), create=AsyncMock()
    )
    source.mcp = SimpleNamespace(manager=manager, authorize=AsyncMock())
    result = await ToolFeedback(source).search(
        "call", SearchToolsInput(query=name, include_schema=True)
    )
    assert len(result["matches"]) == (1 if change is None else 0)
    executor.assert_not_awaited()
    manager.create.assert_not_awaited()
    source.mcp.authorize.assert_not_awaited()
