"""A saved effect is not described as unexecuted when its tool checkpoint is incomplete."""

from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_checkpoint_handoff import (
    discard_pending_dispatch,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.resources import ContentBlock


class ReceiptState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    zeek_invocation_id: str


async def test_successful_effect_receipt_survives_a_pending_tool_checkpoint(execution, tmp_path):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    source = await runs.claim("source")
    invocation = await driver.journal.begin_invocation(source.id, source.generation, "source")
    attempt = await driver.journal.begin_attempt(invocation.id, "model", kind="model")
    args = {"path": "value.txt", "content": "one effect"}
    async with runs.database.transaction() as transaction:
        await HistoryService(runs.database).record_message(
            transaction,
            session,
            "assistant",
            [
                ContentBlock(
                    type="tool_call", tool_call_id="write-call", tool_name="write_file", data=args
                )
            ],
            turn_id=source.turn_id,
            invocation_id=invocation.id,
            attempt_id=attempt.id,
        )
    operation = await driver.processes.operations.register(
        f"{invocation.id}:{attempt.id}:write-call",
        {"tool": "write_file", "arguments": args},
        {"path": "value.txt"},
        ExecutionContext(mode="trusted_local"),
        run_id=source.id,
        generation=source.generation,
        invocation_id=invocation.id,
    )
    executions = []

    async def write(state):
        lease = await driver.processes.operations.record_start(operation.id, operation.version)
        (tmp_path / "value.txt").write_text("one effect")
        executions.append(operation.id)
        await driver.processes.operations.record_result(
            lease, "succeeded", {"digest": "saved-result"}
        )
        interrupt({"before_tool_result_checkpoint": True})
        return {}

    builder = StateGraph(ReceiptState)
    builder.add_node("tools", write)
    builder.add_edge(START, "tools")
    builder.add_edge("tools", END)
    graph = builder.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "agent-task:original"}}
    await graph.ainvoke(
        {
            "messages": [
                AIMessage(
                    content="",
                    tool_calls=[{"id": "write-call", "name": "write_file", "args": args}],
                )
            ],
            "zeek_invocation_id": invocation.id,
        },
        config,
    )
    saved = await graph.aget_state(config)
    await discard_pending_dispatch(
        graph,
        config,
        saved,
        "replacement",
        database=runs.database,
        source_invocation_id=invocation.id,
    )
    refreshed = await graph.aget_state(config)
    (receipt,) = [
        message for message in refreshed.values["messages"] if isinstance(message, ToolMessage)
    ]
    assert receipt.status == "success"
    assert operation.id in receipt.content and "saved-result" in receipt.content
    assert "Not executed" not in receipt.content
    assert executions == [operation.id]
