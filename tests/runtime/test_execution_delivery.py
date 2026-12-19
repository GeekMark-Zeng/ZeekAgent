"""A completed delivery identifies its answer and immutable, coalesced workspace files."""

import json

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import document_decision, json_stream
from tests.runtime.test_verification_graph import document_report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from tests.runtime.test_workflow_delivery import reply, text_history, transport
from zeekagent.adapters.engines.langgraph.agent.internal.application.delivery_line_stats import (
    enrich_run,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest


async def test_delivery_receipt_identifies_the_saved_answer_and_net_file_changes(
    execution, tmp_path
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the guide."}],
    )
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        calls += 1
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(document_report(dependencies=["guide.md"]))
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "First draft."})])
        if calls == 2:
            return tool_stream(
                [
                    (
                        "edit_file",
                        {
                            "path": "guide.md",
                            "expected_digest": content_digest(b"First draft."),
                            "edits": [{"old_text": "First draft.", "new_text": "Final draft."}],
                        },
                    )
                ]
            )
        return reply("The scoped guide is ready.")

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    response = next(
        phase
        for phase in reversed(run.phases)
        if phase.phase == "response" and phase.status == "completed"
    )
    delivery = response.details.get("delivery")
    assert delivery is not None
    page = await HistoryService(execution[0].database).list_messages(
        session, role="assistant", limit=100, cursor=None, snapshot_cursor=None
    )
    answer = next(
        message for message in page.items if message["id"] == delivery["final_message_id"]
    )
    assert answer["status"] == "completed"
    assert [block["text"] for block in answer["content_blocks"] if block["type"] == "text"] == [
        "The scoped guide is ready."
    ]
    assert len(delivery["files"]) == 1
    changed = delivery["files"][0]
    assert changed["path"] == "guide.md"
    assert changed["kind"] == "add"
    assert changed["before_artifact_id"] is None
    assert changed["after_artifact_id"]
    assert (changed["added_lines"], changed["deleted_lines"]) == (1, 0)
    assert calls == 6
    assert (await text_history(execution, session)).count("The scoped guide is ready.") == 1
    legacy = run.model_copy(deep=True)
    old_files = next(
        phase.details["delivery"]["files"]
        for phase in legacy.phases
        if phase.phase == "response" and phase.status == "completed"
    )
    del old_files[0]["added_lines"]
    del old_files[0]["deleted_lines"]
    (tmp_path / "project" / "guide.md").write_text("Later\nindependent\nwork\n")
    enriched = await enrich_run(
        ArtifactService(execution[0].database, execution[0].settings), legacy
    )
    historical = next(
        phase.details["delivery"]["files"][0]
        for phase in enriched.phases
        if phase.phase == "response" and phase.status == "completed"
    )
    assert (historical["added_lines"], historical["deleted_lines"]) == (1, 0)
    assert "added_lines" not in old_files[0]
    assert enriched.version == legacy.version


@pytest.mark.parametrize("envelope", ["xml", "dsml"])
async def test_final_protocol_reply_is_corrected_without_repeating_a_completed_write(
    execution, tmp_path, envelope
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the guide."}],
    )
    final_calls = 0
    implementation_calls = 0

    async def respond(payload):
        nonlocal final_calls, implementation_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(document_report(dependencies=["guide.md"]))
        if "Produce the final response concisely" in json.dumps(payload["messages"]):
            final_calls += 1
            if final_calls == 1:
                arguments = (
                    '{"name":"write_file","arguments":'
                    '{"path":"unexpected.txt","content":"Do not execute"}}'
                )
                return reply(
                    "<tool_call>" + arguments + "</tool_call>"
                    if envelope == "xml"
                    else '<\uff5cDSML\uff5c calls> <\uff5cDSML\uff5c invoke name="write_file">'
                    + arguments
                    + "</\uff5cDSML\uff5c invoke> </\uff5cDSML\uff5c calls>"
                )
            return reply("The guide is saved and its check passed.")
        implementation_calls += 1
        if implementation_calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Ready."})])
        return reply("The guide is ready for review.")

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    verified = next(phase for phase in run.phases if phase.phase == "verify")
    assert verified.details["reports"]["review"]["report"]["status"] == "passed"
    assert final_calls == 2
    assert implementation_calls == 2
    assert (tmp_path / "project" / "guide.md").read_text() == "Ready."
    assert not (tmp_path / "project" / "unexpected.txt").exists()
    delivery = next(
        phase.details["delivery"]
        for phase in reversed(run.phases)
        if phase.phase == "response" and phase.status == "completed"
    )
    messages = await HistoryService(execution[0].database).list_messages(
        session, role="assistant", limit=100, cursor=None, snapshot_cursor=None
    )
    final = next(item for item in messages.items if item["id"] == delivery["final_message_id"])
    assert [block["text"] for block in final["content_blocks"] if block["type"] == "text"] == [
        "The guide is saved and its check passed."
    ]
    assert len(delivery["files"]) == 1
    assert run.checkpoint_sync == "confirmed"
