"""Use the actual MCP adapter to verify owned connection reuse and cancellation."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from typing import Any, TypedDict

import pytest
from fastmcp import Context, FastMCP
from fastmcp.client import Client
from fastmcp.client.group import ClientGroup
from fastmcp.client.transports import StdioTransport
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from mcp.types import ElicitRequest, ElicitRequestFormParams, InputRequiredResult

from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_session import McpSession


async def test_owned_adapter_handles_calls_from_distinct_tasks_without_reopening():
    entered, exited = [], []

    @asynccontextmanager
    async def lifetime(server):
        entered.append(True)
        try:
            yield {}
        finally:
            exited.append(True)

    server = FastMCP("Owned connection", lifespan=lifetime)

    @server.tool
    def add(left: int, right: int) -> dict[str, int]:
        """Add two integers."""
        return {"sum": left + right}

    session = McpSession(server)
    async with session:
        catalog = session.catalog()
        assert catalog[0]["name"] == "add"
        assert set(catalog[0]["input_schema"]["required"]) == {"left", "right"}
        assert catalog[0]["output_schema"]["type"] == "object"
        results = await asyncio.gather(
            *[
                asyncio.create_task(
                    session.invoke("add", {"left": value, "right": 2}, f"call_{value}")
                )
                for value in range(3)
            ]
        )
        assert all(result.status == "success" for result in results)
        assert '"sum":4' in str(results[2].content).replace(" ", "")
        assert len(entered) == 1 and exited == []
    assert len(exited) == 1
    with pytest.raises(ServiceError) as closed:
        await session.invoke("add", {"left": 1, "right": 2}, "closed")
    assert closed.value.status_code == 409
    assert len(entered) == 1


async def test_cancelling_an_active_call_does_not_dispatch_a_replacement():
    server = FastMCP("Cancellable connection")
    entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls = []

    @server.tool
    async def work() -> str:
        """Perform one cancellable operation."""
        calls.append("work")
        entered.set()
        try:
            await release.wait()
            return "done"
        finally:
            finished.set()

    @server.tool
    def ping() -> str:
        """Return a liveness reply."""
        return "ready"

    async with McpSession(server) as session:
        task = asyncio.create_task(session.invoke("work", {}, "work"))
        await asyncio.wait_for(entered.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 5)
        await asyncio.wait_for(finished.wait(), 5)
        result = await session.invoke("ping", {}, "after-cancel")
        assert result.status == "success" and "ready" in str(result.content)
        assert calls == ["work"]


async def test_catalog_limit_rejects_connection_before_any_tool_execution():
    server = FastMCP("Bounded catalog")
    calls = []

    @server.tool
    def first() -> str:
        """First operation."""
        calls.append("first")
        return "first"

    @server.tool
    def second() -> str:
        """Second operation."""
        calls.append("second")
        return "second"

    with pytest.raises(ServiceError) as rejected:
        async with McpSession(server, max_tools=1):
            pytest.fail("Oversized catalogs cannot become ready.")
    assert rejected.value.status_code == 413 and calls == []


async def test_owned_adapter_preserves_native_graph_elicitation_and_resume_context():
    server = FastMCP("Native elicitation")

    @server.tool
    async def choose_label(ctx: Context) -> Any:
        """Ask for a label without performing external effects."""
        if not ctx.input_responses:
            return InputRequiredResult(
                inputRequests={
                    "label": ElicitRequest(
                        params=ElicitRequestFormParams(
                            message="Select the label.",
                            requestedSchema={
                                "type": "object",
                                "properties": {"value": {"type": "string"}},
                                "required": ["value"],
                            },
                        )
                    )
                }
            )
        answer = ctx.input_responses["label"]
        return answer.content["value"] if answer.action == "accept" else "declined"

    class State(TypedDict):
        result: str

    async with McpSession(server) as session:

        async def invoke(state: State) -> State:
            result = await session.invoke("choose_label", {}, "choice")
            return {"result": str(result.content)}

        builder = StateGraph(State)
        builder.add_node("invoke", invoke)
        builder.add_edge(START, "invoke")
        builder.add_edge("invoke", END)
        graph = builder.compile(checkpointer=InMemorySaver())
        config = {"configurable": {"thread_id": "elicitation"}}
        waiting = await graph.ainvoke({"result": ""}, config)
        assert "__interrupt__" in waiting, waiting
        payload = waiting["__interrupt__"][0].value
        assert payload["type"] == "mcp_elicitation"
        question = payload["requests"][0]
        assert question["message"] == "Select the label."
        completed = await graph.ainvoke(
            Command(
                resume={
                    "responses": {
                        question["key"]: {"action": "accept", "content": {"value": "amber"}},
                    }
                }
            ),
            config,
        )
        assert "amber" in completed["result"] and not completed.get("__interrupt__")


async def test_closing_cancels_active_call_and_rejects_queued_work_without_dispatch():
    server = FastMCP("Close owned calls")
    entered, released = asyncio.Event(), asyncio.Event()
    calls = []

    @server.tool
    async def wait(value: int) -> str:
        """Wait until cancelled."""
        calls.append(value)
        entered.set()
        await released.wait()
        return "done"

    session = McpSession(server)
    await session.start()
    active = asyncio.create_task(session.invoke("wait", {"value": 1}, "active"))
    await asyncio.wait_for(entered.wait(), 5)
    queued = asyncio.create_task(session.invoke("wait", {"value": 2}, "queued"))
    await asyncio.sleep(0)
    await asyncio.wait_for(session.close(), 5)
    results = await asyncio.gather(active, queued, return_exceptions=True)
    assert isinstance(results[0], asyncio.CancelledError)
    assert isinstance(results[1], ServiceError)
    assert calls == [1]


async def test_closing_during_connection_setup_releases_all_waiters():
    entered, release = asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def lifespan(server):
        entered.set()
        await release.wait()
        yield {}

    session = McpSession(FastMCP("Connecting cancellation", lifespan=lifespan))
    starters = [asyncio.create_task(session.start()) for _ in range(2)]
    await asyncio.wait_for(entered.wait(), 5)
    await asyncio.wait_for(session.close(), 5)
    results = await asyncio.wait_for(asyncio.gather(*starters, return_exceptions=True), 5)
    assert all(isinstance(result, ServiceError) for result in results)


async def test_closing_owned_stdio_releases_the_server_process_even_with_transport_keep_alive(
    tmp_path,
):
    script = tmp_path / "server.py"
    script.write_text('''from fastmcp import FastMCP
server = FastMCP("Owned stdio lifecycle")
counter = 0
@server.tool
def increment() -> dict[str, int]:
    """Increment process-local state."""
    global counter
    counter += 1
    return {"counter": counter}
server.run(transport="stdio", show_banner=False)
''')
    transport = StdioTransport(
        sys.executable, [str(script)], keep_alive=True, log_file=tmp_path / "server.log"
    )
    try:
        values = []
        for index in range(2):
            async with McpSession(transport) as session:
                result = await session.invoke("increment", {}, f"call_{index}")
                text = next(
                    block["text"]
                    for block in result.content
                    if isinstance(block, dict) and block["type"] == "text"
                )
                values.append(json.loads(text)["counter"])
        assert values == [1, 1]
    finally:
        await transport.close()


def test_aggregate_clients_require_independent_owned_sessions():
    group = ClientGroup({"first": Client(FastMCP("first"))})
    with pytest.raises(ValueError, match="one owned MCP session per server"):
        McpSession(group)


async def test_invalid_string_target_fails_start_instead_of_leaving_a_pending_waiter():
    session = McpSession("not-a-url.py")
    try:
        with pytest.raises(ValueError):
            await asyncio.wait_for(session.start(), 1)
    finally:
        await session.close()
