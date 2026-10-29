"""Steering scope evidence must be grounded before a structured decision is accepted."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import json_stream, with_steering
from tests.runtime.test_task_constraints import scope_decision
from zeekagent.domain.runs import RunInputCreate, TurnCreate
from zeekagent.modules.execution.internal.application.run_inputs import RunInputService
from zeekagent.modules.storage.internal.persistence.task_constraints import read_scope, scope_id


@pytest.mark.parametrize("corrected", [True, False])
async def test_joined_scope_evidence_is_repaired_or_stopped_before_execution(
    execution, tmp_path, corrected
):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    original = "Inspect the game. Do not modify files."
    guidance = "Reply in three short bullets. Keep the files unchanged."
    scope_calls = 0
    execution_calls = 0

    async def respond(payload):
        nonlocal scope_calls, execution_calls
        contents = json.dumps(payload.get("messages", []))
        if "Classify the user's current goal" in contents:
            scope_calls += 1
            return json_stream(
                with_steering(
                    payload,
                    scope_decision(
                        evidence="Keep the files unchanged."
                        if corrected and scope_calls > 1
                        else original + " / " + guidance,
                    ),
                )
            )
        execution_calls += 1
        if execution_calls == 1:
            return tool_stream([("write_file", {"path": "forbidden.txt", "content": "bad"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": original}]}),
        "evidence-task",
    )
    active = await runs.claim("scope-test")
    await RunInputService(runs.database).submit(
        active.id,
        RunInputCreate(
            kind="steer",
            expected_generation=active.generation,
            input={"content_blocks": [{"type": "text", "text": guidance}]},
        ),
        active.version,
        "guidance",
    )
    await driver.execute(active)
    run = await runs.get(accepted.body["run_id"])
    assert run.status == ("succeeded" if corrected else "failed")
    assert scope_calls == (2 if corrected else 3)
    assert not (root / "forbidden.txt").exists()
    if not corrected:
        assert execution_calls == 0
    async with runs.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(run))
    assert scope is not None
    assert scope.pending is not corrected
    assert not scope.permits("forbidden.txt", "create")
