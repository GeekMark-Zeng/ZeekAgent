"""Planning stages preserve the selected mode in the actual model requests."""

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_skills import system_text
from zeekagent.domain.runs import TurnCreate


@pytest.mark.parametrize("mode", ["build", "plan"])
async def test_planning_stage_describes_the_frozen_run_mode(execution, tmp_path, mode):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", mode=mode)

    async def respond(payload):
        if mode == "build" and len(requests) == 1:
            return json_stream(decision(complexity="complex"))
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement this task."}]}),
        "build-planning",
    )
    await driver.execute(await runs.claim("build-planning"))

    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    planner = system_text(requests[1 if mode == "build" else 0])
    if mode == "build":
        assert "You are in Build mode" in planner
        assert "You are in Plan mode" not in planner
        assert "Wait for an explicit switch to Build" not in planner
    else:
        assert "You are in Plan mode" in planner
        assert "Wait for an explicit switch to Build" in planner
    assert "do not implement changes in this stage" in planner
