"""Child model failures return to the owner without discarding completed work."""

import json

import httpx2
import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_run_continuation import continuation
from tests.runtime.test_skills import system_text
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import RunContinuationService
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.domain.operations import ExecutionContext


@pytest.mark.parametrize("failure", ["stream", "rate_limit"])
async def test_exhausted_child_model_failure_returns_to_parent(execution, failure, monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "zeekagent.adapters.models.internal.integrations.model_retry_activity.wait_for_retry",
        AsyncMock(),
    )
    runs, driver, session, requests, *_ = execution
    child_calls = 0
    received = {}

    class FailedStream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield b"\n"
            raise ValueError("private response body and credential must not be returned")

    async def handle(request):
        nonlocal child_calls
        payload = json.loads(request.content)
        requests.append(payload)
        if "Do not assume access to the parent conversation" in system_text(payload):
            child_calls += 1
            if failure == "rate_limit":
                return httpx2.Response(
                    429, json={"error": {"message": "private response body", "type": "rate_limit"}}
                )
            return httpx2.Response(
                200, headers={"Content-Type": "text/event-stream"}, stream=FailedStream()
            )
        results = [message for message in payload["messages"] if message["role"] == "tool"]
        if results:
            for task in json.loads(results[-1]["content"]).get("tasks", []):
                value = task.get("result", {})
                if value.get("error"):
                    received[value["invocation_id"]] = value
            body = await settle_tasks(execution, payload)
        else:
            body = tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect sources",
                            "title": "researcher",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=body.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("child-failure"))
    await finish_background_run(runs, driver, accepted.id)
    if failure == "rate_limit":
        paused = await runs.get(accepted.id)
        assert paused.status == "paused"
        assert "retries are exhausted" in paused.reason
        assert child_calls == 6
        assert paused.checkpoint_ref is not None and paused.checkpoint_sync == "confirmed"
        await RunContinuationService(runs, driver.connections.saver).resume(
            paused.id, continuation(paused), paused.version, "resume-child-report"
        )
        await driver.execute(await runs.claim("resume-child-report"))
        await finish_background_run(runs, driver, accepted.id)
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert child_calls == (6 if failure == "rate_limit" else 1)
    assert len(received) == 1
    result = next(iter(received.values()))
    assert result["status"] == "failed"
    assert result["error"]["code"] == (
        "model_rate_limited" if failure == "rate_limit" else "specialist_model_failed"
    )
    assert result["invocation_id"] and result["messages_url"]
    assert "private response" not in json.dumps(result)
    child = next(
        value
        for value in await invocation_records(runs, accepted.id)
        if value["kind"] == "subagent"
    )
    assert child["status"] == "failed" and child["summary"]


async def test_failed_child_with_unknown_effect_requires_reconciliation(execution):
    runs, driver, session, requests, *_ = execution
    operations = OperationService(runs.database, ArtifactService(runs.database, driver.settings))
    accepted = await accept(runs, session)
    operation = None
    parent_calls = 0

    class FailedStream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield b"\n"
            raise ValueError("A model stream failed after earlier tool execution.")

    async def handle(request):
        nonlocal operation, parent_calls
        payload = json.loads(request.content)
        requests.append(payload)
        if "Do not assume access to the parent conversation" in system_text(payload):
            child = next(
                value
                for value in await invocation_records(runs, accepted.id)
                if value["kind"] == "subagent"
            )
            operation = await operations.register(
                "uncertain-child-effect",
                {"tool": "run_shell"},
                {"path": "workspace"},
                ExecutionContext(mode="trusted_local"),
                run_id=accepted.id,
                generation=accepted.generation,
                invocation_id=child["id"],
            )
            await operations.record_start(operation.id, operation.version)
            await operations.recover()
            return httpx2.Response(
                200, headers={"Content-Type": "text/event-stream"}, stream=FailedStream()
            )
        parent_calls += 1
        body = (
            await settle_tasks(execution, payload)
            if parent_calls > 1
            else tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect",
                            "title": "researcher",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=body.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    await driver.execute(await runs.claim("uncertain-child"))
    await finish_background_run(runs, driver, accepted.id)
    assert (await runs.get(accepted.id)).status == "recovery_required"
    children = [
        value
        for value in await invocation_records(runs, accepted.id)
        if value["kind"] == "subagent"
    ]
    assert len(children) == 1
    assert operation is not None and (await operations.get(operation.id)).status == "unknown"


@pytest.mark.parametrize("recovered", [False, True])
async def test_report_retry_exhaustion_reaches_parent_even_without_code_repair_budget(
    execution, tmp_path, monkeypatch, recovered
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as validation
    from tests.runtime.test_intent_pipeline import document_decision
    from tests.runtime.test_verification_graph import document_report
    from zeekagent.adapters.processes.internal.integrations.native_process import (
        ProcessResult,
    )

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            pass

        async def prepare_shell(self, argv, cwd, **kwargs):
            return argv

        async def run(self, argv, cwd, sink, **kwargs):
            content = (cwd / "guide.md").read_bytes()
            await sink("stdout", content)
            return ProcessResult(0, "completed", content, b"")

    monkeypatch.setattr(validation, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(
        validation, "shell_command", lambda request: ["test-runner", request.command]
    )
    session = await configure(execution, tmp_path, max_repairs=0)
    report_calls = 0
    implementation_calls = 0
    recoveries = []
    recovery_probe = False

    async def respond(payload):
        nonlocal report_calls, implementation_calls, recovery_probe
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            report_calls += 1
            if recovered and report_calls > 3:
                if report_calls == 4:
                    return tool_stream([("read_file", {"path": "guide.md"})])
                return tool_stream(
                    [("VerificationReport", document_report(dependencies=["guide.md"]))]
                )
            return chat_stream().replace("Hello", "private malformed report")
        prompt = json.dumps(payload["messages"])
        if (
            "Recover a failed verification specialist" in prompt
            and "Continue the existing implementation as the main agent" in system_text(payload)
        ):
            if not recoveries:
                recoveries.append(payload)
            if recovered and not recovery_probe:
                recovery_probe = True
                return tool_stream(
                    [("run_validation", {"command": "check", "input_paths": ["guide.md"]})]
                )
            return chat_stream().replace("Hello", "Inspect retained evidence and narrow the check.")
        implementation_calls += 1
        if implementation_calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Saved work."})])
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    run = await start(execution, session)
    assert len(recoveries) == 1, (run.status, run.phases, report_calls)
    assert "verification_report_invalid" in json.dumps(recoveries[0])
    assert "invocation_id" in json.dumps(recoveries[0])
    assert report_calls == (5 if recovered else 3)
    assert run.status == "succeeded"
    assert (tmp_path / "project" / "guide.md").read_text() == "Saved work."
    attempts = await ExecutionReads(execution[0].database).page(
        run.id, "attempts", limit=100, cursor=None, snapshot_cursor=None
    )
    assert sum(item["kind"] == "tool" for item in attempts.items) == (3 if recovered else 1)
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["reports"]["review"]["report"]["status"] == (
        "passed" if recovered else "blocked"
    )
