"""Delivery is a workflow decision, not an execution model's terminal prose."""

import json

import pytest
from langchain_core.messages import AIMessage

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, document_decision, json_stream
from tests.runtime.test_replays import create_replay, replay_service
from tests.runtime.test_run_continuation import continuation
from tests.runtime.test_verification_graph import document_report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.history import HistoryService


def reply(text):
    return chat_stream().replace('"Hello"', json.dumps(text))


def workflow_view(payload):
    for message in payload["messages"]:
        if message["role"] != "system":
            continue
        content = message["content"]
        parts = (
            [content] if isinstance(content, str) else [item.get("text", "") for item in content]
        )
        for part in parts:
            if "Authoritative workflow state" in part:
                return json.JSONDecoder().raw_decode(part.partition("\n")[2])[0]
    raise AssertionError("The request has no authoritative workflow state.")


async def text_history(execution, session):
    page = await HistoryService(execution[0].database).list_messages(
        session, role="assistant", limit=100, cursor=None, snapshot_cursor=None
    )
    return [
        block["text"]
        for message in page.items
        for block in message["content_blocks"]
        if block["type"] == "text"
    ]


async def test_implementation_cannot_publish_delivery_before_independent_verification(
    execution, tmp_path
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the change."}],
    )
    calls = 0
    premature = "Everything is complete; no more work remains."
    visible_during_verification = []

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "New guide."})])
        if calls == 2:
            return reply(premature)
        if schema_name(payload) == "VerificationReport":
            visible_during_verification.extend(await text_history(execution, session))
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(document_report(dependencies=["guide.md"]))
        return reply("The delivery is verified; the guide is ready.")

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert calls == 5
    assert premature not in visible_during_verification
    public = await text_history(execution, session)
    assert premature not in public
    assert public.count("The delivery is verified; the guide is ready.") == 1
    assert (tmp_path / "project" / "guide.md").read_text() == "New guide."
    audit = await ContextService(execution[0].database).history(session)
    assert any(
        item.code == "workflow_handoff"
        and AIMessage.model_validate(item.details["native_message"]).text == premature
        for context in audit.items
        for item in context.diagnostics
    )


async def test_no_applicable_check_commits_the_original_reply_without_another_model_call(
    execution, tmp_path
):
    session = await configure(execution, tmp_path)
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        calls += 1
        return reply("No changes or commands are needed.")

    transport(execution, respond)
    accepted = await accept(execution[0], session)
    await execution[1].execute(await execution[0].claim("plain-conversation"))
    run = await execution[0].get(accepted.id)
    assert run.status == "succeeded", run.reason
    assert calls == 1
    assert len(execution[3]) == 1
    assert (await text_history(execution, session)).count("No changes or commands are needed.") == 1


async def test_main_and_final_calls_receive_their_actual_workflow_stage(execution, tmp_path):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the change."}],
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
        stage = workflow_view(payload)
        if calls == 1:
            assert stage["stage"] == "implementation"
            assert stage["delivery_allowed"] is False
            return tool_stream([("write_file", {"path": "guide.md", "content": "New guide."})])
        if calls == 2:
            assert stage["stage"] == "implementation"
            return reply("The changed guide is ready for review.")
        assert stage["stage"] == "delivery"
        assert stage["delivery_allowed"] is True
        assert stage["verification_status"] == "completed"
        return reply("The guide passed verification.")

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert calls == 5


async def test_tool_accompanying_progress_is_published_once_with_its_actual_tool(
    execution, tmp_path
):
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "python",
                "stage": "review",
                "instructions": "Review Python.",
                "paths": ["*.py"],
            }
        ],
    )
    calls = 0
    progress = "I will save the scoped guide before checking its result."

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        calls += 1
        if calls == 1:
            stream = tool_stream([("write_file", {"path": "guide.md", "content": "New guide."})])
            first, _, tail = stream.partition("\n\n")
            event = json.loads(first.removeprefix("data: "))
            event["choices"][0]["delta"]["content"] = progress
            return "data: " + json.dumps(event) + "\n\n" + tail
        return reply("The scoped guide is saved; no configured check applies.")

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    public = await text_history(execution, session)
    assert public.count(progress) == 1
    assert public.count("The scoped guide is saved; no configured check applies.") == 1
    assert calls == 2
    assert (tmp_path / "project" / "guide.md").read_text() == "New guide."


@pytest.mark.parametrize("after_commit", [False, True], ids=["before-commit", "after-commit"])
async def test_checkpoint_resume_does_not_regenerate_or_duplicate_the_saved_reply(
    execution, tmp_path, monkeypatch, after_commit
):
    from zeekagent.adapters.engines.langgraph import (
        agent_execution as agent_execution,
    )

    session = await configure(execution, tmp_path, checks=[])
    original = agent_execution.publish_saved_reply
    committed = False
    calls = 0

    async def crash_after_commit(state, run, observer):
        nonlocal committed
        if committed or after_commit:
            await original(state, run, observer)
        if not committed:
            committed = True
            raise RuntimeError("Simulated shutdown around reply commit, before the checkpoint.")

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        calls += 1
        return reply("The requested explanation is ready.")

    monkeypatch.setattr(agent_execution, "publish_saved_reply", crash_after_commit)
    transport(execution, respond)
    stopped = await start(execution, session)
    assert stopped.status == "failed"
    assert calls == 1
    runs, driver, *_ = execution
    service = RunContinuationService(runs, driver.connections.saver)
    await service.resume(stopped.id, continuation(stopped), stopped.version, "commit-recovery")
    await driver.execute(await runs.claim("resume-commit"))
    resumed = await runs.get(stopped.id)
    assert resumed.status == "succeeded", resumed.reason
    assert calls == 1
    replies = await text_history(execution, session)
    assert replies.count("The requested explanation is ready.") == 1
    receipt = next(
        phase.details["delivery"]
        for phase in resumed.phases
        if phase.phase == "response" and phase.status == "completed"
    )
    history = await HistoryService(runs.database).list_messages(
        session, role="assistant", limit=100, cursor=None, snapshot_cursor=None
    )
    assert any(
        message["id"] == receipt["final_message_id"]
        and any(
            block["text"] == "The requested explanation is ready."
            for block in message["content_blocks"]
            if block["type"] == "text"
        )
        for message in history.items
    )


async def test_explicit_replay_at_delivery_rechecks_without_repeating_the_source_write(
    execution, tmp_path
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the changed guide."}],
    )
    calls = 0
    writes = 0
    reviewer_payloads = []
    (tmp_path / "project" / "neighbor.txt").write_text("UNRELATED_REPLAY_SECRET")

    async def respond(payload):
        nonlocal calls, writes
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        calls += 1
        if calls == 1:
            writes += 1
            return tool_stream([("write_file", {"path": "guide.md", "content": "New guide."})])
        if schema_name(payload) == "VerificationReport":
            reviewer_payloads.append(payload)
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream(
                    [
                        ("read_file", {"path": "guide.md"}),
                        ("read_file", {"path": "neighbor.txt"}),
                    ]
                )
            return json_stream(document_report(dependencies=["guide.md"]))
        return reply("The current guide and its recorded evidence are ready.")

    transport(execution, respond)
    source = await start(execution, session)
    assert source.status == "succeeded", source.reason
    service = replay_service(execution)
    page = await service.checkpoints.page(session)
    point = None
    for item in page.items:
        if item.source_run_id != source.id:
            continue
        saved = await service.checkpoints.owned(source, item.checkpoint_ref)
        if saved.checkpoint["channel_values"].get("zeek_workflow_stage") == "delivery":
            point = item
            break
    assert point is not None
    replayed = await create_replay(service, source, point, "replay-delivery")
    await execution[1].execute(await execution[0].claim("replay-delivery"))
    final = await execution[0].get(replayed.id)
    assert final.status == "succeeded", [
        (phase.phase, phase.status, phase.details.get("reports")) for phase in final.phases
    ]
    assert writes == 1
    assert (await execution[0].get(source.id)) == source
    assert (tmp_path / "project" / "guide.md").read_text() == "New guide."
    assert any(phase.phase == "verify" and phase.status == "completed" for phase in final.phases)
    reviewed = json.dumps(reviewer_payloads)
    assert "UNRELATED_REPLAY_SECRET" not in reviewed
    assert "outside this task's admitted read scope" in reviewed
