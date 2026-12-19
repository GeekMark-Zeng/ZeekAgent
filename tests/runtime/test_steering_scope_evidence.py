"""Steering scope evidence must be grounded before a structured decision is accepted."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import json_stream, with_steering
from tests.runtime.test_task_constraints import scope_decision
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.storage.internal.persistence.task_constraints import read_scope, scope_id
from zeekagent.domain.runs import RunInputCreate, TurnCreate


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


@pytest.mark.parametrize(
    "inputs,evidence,accepted",
    [
        (
            ["Preserve the saved work.", "Deliver the current evidence and stop."],
            "Deliver the current evidence and stop.",
            True,
        ),
        (["Explain current progress."], "Deliver the current evidence and stop.", False),
        (
            ["Deliver the current evidence and stop.", "Continue implementation."],
            "Deliver the current evidence and stop.",
            False,
        ),
        (
            ["Stop new checks.", "Summarize the result."],
            "Stop new checks. / Summarize the result.",
            False,
        ),
        (["Explain current progress."], " ", False),
        (["Explain current progress."], "", True),
        (
            [
                "\u4e0d\u518d\u8c03\u7528\u4efb\u4f55\u5de5\u5177\uff0c\u76f4\u63a5\u7ed9\u51fa\u6700\u7ec8\u7ed3\u679c"
            ],
            "\u4e0d\u518d\u8c03\u7528\u4efb\u4f55\u5de5\u5177\uff0c\u76f4\u63a5\u7ed9\u51fa\u6700\u7ec8\u7ed3\u679c",
            True,
        ),
    ],
    ids=["latest-user", "unrelated", "superseded", "joined", "whitespace", "ordinary", "chinese"],
)
def test_task_ending_evidence_must_be_grounded_in_latest_pending_user_input(
    inputs, evidence, accepted
):
    from pydantic import ValidationError

    from tests.runtime.test_steering_understanding import understanding
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_constraint_format import (
        grounded_scope_schema,
    )

    schema = grounded_scope_schema(inputs, task_ids=[])
    data = {
        **scope_decision(evidence=""),
        "task_constraint": {
            "action": "keep",
            "evidence": "",
            "write_scope": None,
            "release_ids": [],
            "question": "",
        },
        "steering": understanding(finish_evidence=evidence),
    }
    if accepted:
        result = schema.model_validate(data)
        assert result.steering.finish_evidence == evidence
        if not evidence:
            assert "finish_evidence" not in result.model_dump(mode="json")["steering"]
    else:
        with pytest.raises(ValidationError):
            schema.model_validate(data)
