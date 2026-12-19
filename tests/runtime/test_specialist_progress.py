"""Specialist loops report durable blockers to their coordinator without questioning the user."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.agent.internal.planning.implementation_progress import (
    ImplementationProgressMiddleware,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.memory_context import (
    MemoryContextMiddleware,
)


def observations(count=12, start=0, include_user=True):
    messages = [HumanMessage(content="Implement the assigned file.")] if include_user else []
    for index in range(start, start + count):
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[{"id": str(index), "name": "read_file", "args": {"path": "a"}}],
                ),
                ToolMessage(content="unchanged", tool_call_id=str(index)),
            ]
        )
    return messages


async def test_compression_cannot_disable_progress_checks_after_acknowledging_a_long_history():
    blocked = AsyncMock(return_value="Inspect the exact failing behavior.")
    middleware = ImplementationProgressMiddleware(
        SimpleNamespace(), SimpleNamespace(id="run", generation=1), report_blocker=blocked
    )
    original = observations(200)
    update = await middleware.abefore_model({"messages": original}, SimpleNamespace())
    assert update["zeek_progress_acknowledged_at"] == 200
    blocked.reset_mock()
    reduced = [
        HumanMessage(
            content="Earlier implementation history and constraints.",
            additional_kwargs={"zeek_summary_artifact": "summary-saved"},
        ),
        *original[-4:],
    ]
    state = {**update, "messages": reduced}
    rebased = await middleware.abefore_model(state, SimpleNamespace())
    blocked.assert_not_awaited()
    state = {
        **state,
        **rebased,
        "messages": [*reduced, *observations(start=200, include_user=False)],
    }
    resumed = await middleware.abefore_model(state, SimpleNamespace())
    blocked.assert_awaited_once()
    assert resumed["zeek_progress_acknowledged_at"] == 212


async def test_new_mail_guidance_is_consumed_before_stalled_specialist_is_interrupted_again():
    from langgraph.graph.message import add_messages

    blocked = AsyncMock(return_value="Inspect the exact behavior.")
    middleware = ImplementationProgressMiddleware(
        SimpleNamespace(), SimpleNamespace(id="run", generation=1), report_blocker=blocked
    )
    mail = HumanMessage(
        id="task-guidance-one",
        content="Inspect the accepted dependency first.",
        additional_kwargs={
            "zeek_runtime_context": "task_mail",
            "zeek_task_message_kind": "guidance",
        },
    )
    messages = add_messages(observations(), [mail])
    update = await middleware.abefore_model({"messages": messages}, SimpleNamespace())
    blocked.assert_not_awaited()
    messages = add_messages(messages, observations(start=12, include_user=False))
    # Retrying an already checkpointed mailbox delivery replaces the same message in place.
    messages = add_messages(messages, [mail])
    await middleware.abefore_model({**update, "messages": messages}, SimpleNamespace())
    blocked.assert_awaited_once()


async def test_specialist_repeated_observations_report_to_coordinator():
    inputs = SimpleNamespace(request_question=AsyncMock())
    blocked = AsyncMock()
    middleware = ImplementationProgressMiddleware(
        inputs, SimpleNamespace(id="run", generation=1), report_blocker=blocked
    )
    update = await middleware.abefore_model({"messages": observations()}, SimpleNamespace())
    assert blocked.await_count == 1
    assert "unchanged" in blocked.call_args.args[0]
    assert update["zeek_progress_acknowledged_at"] == 12
    inputs.request_question.assert_not_called()


async def test_specialist_progress_checkpoint_resumes_with_coordinator_guidance():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.runtime import Runtime
    from langgraph.types import Command, interrupt

    from zeekagent.adapters.engines.langgraph.agent.internal.planning import implementation_progress

    async def block(notice):
        return interrupt({"kind": "agent_task_blocked", "message": notice})

    middleware = ImplementationProgressMiddleware(
        SimpleNamespace(), SimpleNamespace(id="run", generation=1), report_blocker=block
    )

    async def check(state):
        return await middleware.abefore_model(state, Runtime())

    builder = StateGraph(implementation_progress.ImplementationProgressState)
    builder.add_node("progress", check)
    builder.add_edge(START, "progress")
    builder.add_edge("progress", END)
    graph = builder.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "specialist"}}
    paused = await graph.ainvoke({"messages": observations()}, config)
    assert paused["__interrupt__"][0].value["kind"] == "agent_task_blocked"
    resumed = await graph.ainvoke(Command(resume="Inspect the accepted dependency."), config)
    assert resumed["zeek_progress_acknowledged_at"] == 12
    assert "Inspect the accepted dependency." in resumed["zeek_progress_notice"]
    assert "__interrupt__" not in resumed


async def test_coordinator_event_does_not_reset_repeated_read_detection():
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import implementation_progress

    messages = []
    for index in range(6):
        messages.extend(
            [
                HumanMessage(
                    content="Another task has updated.",
                    additional_kwargs={"zeek_runtime_context": "task_event"},
                ),
                AIMessage(
                    content="",
                    tool_calls=[{"id": str(index), "name": "read_file", "args": {"path": "a"}}],
                ),
                ToolMessage(content="unchanged", tool_call_id=str(index)),
            ]
        )
    assert implementation_progress.repeated_observations(messages) == (6, 6)


async def test_specialist_memory_query_uses_its_assignment_without_parent_history():
    middleware = MemoryContextMiddleware(
        SimpleNamespace(),
        "parent-run",
        SimpleNamespace(memory={}),
        100000,
        1,
        retrieval_query="Implement keyboard input; preserve the agreed input interface.",
        history=SimpleNamespace(),
    )
    assert await middleware.query() == (
        "Implement keyboard input; preserve the agreed input interface."
    )
