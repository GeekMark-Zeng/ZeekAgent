"""Only implementation modes remain; planning text uses the normal conversation."""

import json
from pathlib import Path

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.builtin.agents import definitions
from zeekagent.domain.commands import ARGUMENTS
from zeekagent.domain.runs import TurnCreate
from zeekagent.modules.execution.internal.security.permissions import ActionFacts, PermissionPolicy


def test_catalog_has_no_plan_mode_or_planner_specialist():
    agents = definitions()
    assert {name for name, agent in agents.items() if agent.type == "main"} == {
        "zeekagent",
    }
    assert not {"plan", "planner"}.intersection(agents)
    assert "plan" not in ARGUMENTS
    assert all(
        not {"plan", "planner"}.intersection(agent.delegation.template_refs)
        for agent in agents.values()
    )


def test_dot_plan_files_have_no_implicit_write_permission(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("write_file", "file_write", (Path(".plan/task.md"),)),
        workspace=tmp_path,
        automatic="workspace_readonly",
    )
    assert decision.disposition == "ask"


async def test_discussion_request_returns_directly_without_a_planning_stage(execution, tmp_path):
    runs, driver, _, requests, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    document["settings"]["pipeline"] = {"intent": "always"}
    path.write_text(json.dumps(document))

    async def respond(payload):
        if len(requests) == 1:
            return json_stream(
                {
                    **decision("question", "moderate"),
                    "estimated_files": 0,
                    "needs_verification": False,
                    "reason": "The user requested discussion without implementation.",
                    "task_constraint": {
                        "action": "restrict",
                        "evidence": "do not implement it",
                        "write_scope": {"allow": [], "deny": []},
                        "release_ids": [],
                        "question": "",
                    },
                }
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [
                    {"type": "text", "text": "Discuss a design first; do not implement it."}
                ]
            }
        ),
        "discussion",
    )
    await driver.execute(await runs.claim("discussion"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded"
    assert not any(phase.phase == "plan" for phase in run.phases)
    assert len(requests) == 2
