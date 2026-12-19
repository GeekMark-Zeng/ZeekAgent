"""Main execution repairs malformed tools without ending or repeating settled work."""

import json

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import messages, tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.domain.runs import RunInputCreate


def invalid_read(identifier):
    return (
        tool_stream([("read_file", {})])
        .replace('"arguments": "{}"', '"arguments": ' + json.dumps('{"path":"delivered.txt",}'))
        .replace("call_0", identifier)
    )


async def test_main_repairs_pending_call_then_resumes_user_answer_without_repeating_write(
    execution, tmp_path
):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    business = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        business.append(payload)
        if len(business) == 1:
            return tool_stream([("write_file", {"path": "delivered.txt", "content": "kept"})])
        if len(business) == 2:
            return invalid_read("broken-read")
        if len(business) == 3:
            assert [tool["function"]["name"] for tool in payload["tools"]] == ["read_file"]
            assert "not executed" in json.dumps(payload["messages"])
            return tool_stream([("read_file", {"path": "delivered.txt"})]).replace(
                "call_0", "corrected-read"
            )
        if len(business) == 4:
            return tool_stream([("ask_user", {"prompt": "Keep the delivered version?"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("before-answer"))
    paused = await runs.get(accepted.id)
    assert paused.status == "waiting_input"
    assert len(business) == 4
    assert (root / "delivered.txt").read_text() == "kept"
    assert len(await effect_rows(runs, accepted.id)) == 1
    history = await messages(runs, session)
    feedback = [
        block
        for item in history
        for block in item["content_blocks"]
        if block["type"] == "tool_result" and block.get("tool_call_id") == "broken-read"
    ]
    assert len(feedback) == 1
    assert feedback[0]["data"]["native_invalid_tool_call"] is True
    assert "not executed" in feedback[0]["text"]
    questions = await RunCollectionService(runs.database).page(
        accepted.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    (question,) = questions.items
    (root / "delivered.txt").write_text("user update while waiting")
    await RunInputService(runs.database).submit(
        accepted.id,
        RunInputCreate(
            kind="answer",
            question_id=question["id"],
            expected_generation=paused.generation,
            input={"content_blocks": [{"type": "text", "text": "Keep the current version."}]},
        ),
        paused.version,
        "answer",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(accepted.id)
    await driver.execute(await runs.claim("after-answer"))
    final = await runs.get(accepted.id)
    assert final.status == "succeeded" and final.generation == paused.generation
    assert (root / "delivered.txt").read_text() == "user update while waiting"
    assert len(await effect_rows(runs, accepted.id)) == 1 and len(business) == 5


async def test_main_argument_repair_exhaustion_preserves_progress_and_specific_reason(
    execution, tmp_path
):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    business = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        business.append(payload)
        if len(business) == 1:
            return tool_stream([("write_file", {"path": "delivered.txt", "content": "kept"})])
        return invalid_read("broken-" + str(len(business)))

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("bounded-recovery"))
    current = await runs.get(accepted.id)
    assert current.status == "failed"
    assert len(business) == 4
    assert (root / "delivered.txt").read_text() == "kept"
    assert len(await effect_rows(runs, accepted.id)) == 1
    attempts = await ExecutionReads(runs.database).page(
        current.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    errors = [item["error"] for item in attempts.items if item.get("error")]
    failure = next(item for item in errors if item["code"] == "model_tool_arguments_invalid")
    assert failure["details"]["tools_executed"] is False
    assert failure["details"]["recovery"] == "resume_same_task"
