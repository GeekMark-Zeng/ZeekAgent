"""The local usage drill-down shares run visibility and disjoint journal partitions."""

import json

import httpx

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_events import seed_run
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute
from zeekagent.domain.runs import Usage
from zeekagent.modules.storage.api.run_metrics import run_metrics
from zeekagent.modules.storage.internal.application.context_history import ContextHistoryQueries
from zeekagent.modules.storage.internal.application.execution import ExecutionJournal


async def measured(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    journal = ExecutionJournal(app.state.connections.business)
    main = await journal.begin_invocation(run.id, 1, "main")
    child = await journal.begin_invocation(run.id, 1, "child", kind="subagent", parent_id=main.id)
    for key, owner, tokens in [("a", main, 23), ("b", child, 7), ("c", main, 5)]:
        attempt = await journal.begin_attempt(owner.id, key, kind="model")
        await journal.finish_attempt(
            attempt.id,
            "succeeded",
            usage=Usage(
                input_tokens=tokens, output_tokens=2, total_tokens=tokens + 2, source="provider"
            ),
        )
    return run, main, child


async def test_actor_and_activity_do_not_double_count_provider_totals(app):
    run, _, _ = await measured(app)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1"
    ) as client:
        response = await client.get(f"/api/v1/runs/{run.id}/metrics")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert_design_schema("RunMetrics", data)
    assert data["requests"] == 3
    assert data["usage"]["total_tokens"] == 41
    assert data["actor"]["child"]["input_tokens"] == 7
    assert data["actor"]["main"]["input_tokens"] == 28
    assert data["activity"]["unknown"]["input_tokens"] == 35
    assert data["actor"]["main"]["cache_read_tokens"] is None
    assert data["latest_input"] == {}


async def test_one_unreported_attempt_preserves_only_reported_subtotals(app):
    run, main, _ = await measured(app)
    journal = ExecutionJournal(app.state.connections.business)
    attempt = await journal.begin_attempt(main.id, "missing-receipt", kind="model")
    await journal.finish_attempt(attempt.id, "failed", usage=Usage())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1"
    ) as client:
        response = await client.get(f"/api/v1/runs/{run.id}/metrics")
        response.raise_for_status()
        data = response.json()
    assert data["requests"] == 4
    assert data["usage"]["total_tokens"] is None
    assert data["partial_usage"] == {
        "input_tokens": {"known_sum": 35, "reported_requests": 3},
        "output_tokens": {"known_sum": 6, "reported_requests": 3},
        "total_tokens": {"known_sum": 41, "reported_requests": 3},
    }
    assert data["actor"]["main"]["input_tokens"] is None
    assert data["actor"]["main"]["partial_usage"]["input_tokens"] == {
        "known_sum": 28,
        "reported_requests": 2,
    }
    assert not data["actor"]["child"].get("partial_usage")
    assert data["activity"]["unknown"]["partial_usage"] == data["partial_usage"]
    assert_design_schema("RunMetrics", data)


async def test_feedback_reports_only_local_calls_to_a_child(app):
    run, main, child = await measured(app)
    reads = ContextHistoryQueries(app.state.connections.business)
    usage, count, workers = await reads.resource_usage(run, child.id)
    assert (usage.input_tokens, count, workers) == (7, 1, None)
    usage, count, workers = await reads.resource_usage(run, main.id)
    assert (usage.input_tokens, count, workers) == (35, 3, 1)
    assert await reads.resource_usage(run, "not-a-child") is None


async def test_unavailable_task_does_not_expose_counters(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1"
    ) as client:
        response = await client.get("/api/v1/runs/unavailable/metrics")
    assert response.status_code == 404
    assert "input_tokens" not in response.text


async def test_actual_main_input_is_separate_from_usage_and_never_exposes_payloads(
    execution, tmp_path
):
    runs, *_ = execution
    session = await workspace_session(execution, tmp_path / "restricted")
    await execute(execution, session, mode="sim", actions=[[("read_file", {"path": "file.txt"})]])
    page = await runs.list_session_runs(session, limit=2, cursor=None, snapshot_cursor=None)
    metrics = await run_metrics(runs.database, page.items[0]["id"])
    assert metrics.harness_mode == "sim"
    assert metrics.latest_input["tool_result_tokens"] > 0
    assert metrics.latest_input["project_tokens"] > 0
    assert metrics.latest_input["tool_tokens"] > 0
    assert metrics.working_context["groups"] == 1
    assert metrics.working_context["reclaimable_sources"] > 0
    assert (
        metrics.working_context["reclaimable_sources"]
        == metrics.working_context["reclaimable_tokens_estimate"]
    )
    assert "reclaimable_discussion" not in metrics.working_context
    encoded = json.dumps(metrics.model_dump(mode="json"))
    assert not any(v in encoded for v in ("copy content", "restricted", "file.txt", "read_file"))
