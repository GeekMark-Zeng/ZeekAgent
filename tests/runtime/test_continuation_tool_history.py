"""Question continuation retains malformed tool history without replaying completed effects."""

import json

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.base import empty_checkpoint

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
from zeekagent.adapters.engines.langgraph.continuation import invocation_messages
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import RunInputCreate


async def test_restore_loads_only_the_current_head_of_each_authorized_namespace(
    execution, monkeypatch
):
    _, driver, *_ = execution
    saver = driver.connections.saver
    for namespace in ("", "nested", "moved"):
        config = {"configurable": {"thread_id": "history", "checkpoint_ns": namespace}}
        for step in range(8):
            checkpoint = empty_checkpoint()
            owner = "other" if namespace == "moved" and step == 7 else "ours"
            checkpoint["channel_values"] = {
                "zeek_invocation_id": owner,
                "messages": [AIMessage(content="reply", id=f"{namespace}:{step}")],
            }
            config = await saver.aput(
                config, checkpoint, {"source": "loop", "step": step, "parents": {}}, {}
            )
    loaded = []
    decode = saver.serde.loads_typed

    def counting_decode(payload):
        value = decode(payload)
        if isinstance(value, dict) and "channel_values" in value:
            loaded.append(value["id"])
        return value

    monkeypatch.setattr(saver.serde, "loads_typed", counting_decode)
    result = await invocation_messages(saver, "history", "ours")
    assert set(result) == {":7", "nested:7"}
    assert len(loaded) == 3


async def test_incomplete_streamed_write_arguments_never_reach_the_filesystem(execution, tmp_path):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    sent = False

    async def respond(payload):
        nonlocal sent
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        if not sent:
            sent = True
            unfinished = '{"path":"unapproved.txt","content":"partial"'
            return tool_stream([("write_file", {}), ("read_file", {"path": "file.txt"})]).replace(
                '"arguments": "{}"', '"arguments": ' + json.dumps(unfinished)
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("incomplete-arguments"))
    assert sent and not (root / "unapproved.txt").exists()
    assert not await effect_rows(runs, accepted.id)


@pytest.mark.parametrize("malformed", ['{"path":"file.txt","text":"invalid\nstring"}', "not-json"])
async def test_answer_restores_invalid_tool_calls_without_repeating_file_effects(
    execution, tmp_path, malformed
):
    runs, driver, _, requests, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    business_requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        business_requests.append(payload)
        if len(business_requests) == 1:
            return (
                tool_stream([("edit_file", {}), ("read_file", {"path": "file.txt"})])
                .replace('"arguments": "{}"', '"arguments": ' + json.dumps(malformed))
                .replace("call_0", "invalid_edit")
            )
        if len(business_requests) == 2:
            return tool_stream(
                [("write_file", {"path": "delivered.txt", "content": "completed effect"})]
            ).replace("call_0", "completed_write")
        if len(business_requests) == 3:
            return tool_stream([("ask_user", {"prompt": "Accept the delivered version?"})]).replace(
                "call_0", "delivery_question"
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("before-answer"))
    paused = await runs.get(accepted.id)
    assert paused.status == "waiting_input"
    assert len(business_requests) == 3
    target = root / "delivered.txt"
    assert target.read_text() == "completed effect"
    target.write_text("user edit while waiting")
    assert (root / "file.txt").read_text() == "copy content"
    assert len(await effect_rows(runs, accepted.id)) == 1
    prior = await messages(runs, session)

    page = await RunCollectionService(runs.database).page(
        accepted.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    question = page.items[0]
    await RunInputService(runs.database).submit(
        accepted.id,
        RunInputCreate(
            kind="answer",
            question_id=question["id"],
            expected_generation=paused.generation,
            input={"content_blocks": [{"type": "text", "text": "Finish with this version."}]},
        ),
        paused.version,
        "answer-delivery",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(accepted.id)
    await driver.execute(await runs.claim("after-answer"))
    final = await runs.get(accepted.id)
    assert final.status == "succeeded"
    assert final.generation == paused.generation
    assert target.read_text() == "user edit while waiting"
    assert (root / "file.txt").read_text() == "copy content"
    assert len(await effect_rows(runs, accepted.id)) == 1
    assert len(business_requests) == 4
    assert "Finish with this version." in json.dumps(requests[-1]["messages"])
    history = await messages(runs, session)
    assert {item["id"] for item in prior} <= {item["id"] for item in history}
    invalid = [
        block
        for item in history
        for block in item["content_blocks"]
        if block.get("tool_call_id") == "invalid_edit"
    ]
    assert next(block for block in invalid if block["type"] == "tool_call")["data"] == malformed
    errors = [block for block in invalid if block["type"] == "tool_result"]
    assert len(errors) == 1
    assert errors[0]["data"]["native_invalid_tool_call"] is True
    context = await ContextService(runs.database).get(session_id=session)
    diagnostic = next(
        item for item in context.diagnostics if item.code == "restored_invalid_tool_calls"
    )
    assert diagnostic.details["invalid_tool_call_count"] == 1
    assert malformed not in diagnostic.model_dump_json()
    questions = await RunCollectionService(runs.database).page(
        accepted.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    assert [(item["id"], item["status"]) for item in questions.items] == [
        (question["id"], "answered")
    ]


@pytest.mark.parametrize("corruption", ["nonobject", "missing_name", "duplicate_id"])
async def test_corrupt_tool_history_stops_with_safe_recovery_details(execution, corruption):
    runs, driver, session, requests, *_ = execution

    async def respond(payload):
        return tool_stream([("ask_user", {"prompt": "Finish?"})])

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("before-corruption"))
    current = await runs.get(accepted.id)
    assert current.status == "waiting_input"
    history = await messages(runs, session)
    source = next(item for item in history if item["role"] == "assistant")
    blocks = [ContentBlock.model_validate(block) for block in source["content_blocks"]]
    block = next(block for block in blocks if block.type == "tool_call")
    if corruption == "nonobject":
        block.data = ["private-history-payload"]
    elif corruption == "missing_name":
        block.tool_name = None
    else:
        blocks.append(block.model_copy(update={"block_id": "duplicate-block"}))
    async with runs.database.transaction() as transaction:
        damaged = await HistoryService(runs.database).record_message(
            transaction,
            session,
            "assistant",
            blocks,
            turn_id=source["turn_id"],
            invocation_id=source["invocation_id"],
            attempt_id=source["attempt_id"],
        )
    questions = await RunCollectionService(runs.database).page(
        accepted.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    await RunInputService(runs.database).submit(
        accepted.id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": "Continue."}]},
        ),
        current.version,
        "answer-corrupt-history",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(accepted.id)
    await driver.execute(await runs.claim("corrupt-history"))
    blocked = await runs.get(accepted.id)
    assert blocked.status == "recovery_required"
    assert blocked.checkpoint_ref == current.checkpoint_ref
    assert len(requests) == 1
    attempts = await ExecutionReads(runs.database).page(
        accepted.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    error = next(item["error"] for item in reversed(attempts.items) if item["kind"] == "graph")
    assert error["code"] == "dependency_conflict"
    assert error["details"]["reason"] == "invalid_tool_call_history"
    assert error["details"]["message_id"] == damaged.id
    assert error["details"]["recovery_required"] is True
    assert "retained" in error["message"]
    assert "private-history-payload" not in json.dumps(error)
