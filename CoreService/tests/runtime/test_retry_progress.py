"""Timeout exhaustion preserves completed work and returns a recoverable reason."""

import httpx2

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.modules.execution.api.output_rates import OutputRateService


async def test_timeout_exhaustion_pauses_without_replaying_the_completed_write(
    execution, tmp_path, monkeypatch
):
    import langchain.agents.middleware.model_retry as native_retry

    monkeypatch.setattr(native_retry, "calculate_delay", lambda *args, **kwargs: 0)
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
    assert len(requests) == 5  # The completed write plus four failed model requests.
    assert (root / "saved.txt").read_text() == "Saved work"
    assert feedback == [
        ("waiting", 0, 0),
        ("retrying", 1, 3),
        ("retrying", 2, 3),
        ("retrying", 3, 3),
    ]
    receipt = [item for item in requests[1]["messages"] if item["role"] == "tool"]
    assert receipt
    assert all(
        [item for item in payload["messages"] if item["role"] == "tool"] == receipt
        for payload in requests[2:]
    )
    assert (await OutputRateService(runs.database).get(accepted.id)).model_activity is None
