"""Observed thinking intervals survive replay and final output reconciliation."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_execution import events, fragment
from tests.api.test_execution import execution as execution
from zeekagent.domain.resources import ContentBlock
from zeekagent.modules.storage.internal.application import message_streams
from zeekagent.modules.storage.internal.application.history import HistoryService


async def test_reasoning_interval_tracks_only_accepted_nonempty_output(app, execution, monkeypatch):
    run, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "thinking", kind="model")
    await streams.open(attempt.id)
    start = datetime(2026, 10, 31, tzinfo=UTC)
    clock = iter([start, start + timedelta(seconds=72)])
    monkeypatch.setattr(message_streams, "utc_now", lambda: next(clock), raising=False)
    first = fragment("first", "Consider ", kind="reasoning")
    await streams.append(attempt.id, [fragment("empty", "", kind="reasoning"), first])
    await streams.append(attempt.id, [first])
    saved = await streams.append(attempt.id, [fragment("second", "the result", kind="reasoning")])
    await streams.append(attempt.id, [fragment("answer", "Answer", index=1)])
    assert saved.content_blocks[0].data == {
        "reasoning_timing": {
            "format": "zeek.reasoning-timing/1",
            "first_observed_at": start.isoformat(),
            "last_observed_at": (start + timedelta(seconds=72)).isoformat(),
            "fragment_count": 2,
        }
    }
    deltas = [event for event in await events(app, run.id) if event.type == "reasoning.delta"]
    assert len(deltas) == 3
    assert (
        deltas[-1].payload["reasoning_timing"] == saved.content_blocks[0].data["reasoning_timing"]
    )
    assert "reasoning_timing" not in deltas[0].payload
    for event in deltas:
        assert_design_schema("MessageDeltaEvent", event.model_dump(mode="json"))
    replayed = await streams.append(attempt.id, [first])
    assert replayed.content_blocks[0] == saved.content_blocks[0]


@pytest.mark.parametrize("status", ["succeeded", "failed", "cancelled"])
async def test_final_output_keeps_observed_reasoning_timing(execution, monkeypatch, status):
    _, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "thinking", kind="model")
    message = await streams.open(attempt.id)
    start = datetime(2026, 10, 31, tzinfo=UTC)
    clock = iter([start, start + timedelta(seconds=9)])
    monkeypatch.setattr(message_streams, "utc_now", lambda: next(clock), raising=False)
    await streams.append(attempt.id, [fragment("one", "Recorded ", kind="reasoning")])
    saved = await streams.append(attempt.id, [fragment("two", "thinking", kind="reasoning")])
    await journal.finish_attempt(attempt.id, status)
    final = await streams.seal(
        attempt.id,
        [ContentBlock(type="reasoning", text="Recorded thinking", data={"reasoning_timing": {}})],
    )
    assert final.content_blocks[0] == saved.content_blocks[0]
    assert (await HistoryService(streams.database).get_message(message.id)) == final
    assert await streams.seal(attempt.id) == final


async def test_final_only_reasoning_cannot_claim_provider_supplied_observation(execution):
    _, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "final-only", kind="model")
    await streams.open(attempt.id)
    await journal.finish_attempt(attempt.id, "succeeded")
    final = await streams.seal(
        attempt.id,
        [
            ContentBlock(
                type="reasoning", text="Thinking", data={"reasoning_timing": {"duration_ms": 5}}
            )
        ],
    )
    assert final.content_blocks[0].data is None
