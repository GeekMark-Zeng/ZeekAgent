"""Live API orchestration uses durable run state and does not manufacture successes."""

import json
import shutil

import httpx
import pytest

from tests.api.test_run_execution import running_service as running_service
from tests.api.test_session_starts import wait_job
from tests.integration.test_models import chat_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.evaluation.runners.runner import Runner, local_url, run_suite
from zeekagent.evaluation.scoring.reports import compare
from zeekagent.evaluation.suites.cases import CASES


async def test_real_service_greeting_is_graded_and_context_is_recorded(running_service, tmp_path):
    _, client, probe, _ = running_service
    # The title may run concurrently; route its fixture by purpose, not arrival order.
    probe.outputs.append(chat_stream())
    probe.title_output = json_stream({"title": "Greeting"})
    report = await run_suite(
        Runner(client, "test/test-model", 30),
        tmp_path / "eval",
        ["greeting"],
        1,
        "test",
        "mock model only",
    )
    result = report["results"][0]
    assert result["status"] == "succeeded", result
    assert result["passed"] is True, result
    assert result["storage_mode"] == "workspace"
    assert result["tool_calls"] == 0
    assert result["model_calls"] == 1
    assert result["usage"]["total_tokens"] == 5
    assert result["context"]["model_ref"] == "test/test-model"
    assert any(
        item["code"] == "context_token_estimate" for item in result["context"]["diagnostics"]
    )
    title = await wait_job(client, result["title_job_id"])
    assert title["status"] == "succeeded", title
    assert len(probe.requests) == 2
    assert title["result"]["usage"]["total_tokens"] is None
    assert json.loads((tmp_path / "eval/progress.json").read_text())["results"] == [result]


@pytest.mark.parametrize("state", ["waiting_approval", "running"])
async def test_blocked_or_timed_out_run_is_cancelled_without_approval(tmp_path, state):
    original, candidate = tmp_path / "original", tmp_path / "candidate"
    calls = []
    cancelled = False

    async def handle(request):
        nonlocal cancelled
        calls.append((request.method, request.url.path))
        path = request.url.path
        if path.endswith("/workspaces"):
            shutil.copytree(original, candidate)
            return httpx.Response(201, json={"id": "w"})
        if path.endswith("/sessions"):
            assert "input" in json.loads(request.content)
            return httpx.Response(
                201,
                json={
                    "session": {"id": "s", "working_copy_id": "c"},
                    "run": {"run_id": "r"},
                },
            )
        if path.endswith("/sessions/s"):
            return httpx.Response(200, json={"id": "s", "working_copy_id": "c"})
        if path.endswith("/working-copies/c"):
            return httpx.Response(
                200,
                json={
                    "session_id": "s",
                    "workspace_id": "w",
                    "status": "ready",
                    "root_path": str(candidate),
                },
            )
        if path.endswith("/cancel"):
            assert request.headers["If-Match"] == '"2"'
            assert json.loads(request.content)["expected_generation"] == 1
            cancelled = True
            return httpx.Response(202, json={"run_id": "r"})
        return httpx.Response(
            200, json={"status": "cancelled" if cancelled else state, "version": 2, "generation": 1}
        )

    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8765", transport=httpx.MockTransport(handle)
    ) as client:
        result = await Runner(client, "p/m", 0.4).run_case(CASES["greeting"], original, 1)
    assert result["passed"] is False
    assert result["cleanup"] == "cancelled"
    assert cancelled
    assert all("approval" not in path for _, path in calls)
    assert "grading" not in result


async def test_attempt_pagination_keeps_snapshot_and_deduplicates():
    async def handle(request):
        if "cursor" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "items": [{"id": "a", "kind": "model"}],
                    "next_cursor": "next",
                    "snapshot_cursor": "snapshot",
                },
            )
        assert request.url.params["snapshot_cursor"] == "snapshot"
        return httpx.Response(
            200,
            json={
                "items": [{"id": "a", "kind": "model"}, {"id": "b", "kind": "tool"}],
                "next_cursor": None,
            },
        )

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(handle)
    ) as client:
        assert [item["id"] for item in await Runner(client, "p/m").attempts("r")] == ["a", "b"]


async def test_changed_source_fixture_is_rejected_before_session_dispatch(tmp_path):
    original = tmp_path / "original"
    calls = []

    async def handle(request):
        calls.append(request.url.path)
        assert request.url.path.endswith("/workspaces")
        (original / "USER_NOTES.md").unlink()
        return httpx.Response(201, json={"id": "w"})

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(handle)
    ) as client:
        result = await Runner(client, "p/m").run_case(CASES["greeting"], original, 1)
    assert result["status"] == "invalid_fixture"
    assert result["passed"] is False
    assert calls == ["/api/v1/workspaces"]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://127.0.0.1/a",
        "http://user:secret@localhost",
        "http://localhost?key=x",
    ],
)
def test_nonlocal_or_credentialed_origin_is_rejected(url):
    with pytest.raises(ValueError):
        local_url(url)


def report(passed, usage=None):
    return {
        "suite": "zeek.coding-eval/1",
        "cases": ["greeting"],
        "repeats": 1,
        "model_ref": "p/m",
        "conditions": "same",
        "evaluation_mode": "trusted_local",
        "results": [
            {
                "case": "greeting",
                "repeat": 1,
                "passed": passed,
                "status": "succeeded",
                "usage": usage,
                "elapsed_seconds": 1,
            }
        ],
    }


def test_comparison_preserves_unknown_usage_and_detects_incomparable_trials():
    before, after = report(False), report(True, {"total_tokens": 20})
    comparison = compare(before, after)
    assert comparison["baseline_passed"] == 0
    assert comparison["enhanced_passed"] == 1
    assert comparison["rows"][0]["total_tokens_delta"] is None
    after["conditions"] = "different effort"
    with pytest.raises(ValueError, match="conditions"):
        compare(before, after)
    after["conditions"] = "same"
    after["results"].append(after["results"][0])
    with pytest.raises(ValueError, match="duplicate"):
        compare(before, after)


@pytest.mark.parametrize("invalid", ["string_boolean", "unfinished_success", "zero_trials"])
def test_comparison_rejects_invalid_success_or_empty_reports(invalid):
    candidate = report(True)
    if invalid == "string_boolean":
        candidate["results"][0]["passed"] = "false"
    elif invalid == "unfinished_success":
        candidate["results"][0]["status"] = "running"
    else:
        candidate["repeats"] = 0
        candidate["results"] = []
    with pytest.raises(ValueError):
        compare(candidate, candidate)
