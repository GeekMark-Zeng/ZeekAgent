"""Verification report formatting is bounded and cannot replay business tools."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport as model_transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.modules.storage.internal.application.execution_reads import ExecutionReads


def transport(execution, respond):
    async def with_scope(payload):
        if any(tool["function"]["name"] == "IntentDecision" for tool in payload.get("tools", [])):
            return tool_stream([("IntentDecision", decision())])
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        return await respond(payload)

    model_transport(execution, with_scope)


async def setup_review(execution, tmp_path, *, native=True):
    session = await configure(execution, tmp_path)
    document = json.loads(execution[4].read_text())
    document["providers"]["test"]["definition"]["model_profiles"][0]["structured_output"] = native
    document["settings"]["pipeline"]["verification"]["max_repairs"] = 0
    execution[4].write_text(json.dumps(document))
    return session


@pytest.mark.parametrize("native", [True, False])
async def test_prose_report_is_formatted_without_repeating_tools_or_creating_a_success_outcome(
    execution, tmp_path, native
):
    session = await setup_review(execution, tmp_path, native=native)
    report_calls = 0

    async def respond(payload):
        nonlocal report_calls
        if len(execution[3]) == 2:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Reviewed guide."})])
        if schema_name(payload) == "VerificationReport":
            report_calls += 1
            if report_calls > 3:
                return json_stream(
                    {
                        **report("blocked", dependencies=["guide.md"]),
                        "summary": "Report formatting did not establish evidence.",
                    }
                )
            if report_calls == 1:
                return tool_stream([("read_file", {"path": "guide.md"})])
            if report_calls == 2:
                return chat_stream().replace("Hello", "## VerificationReport: guide review passed.")
            assert {item["function"]["name"] for item in payload.get("tools", [])} <= {
                "VerificationReport"
            }
            assert "Reviewed guide." in json.dumps(payload["messages"])
            assert "guide review passed" in json.dumps(payload["messages"])
            value = report(dependencies=["guide.md"])
            return (
                tool_stream([("VerificationReport", value)])
                if payload.get("tools")
                else json_stream(value)
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert report_calls == 4
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["review"]["report"]
    assert result["status"] == "blocked"
    assert "formatting" in result["summary"]
    attempts = await ExecutionReads(execution[0].database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert sum(item["kind"] == "tool" for item in attempts.items) == 2


async def test_repeated_invalid_reports_block_verification_after_two_formatting_attempts(
    execution, tmp_path
):
    session = await setup_review(execution, tmp_path)
    report_calls = 0

    async def respond(payload):
        nonlocal report_calls
        if len(execution[3]) == 2:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Saved guide."})])
        if schema_name(payload) == "VerificationReport":
            report_calls += 1
            if report_calls not in {1, 4}:
                assert {item["function"]["name"] for item in payload.get("tools", [])} <= {
                    "VerificationReport"
                }
            return chat_stream().replace("Hello", "private malformed verification prose")
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert report_calls == 6
    assert run.status == "succeeded"
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["review"]
    assert result["report"]["status"] == "blocked"
    assert "format" in result["report"]["summary"]
    assert result["invocation_id"]
    attempts = await ExecutionReads(execution[0].database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    failed = next(item for item in attempts.items if item["kind"] == "graph" and item["error"])
    assert failed["error"]["code"] == "verification_report_invalid"
    assert failed["error"]["details"]["formatting_retries"] == 2
    assert "private" not in json.dumps(failed["error"])


async def test_formatting_cannot_turn_a_recorded_failure_into_a_pass(execution, tmp_path):
    session = await setup_review(execution, tmp_path)
    document = json.loads(execution[4].read_text())
    document["settings"]["pipeline"]["verification"]["max_repairs"] = 0
    execution[4].write_text(json.dumps(document))
    report_calls = 0
    original = report("failed", dependencies=["guide.md"])

    async def respond(payload):
        nonlocal report_calls
        if len(execution[3]) == 2:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Saved guide."})])
        if schema_name(payload) == "VerificationReport":
            report_calls += 1
            if report_calls == 1:
                return tool_stream([("read_file", {"path": "guide.md"})])
            if report_calls == 2:
                return json_stream({**original, "affected_paths": ["../outside.md"]})
            if report_calls == 3:
                return tool_stream([("VerificationReport", report(dependencies=["guide.md"]))])
            return tool_stream(
                [("VerificationReport", {**original, "affected_paths": ["guide.md"]})]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert report_calls == 4
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["review"]["report"]
    assert result["status"] == "failed"
    assert result["findings"] == original["findings"]


async def test_hallucinated_execution_tool_during_formatting_is_never_dispatched(
    execution, tmp_path
):
    session = await setup_review(execution, tmp_path)
    report_calls = 0

    async def respond(payload):
        nonlocal report_calls
        if len(execution[3]) == 2:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Saved guide."})])
        if schema_name(payload) == "VerificationReport":
            report_calls += 1
            if report_calls > 4:
                return json_stream(
                    {
                        **report("blocked", dependencies=["guide.md"]),
                        "summary": "The required outcome remains unverified.",
                    }
                )
            if report_calls == 1:
                return tool_stream([("read_file", {"path": "guide.md"})])
            if report_calls == 2:
                return chat_stream()
            if report_calls == 3:
                return tool_stream(
                    [("write_file", {"path": "unexpected.txt", "content": "unsafe"})]
                )
            return tool_stream([("VerificationReport", report(dependencies=["guide.md"]))])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert report_calls == 5
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["reports"]["review"]["report"]["status"] == "blocked"
    assert not (tmp_path / "project" / "unexpected.txt").exists()
    attempts = await ExecutionReads(execution[0].database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert sum(item["kind"] == "tool" for item in attempts.items) == 2


async def test_reformatted_pass_still_requires_real_command_evidence(execution, tmp_path):
    session = await setup_review(execution, tmp_path)
    document = json.loads(execution[4].read_text())
    document["settings"]["pipeline"]["verification"]["checks"] = [
        {
            "name": "tests",
            "stage": "test",
            "instructions": "Run the test command.",
            "requires_process": True,
        }
    ]
    execution[4].write_text(json.dumps(document))
    report_calls = 0

    async def respond(payload):
        nonlocal report_calls
        if len(execution[3]) == 2:
            return tool_stream([("write_file", {"path": "app.py", "content": "value = 1\n"})])
        if schema_name(payload) == "VerificationReport":
            report_calls += 1
            if report_calls == 1:
                return json_stream({**report(), "affected_paths": ["../outside.py"]})
            return tool_stream([("VerificationReport", report())])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert report_calls == 3
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["tests"]["report"]
    assert result["status"] == "blocked"
    assert "process receipt" in result["summary"]


async def test_malformed_business_tool_keeps_normal_native_tool_recovery(execution, tmp_path):
    session = await setup_review(execution, tmp_path, native=False)
    report_calls = 0

    async def respond(payload):
        nonlocal report_calls
        if len(execution[3]) == 2:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Saved guide."})])
        if schema_name(payload) == "VerificationReport":
            report_calls += 1
            if report_calls == 1:
                calls = [("read_file", {}), ("read_file", {"path": "guide.md"})]
                return tool_stream(calls).replace('"arguments": "{}"', '"arguments": "not-json"')
            if report_calls == 2:
                assert "read_file" in {item["function"]["name"] for item in payload["tools"]}
                assert any(message["role"] == "tool" for message in payload["messages"])
            return tool_stream([("VerificationReport", report(dependencies=["guide.md"]))])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert report_calls == 2
