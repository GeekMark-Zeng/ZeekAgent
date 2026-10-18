"""A pending scope question keeps one identity across safe execution handoffs."""

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_task_constraints import (
    is_scope_request,
    scope_decision,
)
from zeekagent.application.mode_handoffs import ModeSwitchService
from zeekagent.application.run_collections import RunCollectionService
from zeekagent.domain.mode_handoffs import RunModeSwitch
from zeekagent.domain.runs import RunInputCreate, TurnCreate


async def test_pending_scope_question_transfers_without_a_second_question(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    calls = 0

    async def respond(payload):
        nonlocal calls
        if is_scope_request(payload):
            calls += 1
            if calls == 1:
                return json_stream(
                    scope_decision("clarify", question="Which directory may change?")
                )
            return json_stream(
                scope_decision(
                    evidence="Only modify file.txt.",
                    allow=[{"kind": "file", "path": "file.txt", "operations": ["write"]}],
                )
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Only change the frontend."}]}
        ),
        "scope-question",
    )
    await driver.execute(await runs.claim("question"))
    source = await runs.get(accepted.body["run_id"])
    assert source.status == "waiting_input"
    collection = RunCollectionService(runs.database)
    before = await collection.page(
        source.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    switch = ModeSwitchService(runs, driver.connections.saver, driver)
    await switch.request(
        source.id,
        RunModeSwitch(
            expected_version=source.version,
            expected_generation=source.generation,
            target_mode="deepbuild",
        ),
        source.version,
        "switch-scope",
    )
    await switch.advance(source.id)
    transferred = await switch.get(source.id)
    assert transferred.status == "completed"
    target = await runs.get(transferred.target_run_id)
    assert target.status == "waiting_input"
    after = await collection.page(
        target.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    assert [item["id"] for item in after.items if item["status"] == "pending"] == [
        before.items[0]["id"]
    ]
    assert calls == 1
    await driver.inputs.submit(
        target.id,
        RunInputCreate(
            kind="answer",
            question_id=before.items[0]["id"],
            expected_generation=target.generation,
            input={"content_blocks": [{"type": "text", "text": "Only modify file.txt."}]},
        ),
        target.version,
        "scope-answer",
    )
    await switch.advance(source.id)
    await driver.execute(await runs.claim("target"))
    assert (await runs.get(target.id)).status == "succeeded"
    final = await collection.page(
        target.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    assert [(item["id"], item["status"]) for item in final.items] == [
        (before.items[0]["id"], "answered")
    ]
