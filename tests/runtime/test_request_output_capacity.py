"""Requests preserve native output capacity and recover from incomplete model responses."""

import json

import pytest

from tests.integration.test_models import STREAMS, chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_capacity import reasoning_only_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads


@pytest.mark.parametrize("reported_tokens", [4018, None])
async def test_early_provider_truncation_does_not_claim_the_configured_capacity_was_reached(
    execution, reported_tokens
):
    runs, driver, session, requests, path, document = execution
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(context_window_tokens=1000000, max_output_tokens=128000)
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(payload):
        stream = chat_stream().replace('"finish_reason": "stop"', '"finish_reason": "length"')
        if reported_tokens is None:
            return stream.replace(
                '"usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5}',
                '"usage": null',
            )
        return stream.replace('"completion_tokens": 1', f'"completion_tokens": {reported_tokens}')

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("provider-truncation-evidence"))
    assert (await runs.get(accepted.id)).status == "failed"
    assert [request["max_completion_tokens"] for request in requests] == [128000, 128000]
    attempts = await ExecutionReads(runs.database).page(
        accepted.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    error = next(item["error"] for item in attempts.items if item["kind"] == "graph")
    assert "reached its declared output capacity" not in error["message"]
    assert error["details"]["max_output_tokens"] == 128000
    assert error["details"]["reported_output_tokens"] == reported_tokens
    assert error["details"]["progress_retained"] is True
    recovery = requests[1]["messages"][-1]["content"]
    assert "128000" in recovery
    assert "provider" in recovery.lower()
    if reported_tokens is not None:
        assert str(reported_tokens) in recovery


@pytest.mark.parametrize("reasoning,expected", [(False, 384000), (True, 384000)])
@pytest.mark.parametrize("protocol", list(STREAMS))
async def test_request_and_context_use_declared_model_capacity(
    execution, reasoning, expected, protocol
):
    runs, driver, session, requests, path, document = execution
    document["providers"]["test"]["definition"]["protocol"] = protocol
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(context_window_tokens=1000000, max_output_tokens=384000, reasoning=reasoning)
    if reasoning:
        profile["reasoning_effort"] = "high"
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(payload):
        return STREAMS[protocol]()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("request-capacity"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert len(requests) == 1
    assert (
        next(
            requests[0][key]
            for key in ("max_output_tokens", "max_completion_tokens", "max_tokens")
            if key in requests[0]
        )
        == expected
    )
    context = await ContextService(runs.database).get(session_id=session)
    assert context.max_output_tokens == expected
    assert context.max_input_tokens == 1000000 - expected
    assert not any("differs from model capability" in item.message for item in context.diagnostics)
    frozen = await runs.configuration(accepted.id)
    assert frozen.model_binding.profile.max_output_tokens == 384000


@pytest.mark.parametrize("protocol", list(STREAMS))
async def test_truncated_response_retries_once_at_native_capacity(execution, protocol):
    runs, driver, session, requests, path, document = execution
    document["providers"]["test"]["definition"]["protocol"] = protocol
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(context_window_tokens=1000000, max_output_tokens=384000)
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(payload):
        stream = STREAMS[protocol]()
        if len(requests) == 1:
            return (
                stream.replace('"finish_reason": "stop"', '"finish_reason": "length"')
                .replace('"stop_reason": "end_turn"', '"stop_reason": "max_tokens"')
                .replace(
                    '"incomplete_details": null',
                    '"incomplete_details": {"reason": "max_output_tokens"}',
                )
                .replace('"status": "completed"', '"status": "incomplete"')
                .replace('"type": "response.completed"', '"type": "response.incomplete"')
            )
        return stream

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("request-capacity-retry"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert len(requests) == 2
    limits = [
        next(
            item[key]
            for key in ("max_output_tokens", "max_completion_tokens", "max_tokens")
            if key in item
        )
        for item in requests
    ]
    assert limits == [384000, 384000]
    field = "input" if protocol == "openai_responses" else "messages"
    if protocol == "anthropic_messages":
        original = requests[0][field][0]["content"]
        assert requests[1][field][0]["content"][: len(original)] == original
    else:
        assert requests[1][field][: len(requests[0][field])] == requests[0][field]
    context = await ContextService(runs.database).get(session_id=session)
    assert context.max_output_tokens == 384000
    assert context.max_input_tokens == 616000


async def test_recovery_preserves_completed_tools_and_never_executes_truncated_calls(
    execution, tmp_path
):
    runs, driver, _, requests, path, document = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(context_window_tokens=1000000, max_output_tokens=384000)
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(payload):
        if len(requests) == 1:
            return tool_stream([("write_file", {"path": "completed.txt", "content": "saved"})])
        if len(requests) == 2:
            return (
                tool_stream([("write_file", {"path": "partial.txt", "content": "unsafe"})])
                .replace('"finish_reason": "tool_calls"', '"finish_reason": "length"')
                .replace("call_0", "call_partial")
            )
        if len(requests) == 3:
            return tool_stream(
                [("write_file", {"path": "recovered.txt", "content": "complete"})]
            ).replace("call_0", "call_recovered")
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("request-capacity-tools"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert len(requests) == 4
    assert (root / "completed.txt").read_text() == "saved"
    assert (root / "recovered.txt").read_text() == "complete"
    assert not (root / "partial.txt").exists()
    results = [item for item in requests[-1]["messages"] if item["role"] == "tool"]
    assert len(results) == 2
    completed = [item for item in requests[1]["messages"] if item["role"] == "tool"]
    retried = [item for item in requests[2]["messages"] if item["role"] == "tool"]
    assert completed == retried
    assert "one bounded step" in requests[2]["messages"][-1]["content"]
    assert all(item["max_completion_tokens"] == 384000 for item in requests)


@pytest.mark.parametrize(
    "window,cap,expected_requests,status",
    [(1000000, 384000, 2, "failed"), (40000, 39000, 0, "paused")],
)
async def test_recovery_is_bounded_and_rechecks_the_shared_window(
    execution, window, cap, expected_requests, status
):
    runs, driver, session, requests, path, document = execution
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(context_window_tokens=window, max_output_tokens=cap)
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(payload):
        return chat_stream().replace('"finish_reason": "stop"', '"finish_reason": "length"')

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("request-capacity-boundary"))
    assert (await runs.get(accepted.id)).status == status
    assert len(requests) == expected_requests


async def test_structured_output_truncation_recovers_when_gateway_reports_normal_stop(execution):
    runs, driver, session, requests, path, document = execution
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(context_window_tokens=1000000, max_output_tokens=384000)
    document["settings"]["pipeline"] = {"intent": "always"}
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(payload):
        if len(requests) == 1:
            return reasoning_only_stream(384000)
        if len(requests) == 2:
            result = decision("question")
            result.pop("task_constraint")
            return json_stream(result)
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("request-capacity-normal-stop"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert [request["max_completion_tokens"] for request in requests] == [384000, 384000, 384000]
