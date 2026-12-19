"""A new node must not observe a sibling's unpublished live implementation."""

import asyncio

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import schema_name
from tests.runtime.test_workflow_agents import prepare
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_scope import (
    ModelCallScope,
)
from zeekagent.adapters.engines.langgraph.workflows.workflow_agents import WorkflowAgentRunner
from zeekagent.adapters.storage.internal.persistence.execution_repository import get_invocation
from zeekagent.domain.task_constraints import WriteScope


async def test_node_inputs_exclude_active_sibling_bytes_but_include_completed_outputs(
    execution, tmp_path
):
    session = await workspace_session(execution, tmp_path / "project")
    run, config, agent, node, writer, _ = await prepare(
        (*execution[:2], session, *execution[3:]),
        agent_name="zeekagent",
        tools=["read_file", "write_file", "start_agent_task"],
    )
    node = node.model_copy(
        update={
            "write_scope": WriteScope.model_validate(
                {
                    "allow": [
                        {"kind": "file", "path": "sibling.txt", "operations": ["create", "write"]}
                    ],
                    "deny": [],
                }
            )
        }
    )
    reader_node = node.model_copy(update={"tools": ["read_file"], "write_scope": None})
    execution[1].capacity = asyncio.Semaphore(2)
    written, release = asyncio.Event(), asyncio.Event()
    observations = {}
    writing = False

    async def respond(payload):
        nonlocal writing
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        if "WRITER_INPUT" in str(payload["messages"]):
            if not writing:
                writing = True
                return tool_stream(
                    [
                        (
                            "write_file",
                            {"path": "sibling.txt", "content": "UNVERIFIED_SIBLING_BYTES"},
                        )
                    ]
                )
            written.set()
            await release.wait()
            return json_stream({"output": {"text": "Writer settled."}})
        results = [item for item in payload["messages"] if item["role"] == "tool"]
        if not results:
            return tool_stream([("read_file", {"path": "sibling.txt"})])
        label = "before" if "BEFORE_INPUT" in str(payload["messages"]) else "after"
        observations[label] = str(results)
        return json_stream({"output": {"text": "Observed the admitted input."}})

    transport(execution, respond)
    work = asyncio.create_task(
        writer.execute_node(
            node,
            agent,
            config.model_binding,
            [],
            {"topic": "WRITER_INPUT"},
            "writer",
        )
    )

    async def read(label):
        reader = WorkflowAgentRunner(
            execution[1],
            writer.parent,
            ModelCallScope(),
            writer.authorize_workflow,
            asyncio.Semaphore(2),
            node.output_schema,
        )
        return await reader.execute_node(
            reader_node,
            agent,
            config.model_binding,
            [],
            {"topic": label},
            label,
        )

    try:
        await asyncio.wait_for(written.wait(), 20)
        await asyncio.wait_for(read("BEFORE_INPUT"), 20)
    finally:
        release.set()
        await asyncio.wait_for(work, 20)
    await asyncio.wait_for(read("AFTER_INPUT"), 20)
    assert "UNVERIFIED_SIBLING_BYTES" not in observations["before"]
    assert "UNVERIFIED_SIBLING_BYTES" in observations["after"]
    async with execution[0].database.engine.connect() as connection:
        before_replay = await get_invocation(connection, writer.parent.observer.invocation_id)
    replay = await writer.execute_node(
        node, agent, config.model_binding, [], {"topic": "WRITER_INPUT"}, "writer"
    )
    async with execution[0].database.engine.connect() as connection:
        after_replay = await get_invocation(connection, writer.parent.observer.invocation_id)
    assert replay == {"text": "Writer settled."}
    assert after_replay.output_snapshot_id == before_replay.output_snapshot_id
    assert after_replay.version == before_replay.version
