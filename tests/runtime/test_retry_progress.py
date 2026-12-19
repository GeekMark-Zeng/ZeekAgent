"""Timeout exhaustion preserves completed work and returns a recoverable reason."""

from unittest.mock import AsyncMock

import httpx2

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_run_continuation import continuation
from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import RunContinuationService
from zeekagent.adapters.engines.langgraph.execution.api.output_rates import OutputRateService


async def test_timeout_exhaustion_pauses_without_replaying_the_completed_write(
    execution, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "zeekagent.adapters.models.internal.integrations.model_retry_activity.wait_for_retry",
        AsyncMock(),
    )
    runs, driver, _, requests, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    feedback = []

    async def respond(payload):
        if len(requests) == 1:
            return tool_stream([("write_file", {"path": "saved.txt", "content": "Saved work"})])
        activity = (await OutputRateService(runs.database).get(accepted.id)).model_activity
        feedback.append((activity.state, activity.retry_attempt, activity.max_retries))
        raise httpx2.ReadTimeout("Sensitive upstream request")

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("timeout-exhaustion"))
    result = await runs.get(accepted.id)
    assert result.status == "paused"
    assert "timed out" in result.reason
    assert "Sensitive" not in result.reason
    assert result.checkpoint_ref is not None
    assert result.checkpoint_sync == "confirmed"
    assert len(requests) == 7  # The completed write plus six failed model requests.
    assert (root / "saved.txt").read_text() == "Saved work"
    assert feedback == [
        ("waiting", 0, 0),
        ("retrying", 1, 5),
        ("retrying", 2, 5),
        ("retrying", 3, 5),
        ("retrying", 4, 5),
        ("retrying", 5, 5),
    ]
    receipt = [item for item in requests[1]["messages"] if item["role"] == "tool"]
    assert receipt
    assert all(
        [item for item in payload["messages"] if item["role"] == "tool"] == receipt
        for payload in requests[2:]
    )
    assert (await OutputRateService(runs.database).get(accepted.id)).model_activity is None
    service = RunContinuationService(runs, driver.connections.saver)
    await service.resume(
        result.id, continuation(result), result.version, "resume-exhausted-request"
    )

    async def recovered_response(payload):
        return chat_stream()

    transport(execution, recovered_response)
    await driver.execute(await runs.claim("recovered-external-service"))
    recovered = await runs.get(result.id)
    assert recovered.status == "succeeded", recovered.reason
    assert (root / "saved.txt").read_text() == "Saved work"
    assert len(requests) == 8
    assert [item for item in requests[-1]["messages"] if item["role"] == "tool"] == receipt
