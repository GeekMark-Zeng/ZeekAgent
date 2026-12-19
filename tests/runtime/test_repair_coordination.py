"""Repair coordination pauses stalled models without replaying completed tool effects."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool, ToolException
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import Field

from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.engines.langgraph.verification.repair import RepairRunner
from zeekagent.adapters.engines.langgraph.verification.verification_graph import VerificationState
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.runs import RunConfiguration


class ObservedModel(FakeMessagesListChatModel):
    calls: list = Field(default_factory=list)
    max_calls: int = 8

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.calls.append(list(messages))
        if len(self.calls) > self.max_calls:
            raise AssertionError("Repair requested another model call instead of pausing.")
        return super()._generate(messages, *args, **kwargs)


def tool_call(name, identifier):
    return AIMessage(content="", tool_calls=[{"name": name, "args": {}, "id": identifier}])


def runner_graph(model, coordinator, tools, *, harness=None):
    middleware = AgentMiddleware()
    middleware.tools = tools
    parent = SimpleNamespace(
        configuration=RunConfiguration(
            model_ref=None,
            execution_mode="isolated",
            workspace_id="workspace",
            context_epoch=1,
            limits={},
            harness=harness,
        ),
        journal=SimpleNamespace(database=None),
        run=SimpleNamespace(id="repair-run", generation=1),
    )
    runner = RepairRunner(parent, model, [middleware], coordinator)

    async def repair(state):
        return {"messages": await runner(state)}

    builder = StateGraph(VerificationState)
    builder.add_node("repair", repair)
    builder.add_edge(START, "repair")
    builder.add_edge("repair", END)
    return builder.compile(checkpointer=InMemorySaver())


@pytest.fixture
def questions(monkeypatch):
    recorded = []

    async def request(self, run_id, generation, prompt, schema, reason, *, request_key):
        recorded.append({"prompt": prompt, "schema": schema, "key": request_key})
        return "coordination-guidance"

    monkeypatch.setattr(RunInputService, "request_question", request)
    return recorded


def task_coordinator():
    task = {"task_id": "developer-task", "revision": 3, "status": "blocked"}

    async def status():
        return {"complete": task["status"] == "accepted", "tasks": [dict(task)]}

    return task, SimpleNamespace(
        completion_status=status,
        barrier=AsyncMock(),
        repository=SimpleNamespace(
            events=AsyncMock(return_value={"cursor": 0, "events": []}), development_id="development"
        ),
    )


async def test_sim_repair_keeps_the_barrier_without_fetching_developer_mail():
    task, coordinator = task_coordinator()
    task["status"] = "accepted"
    model = ObservedModel(responses=[AIMessage(content="Fixed and retested.")])
    graph = runner_graph(model, coordinator, [], harness=HarnessPolicy.select("sim", {}, {}, ()))
    await graph.ainvoke(
        {"messages": [HumanMessage(content="Repair the implementation.")], "reports": {}},
        {"configurable": {"thread_id": "single-agent-repair"}},
    )
    coordinator.repository.events.assert_not_awaited()
    coordinator.barrier.assert_awaited_once()


async def test_async_repair_wait_parks_without_polling_and_acceptance_resumes_checkpoint(questions):
    task, coordinator = task_coordinator()
    task["status"] = "running"
    coordinator.repository = SimpleNamespace(
        events=AsyncMock(return_value={"cursor": 0, "events": []}), development_id="development"
    )
    model = ObservedModel(responses=[AIMessage(content="Independent repair is finished.")])
    graph = runner_graph(model, coordinator, [])
    config = {"configurable": {"thread_id": "async-repair"}}
    paused = await graph.ainvoke(
        {"messages": [HumanMessage(content="Repair the existing assignment")], "reports": {}},
        config,
    )
    assert paused["__interrupt__"][0].value["kind"] == "agent_tasks_wait"
    assert len(model.calls) == 1
    assert not questions
    task["status"] = "accepted"
    completed = await graph.ainvoke(
        Command(resume={paused["__interrupt__"][0].id: {"task_events_available": True}}), config
    )
    assert not completed.get("__interrupt__")
    assert len(model.calls) == 1
    coordinator.barrier.assert_awaited_once()


async def test_repair_stall_waits_for_guidance_and_resumes_without_replaying_a_write(questions):
    task, coordinator = task_coordinator()
    effects = []

    async def write_file():
        """Apply a scoped repair once."""
        effects.append("saved repair")
        return "Repair saved."

    async def reply_agent_task():
        """Accept the previously repaired task."""
        task.update(status="accepted", revision=4)
        return "Task accepted."

    model = ObservedModel(
        responses=[tool_call("write_file", "repair-write"), *[AIMessage(content="Done.")] * 8],
        max_calls=7,
    )
    graph = runner_graph(
        model,
        coordinator,
        [StructuredTool.from_function(coroutine=tool) for tool in (write_file, reply_agent_task)],
    )
    config = {"configurable": {"thread_id": "repair-stall"}}
    paused = await graph.ainvoke(
        {"messages": [HumanMessage(content="Repair the demonstrated defect.")], "reports": {}},
        config,
    )
    assert paused["__interrupt__"]
    assert len(model.calls) == 5
    assert "Change the coordination strategy" in str(model.calls[-1])
    assert effects == ["saved repair"]
    assert task["status"] == "blocked"
    coordinator.barrier.assert_not_awaited()
    assert questions[0]["schema"]["x-zeek-decision"] == "implementation_stalled"

    before_resume = len(model.calls)
    model.responses = [
        tool_call("reply_agent_task", "accept-repair"),
        AIMessage(content="Finished."),
    ]
    model.i = 0
    completed = await graph.ainvoke(
        Command(resume={paused["__interrupt__"][0].id: "Accept the already checked task."}), config
    )
    assert not completed.get("__interrupt__")
    assert len(model.calls) == before_resume + 2
    assert "Accept the already checked task" in str(model.calls[before_resume])
    assert effects == ["saved repair"]
    assert task["status"] == "accepted"
    coordinator.barrier.assert_awaited_once()
    assert {question["key"] for question in questions} == {questions[0]["key"]}


async def test_repair_can_wait_for_a_slow_task_without_a_false_stall(questions):
    task, coordinator = task_coordinator()
    task["status"] = "running"
    waits = []

    async def wait_agent_tasks():
        """Wait for new durable task events."""
        waits.append("waited")
        return "No new events."

    model = ObservedModel(
        responses=[tool_call("wait_agent_tasks", "wait-0"), AIMessage(content="Done.")]
    )
    graph = runner_graph(
        model, coordinator, [StructuredTool.from_function(coroutine=wait_agent_tasks)]
    )
    config = {"configurable": {"thread_id": "slow-repair"}}
    paused = await graph.ainvoke(
        {"messages": [HumanMessage(content="Wait for the repaired task.")], "reports": {}},
        config,
    )
    assert paused["__interrupt__"][0].value["kind"] == "agent_tasks_wait"
    assert waits == ["waited"] and len(model.calls) == 2
    assert not questions
    task.update(status="accepted", revision=4)
    completed = await graph.ainvoke(
        Command(resume={paused["__interrupt__"][0].id: {"task_events_available": True}}), config
    )
    assert not completed.get("__interrupt__")
    assert waits == ["waited"] and len(model.calls) == 2
    coordinator.barrier.assert_awaited_once()


async def test_repair_zero_timeout_polling_parks_until_task_events(questions):
    task, coordinator = task_coordinator()
    task["status"] = "running"
    polls = []

    async def wait_agent_tasks(timeout_seconds: float = 30):
        """Return the current task events without waiting when timeout is zero."""
        polls.append(timeout_seconds)
        return "No new events."

    model = ObservedModel(
        responses=[
            message
            for index in range(5)
            for message in (
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "wait_agent_tasks",
                            "args": {"timeout_seconds": 0},
                            "id": f"poll-{index}",
                        }
                    ],
                ),
                AIMessage(content="Done."),
            )
        ],
    )
    graph = runner_graph(
        model, coordinator, [StructuredTool.from_function(coroutine=wait_agent_tasks)]
    )
    paused = await graph.ainvoke(
        {"messages": [HumanMessage(content="Coordinate the pending task.")], "reports": {}},
        {"configurable": {"thread_id": "zero-timeout-repair"}},
    )
    assert paused["__interrupt__"]
    assert polls == [0]
    assert len(model.calls) == 2
    assert not questions
    assert task["status"] == "running"
    coordinator.barrier.assert_not_awaited()


@pytest.mark.parametrize("failed", [True, False])
async def test_repair_repeated_errors_or_unchanged_observations_pause_coordination(
    questions, failed
):
    task, coordinator = task_coordinator()

    async def get_agent_tasks():
        """Inspect the unchanged task record."""
        if failed:
            raise ToolException("Task is still blocked.")
        return "Task developer-task remains blocked at revision 3."

    model = ObservedModel(
        responses=[
            message
            for index in range(4)
            for message in (
                tool_call("get_agent_tasks", f"observe-{index}"),
                AIMessage(content="Done."),
            )
        ],
    )
    tool = StructuredTool.from_function(coroutine=get_agent_tasks, handle_tool_error=True)
    graph = runner_graph(model, coordinator, [tool])
    paused = await graph.ainvoke(
        {"messages": [HumanMessage(content="Resolve the pending task.")], "reports": {}},
        {"configurable": {"thread_id": "unchanged-repair"}},
    )
    assert paused["__interrupt__"]
    assert len(model.calls) == (6 if failed else 8)
    assert len(questions) == 1
    assert task["status"] == "blocked"
    coordinator.barrier.assert_not_awaited()


async def test_repair_task_revision_progress_allows_continued_coordination(questions):
    task, coordinator = task_coordinator()
    rounds = []

    async def progressing():
        rounds.append("progress")
        task["revision"] += 1
        if len(rounds) == 4:
            task["status"] = "accepted"
        return {"complete": task["status"] == "accepted", "tasks": [dict(task)]}

    coordinator.completion_status = progressing
    model = ObservedModel(responses=[AIMessage(content="Done.")])
    graph = runner_graph(model, coordinator, [])
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="Coordinate the progressing task.")], "reports": {}},
        {"configurable": {"thread_id": "progressing-repair"}},
    )
    assert not result.get("__interrupt__")
    assert len(rounds) == 4
    assert not questions
    coordinator.barrier.assert_awaited_once()


async def test_each_verification_repair_round_has_a_distinct_guidance_checkpoint(questions):
    _, coordinator = task_coordinator()
    model = ObservedModel(responses=[AIMessage(content="Done.")])
    graph = runner_graph(model, coordinator, [])
    for round_number in (0, 1):
        paused = await graph.ainvoke(
            {
                "messages": [HumanMessage(content="Resolve the remaining repair tasks.")],
                "reports": {},
                "repairs": round_number,
                "stabilization": 0,
            },
            {"configurable": {"thread_id": f"repair-round-{round_number}"}},
        )
        assert paused["__interrupt__"]
    assert len(questions) == 2
    assert questions[0]["key"] != questions[1]["key"]
    coordinator.barrier.assert_not_awaited()


async def test_repair_repeated_reads_within_an_agent_turn_use_the_progress_checkpoint(questions):
    _, coordinator = task_coordinator()

    async def read_file():
        """Read unchanged implementation evidence."""
        return "Unchanged implementation."

    model = ObservedModel(
        responses=[tool_call("read_file", f"read-{index}") for index in range(14)],
        max_calls=14,
    )
    graph = runner_graph(model, coordinator, [StructuredTool.from_function(coroutine=read_file)])
    paused = await graph.ainvoke(
        {"messages": [HumanMessage(content="Repair the implementation.")], "reports": {}},
        {"configurable": {"thread_id": "repair-read-loop"}},
    )
    assert paused["__interrupt__"]
    assert len(model.calls) == 12
    assert questions[0]["schema"]["x-zeek-decision"] == "implementation_stalled"
    assert "same tool calls" in questions[0]["prompt"]
    coordinator.barrier.assert_not_awaited()
