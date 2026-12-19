"""Local speed measurements are bounded, scoped, and durable without stream duplication."""

from uuid import uuid4

import httpx
import httpx2
import pytest
from langchain_core.exceptions import (
    ModelAPIError,
    ModelConnectionError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from langchain_core.messages import AIMessage, HumanMessage

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_events import seed_run
from tests.integration.test_models import STREAMS, binding
from tests.runtime.test_graph_stream import execute
from tests.runtime.test_graph_stream import observed as observed
from zeekagent.adapters.engines.langgraph.execution.internal.application.output_rates import (
    OutputRateService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.output_measurement import (
    OutputMeasurements,
    output_measurements,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.output_rates import ModelOutputPerformance
from zeekagent.domain.runs import RunCancel, TurnCreate


def delta(value, index=0, kind="text-delta"):
    return {
        "event": "content-block-delta",
        "index": index,
        "delta": {"type": kind, "text" if kind == "text-delta" else "reasoning": value},
    }


def test_live_window_counts_content_not_chunks_and_decays_after_output_stops():
    now = [10.0]
    samples = OutputMeasurements(lambda: now[0])
    call = samples.start("attempt", "main", now[0])
    call.event({"event": "message-start"})
    now[0] = 11.0
    call.event(delta("abcd"))
    call.event(delta("efghijkl"))
    call.event(
        {
            "event": "content-block-finish",
            "index": 0,
            "content": {"type": "text", "text": "abcdefghijkl"},
        }
    )
    assert samples.rate({"main"}) == 1.0
    assert samples.rate({"child"}) == 0
    now[0] = 14.1
    assert samples.rate({"main"}) == 0
    result = call.finish(
        AIMessage(
            content="abcdefghijkl",
            usage_metadata={
                "input_tokens": 1,
                "output_tokens": 8,
                "total_tokens": 9,
            },
        )
    )
    assert result.first_output_ms == 1000
    assert result.first_text_ms == 1000
    assert result.output_tokens == 8 and result.observed_output_tokens == 3
    assert result.source == "provider"


def test_reasoning_and_tool_snapshots_are_counted_once_and_text_has_its_own_latency():
    now = [0.0]
    samples = OutputMeasurements(lambda: now[0])
    call = samples.start("attempt", "main", 0)
    now[0] = 1
    call.event(delta("think...", kind="reasoning-delta"))
    call.event(
        {
            "event": "content-block-start",
            "index": 1,
            "content": {"type": "tool_call", "id": "call", "name": "write", "args": {}},
        }
    )
    call.event(
        {
            "event": "content-block-delta",
            "index": 1,
            "delta": {"type": "block-delta", "fields": {"type": "tool_call", "args": "1234"}},
        }
    )
    call.event(
        {
            "event": "content-block-finish",
            "index": 1,
            "content": {"type": "tool_call", "args": "1234"},
        }
    )
    now[0] = 2
    call.event(delta("done", index=2))
    result = call.finish()
    assert result.output_tokens == 4 and result.source == "local_estimate"
    assert result.first_output_ms == 1000 and result.first_text_ms == 2000
    assert call.finish() == result


def test_no_output_or_final_usage_is_unknown_instead_of_zero_speed():
    samples = OutputMeasurements(lambda: 2)
    result = samples.start("attempt", "main", 1).finish()
    assert result.output_tokens is None and result.source == "unavailable"
    assert result.first_output_ms is None


@pytest.mark.parametrize("protocol", list(STREAMS))
async def test_native_protocol_records_one_final_measurement(app, observed, protocol):
    run, observer, projection = observed

    async def authorize(binding):
        pass

    factory = ModelFactory(
        app.state.credentials,
        authorize,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=STREAMS[protocol]().encode(),
            )
        ),
    )
    async with factory.open(binding(protocol), callbacks=[observer]) as model:
        await execute(app, run, model, projection)
    await app.state.runs.finish(run.id, run.generation, "succeeded")
    service = OutputRateService(observer.journal.database)
    rate = await service.get(run.id)
    assert rate.mode == "average" and rate.model_calls == 1
    assert rate.output_tokens == 1 and not rate.estimated and not rate.incomplete
    assert rate.tokens_per_second == pytest.approx(1000 / rate.model_duration_ms)
    assert not output_measurements(observer.journal.database).active
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1"
    ) as client:
        response = await client.get(f"/api/v1/runs/{run.id}/output-rate")
        attempts = (await client.get(f"/api/v1/runs/{run.id}/attempts")).json()["items"]
    measurement = next(item["output_performance"] for item in attempts if item["kind"] == "model")
    assert measurement["first_output_ms"] is not None
    assert measurement["observed_output_tokens"] > 0
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert_design_schema("OutputRate", response.json())
    assert response.json()["tokens_per_second"] == rate.tokens_per_second


async def test_average_is_weighted_across_attempts_and_keeps_child_separate(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    journal = ExecutionJournal(app.state.connections.business)
    main = await journal.begin_invocation(run.id, 1, "main")
    child = await journal.begin_invocation(run.id, 1, "child", kind="subagent", parent_id=main.id)
    for key, owner, tokens, duration in [
        ("a", main, 40, 1000),
        ("b", main, 60, 4000),
        ("c", child, 100, 1000),
    ]:
        attempt = await journal.begin_attempt(owner.id, key, kind="model")
        await journal.finish_attempt(
            attempt.id,
            "succeeded",
            output_performance=ModelOutputPerformance(
                duration_ms=duration, output_tokens=tokens, source="provider"
            ),
        )
    await journal.finish_invocation(child.id, "succeeded")
    service = OutputRateService(journal.database)
    assert (await service.get(run.id, child.id)).tokens_per_second == 100
    assert (await service.get(run.id)).mode == "realtime"
    await app.state.runs.finish(run.id, 1, "succeeded")
    result = await service.get(run.id)
    assert result.tokens_per_second == 20 and result.model_calls == 2
    # Fresh service reads durable summaries; it does not reconstruct stream fragments.
    fresh_database = Database(journal.database.engine)
    assert not output_measurements(fresh_database).active
    assert (await OutputRateService(fresh_database).get(run.id)).tokens_per_second == 20


async def cancel_run(app, run):
    current = await app.state.runs.get(run.id)
    await app.state.runs.cancel(
        run.id,
        RunCancel(expected_version=current.version, expected_generation=current.generation),
        current.version,
        "stop",
    )
    await app.state.runs.finish(run.id, run.generation, "cancelled")


async def test_partial_cancellation_keeps_estimate(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    journal = ExecutionJournal(app.state.connections.business)
    invocation = await journal.begin_invocation(run.id, 1, "main")
    observer = ModelObserver(journal, invocation.id)
    identifier = uuid4()
    await observer.on_chat_model_start({}, [[HumanMessage(content="Hello")]], run_id=identifier)
    await observer.on_stream_event(delta("abcdefgh"), run_id=identifier)
    await observer.finalize(cancelled=True)
    await cancel_run(app, run)
    rate = await OutputRateService(journal.database).get(run.id)
    assert rate.mode == "average" and rate.estimated
    assert rate.output_tokens == 2 and rate.tokens_per_second > 0


async def test_unmeasured_model_attempt_does_not_invent_average(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    journal = ExecutionJournal(app.state.connections.business)
    owner = await journal.begin_invocation(run.id, 1, "main")
    attempt = await journal.begin_attempt(owner.id, "interrupted", kind="model")
    await journal.finish_attempt(attempt.id, "cancelled")
    await cancel_run(app, run)
    rate = await OutputRateService(journal.database).get(run.id)
    assert rate.incomplete and rate.tokens_per_second is None


async def test_output_rate_rejects_an_agent_from_another_run(app, observed):
    run, observer, _ = observed
    queued = await app.state.runs.create_turn(
        run.session_id,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Another task"}]},
            busy_action="queue",
            development_action="continue",
            development_id=run.development_id,
        ),
        "another-task",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1"
    ) as client:
        result = await client.get(
            f"/api/v1/runs/{queued.body['run_id']}/output-rate",
            params={"invocation_id": observer.invocation_id},
        )
    assert result.status_code == 422
    assert "another run" in result.json()["error"]["message"]


async def test_model_activity_is_live_and_retry_feedback_does_not_create_history(app, observed):
    run, observer, _ = observed
    identifier = uuid4()
    await observer.on_chat_model_start({}, [[HumanMessage(content="Hello")]], run_id=identifier)
    service = OutputRateService(observer.journal.database)
    waiting = (await service.get(run.id)).model_activity
    assert waiting.state == "waiting"
    assert waiting.invocation_id == observer.invocation_id
    await observer.on_stream_event(delta("thinking", kind="reasoning-delta"), run_id=identifier)
    assert (await service.get(run.id)).model_activity.state == "receiving"
    log = EventLog(observer.journal.database)
    scope = EventScope(run_id=run.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    before = (await log.read(scope, cursor)).events
    observer.retry("request", 2, 3, ModelTimeoutError("Secret request and response details"))
    activity = (await service.get(run.id)).model_activity
    assert activity.state == "retrying"
    assert activity.reason == "timeout"
    assert (activity.retry_attempt, activity.max_retries) == (2, 3)
    assert "Secret" not in activity.model_dump_json()
    assert (await log.read(scope, cursor)).events == before
    assert (
        await OutputRateService(Database(observer.journal.database.engine)).get(run.id)
    ).model_activity is None
    observer.retry("request", 2, 3, None)
    assert (await service.get(run.id)).model_activity.state == "receiving"
    await observer.finalize(cancelled=True)
    assert (await service.get(run.id)).model_activity is None


async def test_child_retry_feedback_never_appears_in_main_or_another_child(app, observed):
    run, main, _ = observed
    journal = main.journal
    child = await journal.begin_invocation(
        run.id, 1, "child", kind="subagent", parent_id=main.invocation_id
    )
    sibling = await journal.begin_invocation(
        run.id, 1, "sibling", kind="subagent", parent_id=main.invocation_id
    )
    observer = ModelObserver(journal, child.id)
    observer.retry("child-request", 1, 3, ModelTimeoutError("Timeout"))
    service = OutputRateService(journal.database)
    assert (await service.get(run.id)).model_activity is None
    assert (await service.get(run.id, sibling.id)).model_activity is None
    assert (await service.get(run.id, child.id)).model_activity.retry_attempt == 1
    observer.retry("child-request", 1, 3, None)


async def test_paused_run_does_not_display_a_stale_in_memory_retry(app, observed):
    run, observer, _ = observed
    observer.retry("request", 3, 3, ModelTimeoutError("Timeout"))
    await app.state.runs.set_waiting(run.id, run.generation, "paused", "Request timed out")
    assert (await OutputRateService(observer.journal.database).get(run.id)).model_activity is None
    observer.retry("request", 3, 3, None)


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (ModelConnectionError, "connection"),
        (ModelAPIError, "service_unavailable"),
        (ModelRateLimitError, "rate_limited"),
    ],
)
async def test_external_retry_reason_is_specific_without_disclosing_provider_details(
    app, observed, failure, reason
):
    run, observer, _ = observed
    observer.retry("request", 4, 5, failure("Private provider details"))
    activity = (await OutputRateService(observer.journal.database).get(run.id)).model_activity
    assert activity.reason == reason
    assert (activity.retry_attempt, activity.max_retries) == (4, 5)
    assert "Private" not in activity.model_dump_json()
    observer.retry("request", 4, 5, None)
