"""Workflow nodes consume frozen skill content while respecting live disablement."""

from pathlib import Path

import pytest
from langgraph.graph import END, START, StateGraph

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_workflow_agents import ResultState, prepare
from zeekagent.adapters.engines.langgraph.execution.internal.application.workflow_skills import (
    freeze_skill,
)
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.engines.runtime.execution.internal.application.skills import SkillService
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.skills import SkillCreate, SkillPatch


@pytest.mark.parametrize("disabled", [False, True])
async def test_native_workflow_reads_frozen_skill_assets_and_honors_disable(execution, disabled):
    runs, driver, *_ = execution
    skills = SkillService(runs.database, driver.settings, driver.settings.user_home)
    created = await skills.create(
        SkillCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "example",
                    "description": "Workflow evidence.",
                    "body": "ORIGINAL INSTRUCTIONS",
                },
            }
        ),
        "workflow-skill",
    )
    path = Path(created.body["source"]["path"])
    asset = path.parent / "asset.txt"
    asset.write_text("ORIGINAL ASSET", encoding="utf-8")
    skill = await skills.get(created.body["id"])
    frozen = await freeze_skill(
        skill, ArtifactService(runs.database, driver.settings), driver.settings
    )
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "workflow-asset-reader",
                    "type": "sub",
                    "description": "Read the workflow's frozen skill assets.",
                    "system_prompt": "Use only the frozen skill evidence supplied to the node.",
                    "permission": "workspace_readonly",
                    "tools": ["use_skill", "read_file"],
                    "skills": ["example"],
                },
            }
        ),
        "workflow-agent",
    )
    asset.write_text("NEW ASSET", encoding="utf-8")
    await skills.change(
        skill.id,
        SkillPatch(definition=skill.definition.model_copy(update={"body": "NEW INSTRUCTIONS"})),
        skill.version,
    )
    if disabled:
        current = await skills.get(skill.id)
        await skills.change(skill.id, SkillPatch(enabled=False), current.version)
    run, config, agent, node, runner, _ = await prepare(
        execution, tools=["use_skill", "read_file"], agent_name="workflow-asset-reader"
    )
    observed = []

    async def respond(payload):
        observed.append(payload)
        replies = [item for item in payload["messages"] if item["role"] == "tool"]
        if not replies:
            return tool_stream([("use_skill", {"name": "example"})])
        if len(replies) == 1:
            return tool_stream([("read_file", {"path": f"skill://{skill.id}/asset.txt"})])
        return json_stream({"output": {"text": "Finished workflow node"}})

    transport(execution, respond)

    async def execute(state):
        return {
            "result": await runner.execute_node(
                node,
                agent,
                config.model_binding,
                [],
                {"topic": "READ SKILL"},
                "frozen-skill-node",
                skills=[frozen],
            )
        }

    graph = (
        StateGraph(ResultState)
        .add_node("agent", execute)
        .add_edge(START, "agent")
        .add_edge("agent", END)
        .compile(checkpointer=driver.connections.saver)
    )
    result = await graph.ainvoke({}, {"configurable": {"thread_id": run.thread_id}})
    assert result["result"] == {"text": "Finished workflow node"}
    actual = str(observed[-1]["messages"])
    assert "NEW ASSET" not in actual and "NEW INSTRUCTIONS" not in actual
    if disabled:
        assert "ORIGINAL ASSET" not in actual and "ORIGINAL INSTRUCTIONS" not in actual
        assert "unambiguous available skill" in actual
    else:
        assert "ORIGINAL ASSET" in actual and "ORIGINAL INSTRUCTIONS" in actual
