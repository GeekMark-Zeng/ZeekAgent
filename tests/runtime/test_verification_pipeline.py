"""Verify real pipeline delegation, file scopes, and decisions through the public run services."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, document_decision, json_stream
from tests.runtime.test_skills import system_text
from tests.runtime.test_verification_graph import document_report, report
from zeekagent.domain.runs import TurnCreate


def schema_name(payload):
    if any(item["function"]["name"] == "ReceiptCitationPatch" for item in payload.get("tools", [])):
        return "ReceiptCitationPatch"
    for message in reversed(payload.get("messages", [])):
        content = message.get("content")
        if isinstance(content, str) and content.startswith(
            "Use the available tools only when needed."
        ):
            return json.loads(content.partition("\n")[2]).get("title")
    return payload.get("response_format", {}).get("json_schema", {}).get("name") or next(
        (
            item["function"]["name"]
            for item in payload.get("tools", [])
            if item["function"]["name"]
            in {"VerificationReport", "ReceiptCitationPatch", "IntentDecision"}
        ),
        None,
    )


async def configure(execution, tmp_path, *, checks=None, max_repairs=None):
    _, _, _, _, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    document["settings"]["pipeline"] = {
        "intent": "off",
        "verification": {
            "enabled": True,
            "checks": checks
            if checks is not None
            else [
                {
                    "name": "tests",
                    "stage": "test",
                    "requires_process": True,
                    "paths": ["*.py", "**/*.py"],
                    "instructions": "Run the affected assertions and cite process evidence.",
                },
                {
                    "name": "review",
                    "stage": "review",
                    "instructions": "Inspect the changed source and cite dependency paths.",
                },
            ],
            **({"max_repairs": max_repairs} if max_repairs is not None else {}),
        },
    }
    path.write_text(json.dumps(document))
    return session


async def start(execution, session, *, verification_strategy=None):
    runs, driver, *_ = execution
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Complete the change."}]},
            **({"verification_strategy": verification_strategy} if verification_strategy else {}),
        ),
        "verification",
    )
    await driver.execute(await runs.claim("verify"))
    return await runs.get(accepted.body["run_id"])


@pytest.mark.parametrize("enabled", [True, False])
async def test_main_agent_is_told_when_the_service_owns_followup_verification(
    execution, tmp_path, enabled
):
    session = await configure(execution, tmp_path)
    document = json.loads(execution[4].read_text())
    document["settings"]["pipeline"]["verification"]["enabled"] = enabled
    execution[4].write_text(json.dumps(document))

    async def respond(payload):
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    payload = next(payload for payload in execution[3] if schema_name(payload) != "IntentDecision")
    prompt = system_text(payload)
    assert ("service schedules the configured verification checks" in prompt) is enabled
    assert ("The work is not a final delivery yet" in prompt) is enabled
    assert "Keep user-facing progress, handoffs, repairs and final replies" in prompt
    assert ("conversational progress update" in prompt) is enabled
    content = next(
        message["content"] for message in payload["messages"] if message["role"] == "system"
    )
    tail = content[-1]["text"] if isinstance(content, list) else content
    assert "Reply contract for this model call" in tail
    assert "Chinese request for English source code still needs Chinese replies" in tail
    assert ("This call is an intermediate execution stage" in tail) is enabled
    assert ("After submitting complete primary verification evidence" in tail) is enabled
    assert "Internal progress request" not in str(payload["messages"])
    assert "Authoritative workflow state" in prompt
    from zeekagent.adapters.storage.internal.application.history import HistoryService

    users = await HistoryService(execution[0].database).list_messages(
        session, role="user", limit=100, cursor=None, snapshot_cursor=None
    )
    assert len(users.items) == 1
    assert "Internal progress request" not in str(users.items[0]["content_blocks"])


@pytest.mark.parametrize("native", [True, False])
async def test_document_change_runs_a_real_readonly_reviewer_and_publishes_snapshot_evidence(
    execution, tmp_path, native
):
    session = await configure(execution, tmp_path)
    configuration = json.loads(execution[4].read_text())
    configuration["providers"]["test"]["definition"]["model_profiles"][0]["structured_output"] = (
        native
    )
    execution[4].write_text(json.dumps(configuration))
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            if not native:
                assert not payload.get("tools")
                assert "IntentDecision" in str(payload["messages"])
            return json_stream(document_decision())
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Updated guide."})])
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            value = document_report(dependencies=["guide.md"])
            return json_stream(value)
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.status == "completed"
    evidence = verify.details["reports"]["review"]
    assert evidence["report"]["status"] == "passed"
    assert evidence["snapshot"]["snapshot_id"]
    assert evidence["configuration_digest"] == run.config_digest
    assert calls == 5
    assert "tools" not in execution[3][-1]
    final_payload = execution[3][-1]
    final_users = [item["content"] for item in final_payload["messages"] if item["role"] == "user"]
    assert any("Complete the change." in str(content) for content in final_users)
    assert not any("Summarize the completed work" in str(content) for content in final_users)
    assert "Summarize the completed work" in system_text(final_payload)
    assert "Reply contract for this model call" in system_text(final_payload)
    from zeekagent.adapters.storage.internal.application.history import HistoryService

    history = await HistoryService(execution[0].database).list_messages(
        session, limit=100, cursor=None, snapshot_cursor=None
    )
    summaries = [
        block
        for message in history.items
        for block in message["content_blocks"]
        if (block.get("data") or {}).get("kind") == "verification_summary"
    ]
    assert len(summaries) == 1
    assert summaries[0]["data"]["status"] == "completed"
    assert summaries[0]["data"]["checks"] == [{"name": "review", "status": "passed"}]
    if not native:
        from zeekagent.adapters.storage.internal.application.history import HistoryService

        records = await HistoryService(execution[0].database).list_messages(
            session,
            invocation_id=evidence["invocation_id"],
            role="tool",
            limit=50,
            cursor=None,
            snapshot_cursor=None,
        )
        names = {
            block["tool_name"] for message in records.items for block in message["content_blocks"]
        }
        assert "read_file" in names
        assert "VerificationReport" not in names


async def test_misrouted_report_audit_history(execution, tmp_path):
    from zeekagent.adapters.storage.api.execution_reads import ExecutionReads
    from zeekagent.adapters.storage.api.history import HistoryService

    session = await configure(execution, tmp_path, max_repairs=0)
    value = {
        **document_report(dependencies=["guide.md"]),
        "user_answer": "The updated guide satisfies its requested document requirement.",
    }
    writes = reads = reports = 0

    async def respond(payload):
        nonlocal writes, reads, reports
        name = schema_name(payload)
        if name == "IntentDecision":
            return json_stream(document_decision())
        if name == "VerificationReport":
            if reads == 0:
                reads += 1
                return tool_stream([("read_file", {"path": "guide.md"})])
            reports += 1
            assert reports == 1
            return tool_stream([("report_agent_blocked", value)])
        if writes == 0:
            writes += 1
            return tool_stream([("write_file", {"path": "guide.md", "content": "Updated guide."})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.status == "completed"
    evidence = verify.details["reports"]["review"]
    assert evidence["report"]["status"] == "passed"
    assert (writes, reads, reports) == (1, 1, 1)
    history = await HistoryService(execution[0].database).list_messages(
        session,
        invocation_id=evidence["invocation_id"],
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    blocks = [block for message in history.items for block in message["content_blocks"]]
    calls = [
        block
        for block in blocks
        if block["type"] == "tool_call" and block.get("tool_name") == "report_agent_blocked"
    ]
    acknowledgments = [
        block
        for block in blocks
        if block["type"] == "tool_result"
        and (block.get("data") or {}).get("report_channel_recovery")
    ]
    assert len(calls) == len(acknowledgments) == 1
    assert calls[0]["data"] == value
    assert acknowledgments[0]["tool_call_id"] == calls[0]["tool_call_id"]
    assert acknowledgments[0]["tool_name"] == "report_agent_blocked"
    assert acknowledgments[0]["data"]["native_structured_output"] is True
    attempts = await ExecutionReads(execution[0].database).page(
        run.id,
        "attempts",
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    assert sum(item["kind"] == "tool" for item in attempts.items) == 2


async def test_automatic_acceptance_does_not_require_duplicate_persistent_assertions(
    execution, tmp_path
):
    session = await configure(execution, tmp_path, checks=[])
    calls = 0
    verification_prompts = []

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Updated guide."})])
        if schema_name(payload) == "VerificationReport":
            verification_prompts.append(json.dumps(payload["messages"]))
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(report(dependencies=["guide.md"]))
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert verification_prompts
    for prompt in verification_prompts:
        assert "A faithful executed check establishes its supported current behavior" in prompt
        assert "explicit" in prompt and "regression-test requirements remain binding" in prompt
        assert "Identify missing assertions as actionable" not in prompt
        assert "Findings contain concrete defects or missing assertions" not in prompt


async def test_missing_receipt_finishes_with_limits_without_a_finish_question(execution, tmp_path):
    session = await configure(execution, tmp_path, max_repairs=0)
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "value = 1\n"})])
        if schema_name(payload) == "VerificationReport":
            return json_stream(report())
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.status == "failed"
    assert verify.details["reports"]["tests"]["report"]["status"] == "blocked"
    assert "process receipt" in verify.details["reports"]["tests"]["report"]["summary"]
    response = next(phase for phase in run.phases if phase.phase == "response")
    assert response.details["delivery"]["verification_status"] == "incomplete"
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
        RunCollectionService,
    )

    questions = await RunCollectionService(execution[0].database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    assert questions.items == []
    assert not any(phase.phase == "fix" and phase.status == "completed" for phase in run.phases)
    from zeekagent.adapters.storage.internal.persistence.development_repository import (
        get_development,
    )

    async with execution[0].database.engine.connect() as connection:
        development = await get_development(connection, run.development_id)
    assert development.status == "paused"


async def test_verifier_validation_uses_the_real_process_receipt(execution, tmp_path):
    from tests.runtime.test_shell_tools import python_command
    from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import (
        MemoryService,
    )

    runs, driver, *_ = execution
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "tests",
                "stage": "test",
                "requires_process": True,
                "instructions": "Run the relevant assertion and cite its process.",
            }
        ],
    )
    await MemoryService(runs.database, driver.connections.store).initialize()
    calls = 0
    command = python_command(
        'from pathlib import Path; assert Path("app.py").read_text() == "value = 1\\n"; '
        'print("verified")'
    )

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "value = 1\n"})])
        if schema_name(payload) == "VerificationReport":
            results = [
                json.loads(message["content"])
                for message in payload["messages"]
                if message["role"] == "tool"
            ]
            if not results:
                return tool_stream([("run_validation", {"command": command})])
            if "process_id" not in results[-1]:
                return json_stream(
                    {
                        **report("blocked"),
                        "summary": results[-1].get("message", "No process receipt."),
                    }
                )
            return json_stream({**report(), "process_ids": [results[-1]["process_id"]]})
        return chat_stream()

    transport(execution, respond)
    final = await start(execution, session)
    assert final.status == "succeeded", final
    evidence = next(phase for phase in final.phases if phase.phase == "verify").details["reports"][
        "tests"
    ]
    assert evidence["report"]["status"] == "passed"
    assert len(evidence["receipts"]) == 1 and evidence["receipts"][0]["exit_code"] == 0
    assert evidence["receipts"][0]["execution_origin"] == "verification"
    processes = await driver.processes.list_run(
        final.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(processes.items) == 1
    assert processes.items[0]["invocation_id"] == evidence["invocation_id"]
    final_request = json.dumps(execution[3][-1], ensure_ascii=True)
    assert "Service-observed validation evidence" in final_request
    assert processes.items[0]["id"] in final_request
    assert "execution_origin" in final_request and "verification" in final_request
    assert calls == 5
