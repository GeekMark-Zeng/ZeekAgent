"""Workflow nodes share the complete kernel and cannot publish before real verification."""

import asyncio

import pytest
from langgraph.graph import END, START, StateGraph

from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name
from tests.runtime.test_workflow_agents import ResultState, prepare
from zeekagent.domain.task_constraints import WriteScope


@pytest.mark.parametrize("delegation_visible", [True, False])
async def test_workflow_write_is_verified_before_structured_delivery_and_replay(
    execution, tmp_path, delegation_visible
):
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "review",
                "stage": "review",
                "instructions": "Read guide.md and verify it contains the requested result.",
            }
        ],
    )
    workspace_execution = (*execution[:2], session, *execution[3:])
    run, config, agent, node, runner, _ = await prepare(
        workspace_execution,
        tools=[
            "read_file",
            "write_file",
            "run_validation",
            "read_artifact",
            "start_agent_task",
            "get_agent_tasks",
            "wait_agent_tasks",
            "reply_agent_task",
        ],
        agent_name="zeekagent",
    )
    runner.capacity = runner.child_capacity = asyncio.Semaphore(1)
    if not delegation_visible:
        node = node.model_copy(
            update={
                "tools": [
                    name
                    for name in node.tools
                    if name
                    not in {
                        "start_agent_task",
                        "get_agent_tasks",
                        "wait_agent_tasks",
                        "reply_agent_task",
                    }
                ]
            }
        )
    node = node.model_copy(
        update={
            "write_scope": WriteScope.model_validate(
                {
                    "allow": [
                        {"kind": "file", "path": "guide.md", "operations": ["create", "write"]}
                    ],
                    "deny": [],
                }
            )
        }
    )
    calls = []

    async def respond(payload):
        name = schema_name(payload)
        if name == "IntentDecision":
            return json_stream(decision())
        visible = {tool["function"]["name"] for tool in payload.get("tools", [])}
        if not delegation_visible:
            assert "start_agent_task" not in visible
        if name == "VerificationReport":
            assert not visible.intersection({"start_agent_task", "write_file", "edit_file"})
        calls.append(name)
        if len(calls) == 1:
            return tool_stream(
                [
                    ("read_file", {"path": "file.txt"}),
                    ("write_file", {"path": "guide.md", "content": "Verified result."}),
                ]
            )
        if name == "VerificationReport":
            if not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream(
                    [("read_file", {"path": "guide.md"}), ("read_file", {"path": "file.txt"})]
                )
            assert "copy content" in str(payload["messages"])
            assert "outside this task's admitted read scope" not in str(payload["messages"])
            return json_stream(report(dependencies=["guide.md", "file.txt"]))
        return json_stream({"output": {"text": "Verified result"}})

    transport(execution, respond)

    async def execute(state):
        return {
            "result": await runner.execute_node(
                node,
                agent,
                config.model_binding,
                [],
                {"topic": "Create guide.md"},
                "full-node",
            )
        }

    graph = (
        StateGraph(ResultState)
        .add_node("agent", execute)
        .add_edge(START, "agent")
        .add_edge("agent", END)
        .compile(checkpointer=execution[1].connections.saver)
    )
    result = await asyncio.wait_for(
        graph.ainvoke({}, {"configurable": {"thread_id": run.thread_id}}),
        40,
    )
    assert result.get("result") == {"text": "Verified result"}, result
    assert (tmp_path / "project" / "guide.md").read_text() == "Verified result."
    assert "VerificationReport" in calls
    records = await invocation_records(execution[0], run.id)
    checks = [item for item in records if item.get("task_id")]
    assert checks and all(item["status"] == "succeeded" for item in checks)
    owner = next(item for item in records if item["id"] == checks[0]["parent_id"])
    assert any(
        phase["phase"] == "verify" and phase["status"] == "completed" for phase in owner["phases"]
    )
    assert (await execution[0].get(run.id)).phases == []
    count = len(calls)
    repeated = await runner.execute_node(
        node,
        agent,
        config.model_binding,
        [],
        {"topic": "Create guide.md"},
        "full-node",
    )
    assert repeated == {"text": "Verified result"}
    assert len(calls) == count
