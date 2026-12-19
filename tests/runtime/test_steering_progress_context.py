"""New guidance is interpreted relative to retained execution progress."""

import json

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering
from tests.runtime.test_steering_understanding import understanding
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.domain.runs import PhaseSummary, RunInputCreate, TurnCreate


async def test_presentation_guidance_receives_completed_execution_and_distinct_new_input(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    original = "Inspect the implementation and explain its limitations."
    latest = "Only shorten the final explanation. All requirements remain unchanged."
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": original}]}),
        "original-review",
    )
    active = await runs.claim("review-in-progress")
    await driver.journal.phase(
        active.id, active.generation, PhaseSummary(phase="execute", status="completed")
    )
    await driver.journal.phase(
        active.id, active.generation, PhaseSummary(phase="verify", status="started")
    )
    current = await runs.get(active.id)
    await RunInputService(runs.database).submit(
        active.id,
        RunInputCreate(
            kind="steer",
            expected_generation=active.generation,
            input={"content_blocks": [{"type": "text", "text": latest}]},
        ),
        current.version,
        "shorter-report",
    )
    interpretations = 0
    observed = []

    async def respond(payload):
        nonlocal interpretations
        if "Classify the user's current goal" in json.dumps(payload["messages"]):
            interpretations += 1
            observed.append(payload)
            value = with_steering(payload, decision("question"))
            value["steering"] = understanding(
                reply="The implementation review is retained; "
                "I will shorten its final explanation.",
                change="response_only",
                objective=original,
                acceptance_criteria=["Explain the retained findings and limitations."],
                superseded_decisions=[],
            )
            return json_stream(value)
        return chat_stream()

    transport(execution, respond)
    await driver.execute(active)
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert interpretations == 1
    prompt = next(
        message["content"]
        for message in observed[0]["messages"]
        if message["role"] == "system" and '"execution_progress"' in message["content"]
    )
    context = json.loads(prompt.split("current assignments (data):\n", 1)[1])
    phases = context["execution_progress"]["phases"]
    assert any(phase["phase"] == "execute" and phase["status"] == "completed" for phase in phases)
    assert any(phase["phase"] == "verify" and phase["status"] == "started" for phase in phases)
    users = [
        str(message["content"]) for message in observed[0]["messages"] if message["role"] == "user"
    ]
    assert any("Previously admitted USER request" in text and original in text for text in users)
    assert any("New pending USER guidance" in text and latest in text for text in users)
