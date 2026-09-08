"""Use the actual MCP adapter to verify owned connection reuse and cancellation."""

import asyncio
from contextlib import asynccontextmanager
from typing import Any, TypedDict

import pytest
from fastmcp import Context, FastMCP
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from mcp.types import ElicitRequest, ElicitRequestFormParams, InputRequiredResult

from zeekagent.domain.errors import ServiceError
from zeekagent.integrations.mcp_session import McpSession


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
