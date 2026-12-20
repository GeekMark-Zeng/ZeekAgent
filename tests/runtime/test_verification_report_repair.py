"""Verification report formatting is bounded and cannot replay business tools."""

import json
from types import SimpleNamespace

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport as model_transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads


@pytest.mark.parametrize("native", [True, False])
async def test_receipt_typo_is_repaired_in_the_same_verifier_without_repeating_its_command(
    execution, tmp_path, monkeypatch, native
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module
    from zeekagent.adapters.processes.internal.integrations.native_process import (
        ProcessResult,
    )

    session = await setup_review(execution, tmp_path, native=native)
    configuration = json.loads(execution[4].read_text())
    configuration["settings"]["pipeline"]["verification"]["checks"] = [
        {
            "name": "review",
            "stage": "test",
            "requires_process": True,
            "instructions": "Check the saved guide with actual process evidence.",
        }
    ]
    execution[4].write_text(json.dumps(configuration))
    commands = []

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            pass

        async def prepare_shell(self, argv, cwd, **kwargs):
            return argv

        async def run(self, argv, cwd, sink, **kwargs):
            commands.append(argv)
            content = (cwd / "guide.md").read_bytes()
            await sink("stdout", content)
            return ProcessResult(0, "completed", content, b"")

    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner", request.command])
    report_calls = 0
    observed = None

    async def respond(payload):
        nonlocal report_calls, observed
        if len(execution[3]) == 2:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Verified guide."})])
        if schema_name(payload) == "ReceiptCitationPatch":
            report_calls += 1
            assert {item["function"]["name"] for item in payload.get("tools", [])} <= {
                "ReceiptCitationPatch"
            }
            value = {"replacements": [{"unavailable_id": "process-typo", "process_ids": []}]}
            return json_stream(value) if native else tool_stream([("ReceiptCitationPatch", value)])
        if schema_name(payload) != "VerificationReport":
            return chat_stream()
        report_calls += 1
        if report_calls == 1:
            return tool_stream([("run_validation", {"command": "check"})])
        if observed is None:
            receipt = next(
                json.loads(item["content"])
                for item in reversed(payload["messages"])
                if item["role"] == "tool"
            )
            observed = receipt["process_id"]
        if report_calls > 2:
            assert {item["function"]["name"] for item in payload.get("tools", [])} <= {
                "VerificationReport"
            }
        value = {
            **report(dependencies=["guide.md"]),
            "process_ids": [observed],
            "acceptance_items": [
                {
                    "requirement": "Check the saved guide",
                    "status": "passed",
                    "evidence": "The recorded command read the actual saved guide successfully.",
                    "dependency_paths": ["guide.md"],
                    "process_ids": [observed, "process-typo"] if report_calls == 2 else [observed],
                }
            ],
        }
        return json_stream(value) if native else tool_stream([("VerificationReport", value)])

    transport(execution, respond)
    run = await start(execution, session)

    assert run.status == "succeeded"
    assert report_calls == 3
    assert commands == [["test-runner", "check"]]
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["review"]["report"]
    assert result["status"] == "passed"
    assert result["process_ids"] == [observed]
    attempts = await ExecutionReads(execution[0].database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert sum(item["kind"] == "tool" for item in attempts.items) == 2


def transport(execution, respond, *, intent=None):
    async def with_scope(payload):
        if any(tool["function"]["name"] == "IntentDecision" for tool in payload.get("tools", [])):
            return tool_stream([("IntentDecision", intent or decision())])
        if schema_name(payload) == "IntentDecision":
            return json_stream(intent or decision())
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
            value["acceptance_items"] = [
                {
                    "requirement": "Deliver the requested workspace change.",
                    "status": "passed",
                    "evidence": "The guide was read; the formatter claims its prose is complete.",
                    "dependency_paths": ["guide.md"],
                    "process_ids": [],
                }
            ]
            return (
                tool_stream([("VerificationReport", value)])
                if payload.get("tools")
                else json_stream(value)
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert report_calls == 3
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["review"]["report"]
    assert result["status"] == "blocked"
    assert "formatting" in result["summary"]
    assert verify.details["verification_policy"]["admissions_used"] == 1
    assert verify.details["verification_selection"]["checks"] == {
        "review": "unchanged_recovery_evidence"
    }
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
    assert report_calls == 3
    assert run.status == "succeeded"
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["review"]
    assert result["report"]["status"] == "blocked"
    assert "format" in result["report"]["summary"]
    assert result["invocation_id"]
    assert verify.details["verification_policy"]["admissions_used"] == 1
    assert verify.details["verification_selection"]["checks"] == {
        "review": "unchanged_recovery_evidence"
    }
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
    original["acceptance_items"] = [
        {
            "requirement": "Deliver the requested workspace change.",
            "status": "failed",
            "evidence": original["findings"][0],
            "dependency_paths": ["guide.md"],
            "process_ids": [],
        }
    ]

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
    assert report_calls == 3
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["review"]["report"]
    assert result["status"] == "failed"
    assert result["findings"] == original["findings"]
    assert result["summary"] == original["summary"]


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
    assert report_calls == 4
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["reports"]["review"]["report"]["status"] == "blocked"
    assert verify.details["verification_policy"]["admissions_used"] == 1
    assert verify.details["verification_selection"]["checks"] == {
        "review": "unchanged_recovery_evidence"
    }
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
    # The first response is malformed. Its correction supplies no command receipt.
    assert report_calls == 2
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["verification_policy"]["admissions_used"] == 1
    assert verify.details["verification_selection"]["checks"] == {
        "tests": "unchanged_recovery_evidence"
    }
    result = verify.details["reports"]["tests"]["report"]
    assert result["status"] == "blocked"
    assert "process receipt" in result["summary"]


async def test_malformed_business_tool_keeps_normal_native_tool_recovery(execution, tmp_path):
    session = await setup_review(execution, tmp_path, native=False)
    report_calls = 0
    requirement = "Inspect the saved guide."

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
            return tool_stream(
                [
                    (
                        "VerificationReport",
                        {
                            **report(dependencies=["guide.md"]),
                            "acceptance_items": [
                                {
                                    "requirement": requirement,
                                    "status": "passed",
                                    "evidence_kind": "inspection",
                                    "evidence": "Read the saved guide after the native tool retry.",
                                    "dependency_paths": ["guide.md"],
                                    "process_ids": [],
                                }
                            ],
                        },
                    )
                ]
            )
        return chat_stream()

    transport(
        execution,
        respond,
        intent={
            **decision(),
            "acceptance_outcomes": [
                {
                    "requirement": requirement,
                    "kind": "documentation",
                    "viewports": [],
                    "persistent": False,
                }
            ],
        },
    )
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert report_calls == 2
