"""Shared model windows reserve output for native calls, fallback and durable contexts."""

import asyncio
import json
from math import ceil

import httpx
import httpx2
import pytest
from langchain_core.messages import HumanMessage

from tests.api.test_run_execution import create_turn, wait_status
from tests.integration.test_models import STREAMS, binding
from tests.runtime.test_context_overflow_fallback import fallback_service as fallback_service
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.job_models import (
    JobModelObserver,
)
from zeekagent.adapters.engines.langgraph.ports.internal.runtime.context_limits import (
    estimate_input,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError
from zeekagent.service.bootstrap import create_app


@pytest.mark.parametrize("compatible", [True, False])
async def test_inflight_window_uses_only_compatible_plan_calibration(
    execution, tmp_path, monkeypatch, compatible
):
    from tests.integration.test_models import chat_stream, event
    from tests.runtime.test_delegation import transport
    from tests.runtime.test_file_tools import tool_stream, workspace_session
    from tests.runtime.test_intent_pipeline import decision, json_stream
    from zeekagent.adapters.engines.langgraph.context.internal.application.context_window import (
        SessionContextWindowService,
    )
    from zeekagent.adapters.storage.internal.application.contexts import ContextService

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def respond(payload):
        nonlocal calls
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        calls += 1
        if calls == 1:
            usage = event(
                {
                    "id": "tool_response",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": "test-model",
                    "choices": [],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
                }
            )
            return tool_stream([("read_file", {"path": "file.txt"})]).replace(
                "data: [DONE]\n\n", usage + "data: [DONE]\n\n"
            )
        entered.set()
        await release.wait()
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    task = asyncio.create_task(driver.execute(await runs.claim("calibrated-window")))
    try:
        await asyncio.wait_for(entered.wait(), 20)
        observed = await ContextService(runs.database).get(session_id=session)
        plan = next(
            item.details for item in observed.diagnostics if item.code == "context_compaction_plan"
        )
        assert plan["error_margin_tokens"] == ceil(plan["input_tokens"] * 0.01)
        if not compatible:
            monkeypatch.setattr(
                "zeekagent.adapters.engines.langgraph.context.internal.application.context_window.input_calibration_revision",
                lambda _: "updated-wire-format",
            )
        window = await SessionContextWindowService(runs.database, driver.settings).get(session)
        ratio = 0.01 if compatible else 0.03
        assert window.error_margin_tokens == ceil(window.estimated_input_tokens * ratio)
        assert calls == 2
    finally:
        release.set()
        await task
    assert (await runs.get(accepted.id)).status == "succeeded"


def window(profile, total, output):
    profile.pop("max_input_tokens", None)
    profile.update(context_window_tokens=total, max_output_tokens=output)


async def test_session_without_workspace_keeps_text_tasks_but_omits_file_pipeline(execution):
    runs, driver, session, requests, path, document = execution
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    window(profile, 16384 + 2048, 2048)
    path.write_text(json.dumps(document))
    run = await accept(runs, session)
    await driver.execute(await runs.claim("text-only"))
    final = await runs.get(run.id)
    assert final.status == "succeeded", final.reason
    (request,) = requests
    assert request.get("max_completion_tokens", request.get("max_tokens")) == 2048
    tools = {t["function"]["name"] for t in request["tools"]}
    assert {"ask_user", "read_artifact", "start_agent_task"} <= tools
    assert tools.isdisjoint(
        {
            "configure_module_pipeline",
            "get_module_pipeline",
            "publish_module_delivery",
            "accept_module_delivery",
            "repair_module_deliveries",
        }
    )


async def test_frozen_window_does_not_adopt_larger_capacity_after_turn_admission(execution):
    runs, driver, session, requests, path, document = execution
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    window(profile, 8192, 8191)
    path.write_text(json.dumps(document))
    run = await accept(runs, session)
    window(profile, 32768, 128)
    path.write_text(json.dumps(document))
    await driver.execute(await runs.claim("frozen-window"))
    assert (await runs.get(run.id)).status == "paused"
    assert requests == []
    saved = await runs.configuration(run.id)
    assert saved.model_binding.profile.context_window_tokens == 8192
    assert saved.model_binding.profile.input_token_limit == 1


@pytest.mark.parametrize("protocol", list(STREAMS))
@pytest.mark.parametrize("allowed", [True, False])
async def test_protocol_dispatch_and_observed_context_share_the_output_reservation(
    tmp_path, protocol, allowed
):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=STREAMS[protocol]()
        )

    definition = binding(protocol).provider.model_dump(mode="json")
    output = 128 if allowed else 8191
    capacity = 32768 if allowed else 8192
    window(definition["model_profiles"][0], capacity, output)
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {"default_model_ref": "test/test-model"},
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            session = (
                await seed_session(
                    client,
                    headers={"Idempotency-Key": "session"},
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                )
            ).json()
            accepted = (await create_turn(client, session["id"], "window")).json()
            final = await wait_status(client, accepted["run_id"], {"succeeded", "failed", "paused"})
            assert final["status"] == ("succeeded" if allowed else "paused"), final
            context = await client.get(f"/api/v1/sessions/{session['id']}/context")
            if not allowed:
                assert requests == [] and context.status_code == 404
                return
            assert len(requests) == 1 and context.status_code == 200
            assert context.json()["context_window_tokens"] == capacity
            assert context.json()["max_output_tokens"] == 128
            assert context.json()["max_input_tokens"] == capacity - output
            body = json.loads(requests[0].content)
            assert "context_window_tokens" not in body
            assert (
                next(
                    body[key]
                    for key in ("max_output_tokens", "max_completion_tokens", "max_tokens")
                    if key in body
                )
                == 128
            )


async def test_each_fallback_uses_its_own_context_window_and_output_reserve(fallback_service):
    app, client, session, calls, failures, _ = fallback_service
    path = app.state.settings.data_dir / "config.yaml"
    config = json.loads(path.read_text())
    # Leave room for the current tool catalog so the primary really reaches its API error.
    window(config["providers"]["test"]["definition"]["model_profiles"][0], 32768, 128)
    small = config["providers"]["backup"]["definition"]
    large = json.loads(json.dumps(small))
    window(small["model_profiles"][0], 8192, 8191)
    large.update(name="large", base_url="https://large.example/v1")
    large["model_profiles"][0]["name"] = "large-model"
    window(large["model_profiles"][0], 32768, 128)
    config["providers"]["large"] = {"enabled": True, "definition": large}
    config["providers"]["test"]["definition"]["fallback_model_refs"].append("large/large-model")
    failures["large-model"] = 0
    path.write_text(json.dumps(config))
    accepted = (await create_turn(client, session, "window-fallback")).json()
    # Include bounded retries and lazy candidate setup under parallel test load.
    final = await wait_status(
        client, accepted["run_id"], {"succeeded", "failed", "paused"}, timeout_seconds=20
    )
    assert final["status"] == "succeeded", final
    assert calls == ["test-model", "large-model"]
    context = (await client.get(f"/api/v1/sessions/{session}/context")).json()
    assert context["model_ref"] == "large/large-model"
    assert context["context_window_tokens"] == 32768 and context["max_input_tokens"] == 32640


async def test_structured_jobs_admit_the_exact_window_boundary_and_reject_overflow(execution):
    from uuid import uuid4

    runs, _, session, _, path, document = execution
    groups = [[HumanMessage(content="Exact boundary")]]
    estimate = estimate_input(groups, {}).total
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    window(profile, estimate + 128, 128)
    path.write_text(json.dumps(document))
    run = await accept(runs, session)
    observer = JobModelObserver(await runs.configuration(run.id))
    await observer.on_chat_model_start(
        {}, groups, run_id=uuid4(), metadata={"zeek_model_ref": "test/test-model"}
    )
    with pytest.raises(ServiceError) as rejected:
        await observer.on_chat_model_start(
            {},
            [[HumanMessage(content="x" * 1000)]],
            run_id=uuid4(),
            metadata={"zeek_model_ref": "test/test-model"},
        )
    assert rejected.value.details["max_input_tokens"] == estimate
    assert rejected.value.status_code == 413
