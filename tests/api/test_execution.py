"""Durable execution output remains coherent across retries, steering, and replay."""

import json
from datetime import timedelta
from urllib.parse import parse_qsl, urlsplit

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_events import request, seed_run
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
    RunSnapshotService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.application.message_streams import (
    MessageStreams,
    StreamFragment,
)
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import PhaseSummary, RunCancel, RunInputCreate, Usage
from zeekagent.domain.serialization import utc_now


@pytest.fixture
async def execution(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    journal = ExecutionJournal(app.state.connections.business)
    invocation = await journal.begin_invocation(
        run.id, 1, "main:1", agent_ref="builtin:zeekagent", model_ref="test/model"
    )
    return run, journal, invocation, MessageStreams(app.state.connections.business)


def fragment(key, text, *, index=0, kind="text"):
    return StreamFragment(event_key=key, block_index=index, kind=kind, text=text)


async def test_workflow_output_cannot_attach_to_another_invocations_attempt(app, execution):
    run, journal, invocation, _ = execution
    workflow = await journal.begin_invocation(run.id, run.generation, "flow", kind="workflow")
    other = await journal.begin_attempt(invocation.id, "other", kind="graph")
    original = await events(app, run.id)
    with pytest.raises(ServiceError) as error:
        await app.state.runs.history.publish_workflow_output(
            run, workflow.id, other.id, [ContentBlock(type="text", text="wrong owner")]
        )
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert await events(app, run.id) == original


@pytest.mark.parametrize("kind", ["graph", "tool"])
async def test_non_model_attempt_cannot_claim_a_model_identity(app, execution, kind):
    run, journal, invocation, _ = execution
    with pytest.raises(ServiceError) as error:
        await journal.begin_attempt(invocation.id, "invalid", kind=kind, model_ref="other/model")
    assert error.value.code == ErrorCode.INVALID_REQUEST
    _, body = await request(app, path=f"/api/v1/runs/{run.id}/attempts")
    assert json.loads(body)["items"] == []


async def events(app, run_id):
    scope = EventScope(run_id=run_id)
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    return (await app.state.events.read(scope, cursor)).events


async def test_batched_output_has_stable_block_ids_and_deduplicated_events(app, execution):
    run, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "call-1", kind="model")
    opened = await streams.open(attempt.id)
    parts = [fragment("one", "Hello "), fragment("two", "world")]
    updated = await streams.append(attempt.id, parts)
    replayed = await streams.append(attempt.id, parts)
    assert updated.id == opened.id
    assert replayed == updated
    assert updated.version == opened.version + 1
    assert updated.content_blocks[0].text == "Hello world"
    emitted = [event for event in await events(app, run.id) if event.type == "message.delta"]
    assert [event.payload["delta_index"] for event in emitted] == [0, 1]
    assert {event.payload["block_id"] for event in emitted} == {updated.content_blocks[0].block_id}
    for event in emitted:
        assert_design_schema("MessageDeltaEvent", event.model_dump(mode="json"))
    _, body = await request(app, path=f"/api/v1/messages/{opened.id}")
    assert json.loads(body)["content_blocks"][0]["text"] == "Hello world"


async def test_conflicting_fragment_rolls_back_earlier_items_in_the_same_batch(app, execution):
    run, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "call-1", kind="model")
    message = await streams.open(attempt.id)
    before = await streams.append(attempt.id, [fragment("known", "Original")])
    before_events = await events(app, run.id)
    with pytest.raises(ServiceError) as error:
        await streams.append(attempt.id, [fragment("new", "Partial"), fragment("known", "Changed")])
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert await HistoryService(app.state.connections.business).get_message(message.id) == before
    assert await events(app, run.id) == before_events


async def test_failed_attempt_and_retry_keep_separate_messages_and_actual_usage(app, execution):
    run, journal, invocation, streams = execution
    failed = await journal.begin_attempt(invocation.id, "first-call", kind="model")
    await streams.open(failed.id)
    await streams.append(failed.id, [fragment("one", "Partial wrong answer")])
    error = Diagnostic(
        code="model_connection_error", message="The response ended early.", severity="error"
    )
    usage = Usage(input_tokens=4, output_tokens=2, total_tokens=6, source="provider")
    await journal.finish_attempt(failed.id, "failed", error=error, usage=usage)
    partial = await streams.seal(failed.id)
    retry = await journal.begin_attempt(invocation.id, "second-call", kind="model")
    await streams.open(retry.id)
    await streams.append(retry.id, [fragment("one", "Final answer")])
    await journal.finish_attempt(retry.id, "succeeded", usage=usage)
    final = await streams.seal(retry.id, [ContentBlock(type="text", text="Final answer")])
    await journal.finish_attempt(retry.id, "succeeded", usage=usage)
    assert retry.attempt_number == failed.attempt_number + 1
    assert partial.id != final.id and partial.attempt_id != final.attempt_id
    assert partial.status == "failed" and final.status == "completed"
    assert final.content_blocks[0].text == "Final answer"
    assert (await app.state.runs.get(run.id)).usage.total_tokens == 12
    assert (
        await ExecutionReads(app.state.connections.business).invocation(invocation.id)
    ).usage.total_tokens == 12
    assert len([event for event in await events(app, run.id) if event.type == "token.usage"]) == 2


async def test_missing_usage_keeps_cumulative_totals_unknown(app, execution):
    run, journal, invocation, _ = execution
    first = await journal.begin_attempt(invocation.id, "first", kind="model")
    await journal.finish_attempt(first.id, "failed")
    second = await journal.begin_attempt(invocation.id, "second", kind="model")
    await journal.finish_attempt(
        second.id,
        "succeeded",
        usage=Usage(input_tokens=2, output_tokens=3, total_tokens=5, source="provider"),
    )
    usage = (await app.state.runs.get(run.id)).usage
    assert usage.total_tokens is None
    assert usage.cost_amount is None
    assert usage.source == "unavailable"


async def test_late_output_after_steering_is_superseded_and_cannot_dispatch_again(app, execution):
    run, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "call", kind="model")
    await streams.open(attempt.id)
    await streams.append(attempt.id, [fragment("one", "Earlier objective")])
    inputs = RunInputService(app.state.connections.business)
    current = await app.state.runs.get(run.id)
    await inputs.submit(
        run.id,
        RunInputCreate(
            kind="steer",
            expected_generation=1,
            input={"content_blocks": [{"type": "text", "text": "New objective"}]},
        ),
        current.version,
        "steer",
    )
    await inputs.boundary(run.id, 1)
    await journal.finish_attempt(attempt.id, "succeeded")
    sealed = await streams.seal(attempt.id)
    assert sealed.status == "superseded"
    with pytest.raises(ServiceError) as error:
        await journal.begin_attempt(invocation.id, "late-dispatch", kind="model")
    assert error.value.code == ErrorCode.RUN_GENERATION_CONFLICT
    event = next(event for event in await events(app, run.id) if event.type == "message.failed")
    assert event.generation == 1
    assert (await app.state.runs.get(run.id)).generation == 2


async def test_sealed_usage_and_attempt_status_cannot_be_rewritten(app, execution):
    _, journal, invocation, _ = execution
    attempt = await journal.begin_attempt(invocation.id, "call", kind="model")
    finished = await journal.finish_attempt(attempt.id, "succeeded", usage=Usage(total_tokens=8))
    with pytest.raises(ServiceError) as error:
        await journal.finish_attempt(attempt.id, "succeeded", usage=Usage(total_tokens=9))
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    page = await ExecutionReads(app.state.connections.business).page(
        attempt.run_id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert page.items[0] == finished.model_dump(mode="json")


async def test_same_execution_identity_replays_but_reuse_for_another_kind_is_rejected(execution):
    _, journal, invocation, _ = execution
    attempt = await journal.begin_attempt(invocation.id, "native-call", kind="model")
    assert await journal.begin_attempt(invocation.id, "native-call", kind="model") == attempt
    with pytest.raises(ServiceError) as error:
        await journal.begin_attempt(invocation.id, "native-call", kind="tool")
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT


async def test_invocation_cannot_finish_while_an_attempt_is_active(execution):
    _, journal, invocation, _ = execution
    await journal.begin_attempt(invocation.id, "active", kind="graph")
    with pytest.raises(ServiceError) as error:
        await journal.finish_invocation(invocation.id, "succeeded")
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT


async def test_phase_changes_are_visible_in_run_snapshot_and_events(app, execution):
    run, journal, _, _ = execution
    await journal.phase(
        run.id, 1, PhaseSummary(phase="verify", status="skipped", reason="No file changes.")
    )
    snapshot = await RunSnapshotService(app.state.connections.business).capture(run.id)
    assert snapshot.run.phases[0].status == "skipped"
    event = next(event for event in await events(app, run.id) if event.type == "phase.change")
    assert_design_schema("PhaseEvent", event.model_dump(mode="json"))
    assert event.payload["reason"] == "No file changes."


async def test_replaying_phase_completion_preserves_details_without_duplicate_events(
    app, execution
):
    run, journal, _, _ = execution
    phase = PhaseSummary(phase="execute", status="completed", details={"source": "main_agent"})
    first = await journal.phase(run.id, 1, phase)
    assert first.phases[0].details["source"] == "main_agent"
    assert first.phases[0].details["timing"]["start_observed"] is False
    replay = await journal.phase(run.id, 1, phase)
    assert replay == first
    snapshot = await RunSnapshotService(app.state.connections.business).capture(run.id)
    assert snapshot.run.phases[0].details == first.phases[0].details
    emitted = [event for event in await events(app, run.id) if event.type == "phase.change"]
    assert len(emitted) == 1
    assert emitted[0].payload["details"] == first.phases[0].details


async def test_verification_round_zero_in_a_new_generation_preserves_previous_failures(
    app, execution
):
    run, journal, _, _ = execution
    current = await journal.phase(run.id, 1, PhaseSummary(phase="verify", status="failed"))
    inputs = RunInputService(journal.database)
    await inputs.submit(
        run.id,
        RunInputCreate(
            kind="steer",
            expected_generation=1,
            input={"content_blocks": [{"type": "text", "text": "Use the revised goal."}]},
        ),
        current.version,
        "new-goal",
    )
    await inputs.boundary(run.id, 1)
    await journal.phase(run.id, 2, PhaseSummary(phase="verify", status="completed"))
    snapshot = await RunSnapshotService(journal.database).capture(run.id)
    assert [(phase.generation, phase.iteration, phase.status) for phase in snapshot.run.phases] == [
        (1, 0, "failed"),
        (2, 0, "completed"),
    ]


async def test_invocation_snapshot_pages_remain_frozen_after_completion_and_event_expiry(
    app, execution
):
    run, journal, invocation, _ = execution
    child = await journal.begin_invocation(
        run.id, 1, "child", parent_id=invocation.id, kind="subagent"
    )
    snapshot = await RunSnapshotService(app.state.connections.business, page_size=1).capture(run.id)
    await journal.finish_invocation(child.id, "succeeded", "Finished child.")
    await app.state.events.prune(utc_now() + timedelta(seconds=1))
    url = urlsplit(snapshot.page_links["invocations"])
    start, body = await request(app, path=url.path, query=dict(parse_qsl(url.query)))
    frozen = json.loads(body)
    assert start["status"] == 200
    assert frozen["items"][0]["id"] == child.id
    assert frozen["items"][0]["status"] == "running"
    assert_design_schema("InvocationPage", frozen)
    start, body = await request(app, path=f"/api/v1/invocations/{child.id}")
    current = json.loads(body)
    assert_design_schema("Invocation", current)
    assert current["status"] == "succeeded"
    assert current["summary"] == "Finished child."
    assert any(key == b"etag" and value == b'"2"' for key, value in start["headers"])


async def test_public_attempt_page_preserves_retry_history_and_validates_design(app, execution):
    run, journal, invocation, _ = execution
    first = await journal.begin_attempt(invocation.id, "first", kind="model")
    await journal.finish_attempt(first.id, "failed")
    second = await journal.begin_attempt(invocation.id, "second", kind="model")
    start, body = await request(app, path=f"/api/v1/runs/{run.id}/attempts")
    page = json.loads(body)
    assert start["status"] == 200
    assert_design_schema("AttemptPage", page)
    assert [(item["id"], item["status"]) for item in page["items"]] == [
        (first.id, "failed"),
        (second.id, "running"),
    ]


async def test_attempt_order_follows_dispatch_order_when_wall_clock_moves_backward(
    app, execution, monkeypatch
):
    run, journal, invocation, _ = execution
    first = await journal.begin_attempt(invocation.id, "first", kind="model")
    await journal.finish_attempt(first.id, "failed")
    earlier = first.created_at - timedelta(hours=1)
    monkeypatch.setattr(
        "zeekagent.adapters.storage.internal.application.execution.utc_now", lambda: earlier
    )
    second = await journal.begin_attempt(invocation.id, "second", kind="model")
    _, body = await request(app, path=f"/api/v1/runs/{run.id}/attempts")
    assert [item["id"] for item in json.loads(body)["items"]] == [first.id, second.id]


async def test_public_reasoning_and_text_keep_distinct_blocks_through_final_projection(
    app, execution
):
    run, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "call", kind="model")
    await streams.open(attempt.id)
    partial = await streams.append(
        attempt.id,
        [
            fragment("reason", "Public reasoning", kind="reasoning"),
            fragment("text", "Answer", index=1),
        ],
    )
    await journal.finish_attempt(attempt.id, "succeeded")
    final = await streams.seal(
        attempt.id,
        [
            ContentBlock(type="reasoning", text="Public reasoning"),
            ContentBlock(type="text", text="Answer"),
        ],
    )
    assert [block.block_id for block in final.content_blocks] == [
        block.block_id for block in partial.content_blocks
    ]
    assert final.content_blocks[0].data is None
    emitted = await events(app, run.id)
    assert [event.type for event in emitted if event.type.endswith(".delta")] == [
        "reasoning.delta",
        "message.delta",
    ]
    assert all("reasoning_timing" not in event.payload for event in emitted)
    completed = next(event for event in emitted if event.type == "message.completed")
    assert_design_schema("MessageCompletedEvent", completed.model_dump(mode="json"))
    assert completed.payload["content_digest"] == final.content_digest


async def test_cancelled_stream_retains_partial_output_without_completing_the_run(app, execution):
    run, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "call", kind="model")
    await streams.open(attempt.id)
    await streams.append(attempt.id, [fragment("one", "Partial")])
    current = await app.state.runs.get(run.id)
    await app.state.runs.cancel(
        run.id,
        RunCancel(
            expected_version=current.version,
            expected_generation=1,
        ),
        current.version,
        "cancel",
    )
    await journal.finish_attempt(attempt.id, "cancelled")
    message = await streams.seal(attempt.id)
    assert message.status == "failed"
    assert message.content_blocks[0].text == "Partial"
    assert (await app.state.runs.get(run.id)).status == "cancelling"


@pytest.mark.parametrize("currency,expected", [(None, None), ("USD", 0.5)])
async def test_cost_aggregation_requires_a_known_currency(app, execution, currency, expected):
    run, journal, invocation, _ = execution
    attempt = await journal.begin_attempt(invocation.id, "cost", kind="model")
    await journal.finish_attempt(
        attempt.id,
        "succeeded",
        usage=Usage(total_tokens=5, cost_amount=0.5, currency=currency, source="provider"),
    )
    assert (await app.state.runs.get(run.id)).usage.cost_amount == expected


async def test_usage_survives_interleaved_invocations_unknown_usage_and_reopen(app, execution):
    run, journal, first, _ = execution
    second = await journal.begin_invocation(run.id, run.generation, "second")
    missing = await journal.begin_attempt(first.id, "missing", kind="model")
    await journal.finish_attempt(missing.id, "failed")
    known = Usage(
        input_tokens=4, total_tokens=7, cost_amount=0.5, currency="USD", source="provider"
    )
    measured = await journal.begin_attempt(second.id, "measured", kind="model")
    await journal.finish_attempt(measured.id, "succeeded", usage=known)
    await journal.finish_invocation(first.id, "waiting_input")
    await journal.reopen_invocation(first.id, run.id, run.generation)
    retry = await journal.begin_attempt(first.id, "retry", kind="model")
    await journal.finish_attempt(retry.id, "succeeded", usage=known)

    reads = ExecutionReads(journal.database)
    assert (await reads.invocation(first.id)).usage == Usage()
    assert (await reads.invocation(second.id)).usage == known
    assert (await app.state.runs.get(run.id)).usage == Usage()


async def test_usage_merges_tokens_independently_of_currency_and_estimation(app, execution):
    run, journal, invocation, _ = execution
    for n, (source, currency) in enumerate((("provider", "USD"), ("local_estimate", "EUR"))):
        attempt = await journal.begin_attempt(invocation.id, f"attempt:{n}", kind="model")
        await journal.finish_attempt(
            attempt.id,
            "succeeded",
            usage=Usage(
                input_tokens=5,
                output_tokens=None if n else 2,
                total_tokens=7,
                cost_amount=0.25,
                currency=currency,
                estimated=n == 1,
                source=source,
            ),
        )
    expected = Usage(input_tokens=10, total_tokens=14, source="local_estimate", estimated=True)
    assert (await app.state.runs.get(run.id)).usage == expected
    assert (await ExecutionReads(journal.database).invocation(invocation.id)).usage == expected
