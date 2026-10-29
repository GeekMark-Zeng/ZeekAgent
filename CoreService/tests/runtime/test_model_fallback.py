"""Native fallback preserves model identity and respects non-retryable service boundaries."""

import asyncio
import json

import httpx
import httpx2
import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse, ModelRetryMiddleware
from langchain.agents.structured_output import AutoStrategy, ProviderStrategy, ToolStrategy
from langchain_core.exceptions import ModelAPIError
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel

from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import binding, chat_stream
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import transient_model_error
from zeekagent.modules.execution.internal.runtime.model_fallback import SafeModelFallback
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture
async def fallback_service(tmp_path, monkeypatch):
    primary = binding("openai_chat").provider.model_dump(mode="json")
    primary["fallback_model_refs"] = ["backup/fallback"]
    backup = binding("openai_chat").provider.model_dump(mode="json")
    backup["name"] = "backup"
    backup["base_url"] = "https://backup.example/v1"
    backup["model_profiles"][0]["name"] = "fallback"
    document = {
        "settings": {"default_model_ref": "test/test-model"},
        "providers": {
            "test": {"enabled": True, "definition": primary},
            "backup": {"enabled": True, "definition": backup},
        },
    }
    path = tmp_path / "config.yaml"
    path.write_text(json.dumps(document), encoding="utf-8")
    calls = []
    failures = {"test-model": 500, "fallback": 0}
    after_primary = None

    async def respond(request):
        data = json.loads(request.content)
        if "task_constraint" in json.dumps(data.get("response_format", {})):
            from tests.runtime.test_intent_pipeline import decision, json_stream

            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(decision("question")),
            )
        calls.append(data["model"])
        if data["model"] == "test-model" and after_primary is not None:
            await after_primary()
        status = failures[data["model"]]
        if status:
            return httpx2.Response(
                status, json={"error": {"message": "Unavailable", "type": "server_error"}}
            )
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=chat_stream().replace("test-model", data["model"]),
        )

    monkeypatch.setattr(
        "zeekagent.modules.agent.internal.runtime.driver.model_retry_middleware",
        lambda: ModelRetryMiddleware(
            max_retries=3,
            initial_delay=0,
            jitter=False,
            retry_on=transient_model_error,
            on_failure="error",
        ),
    )
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            session = (
                await seed_session(
                    client,
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                    headers={"Idempotency-Key": "session"},
                )
            ).json()

            def on_primary(callback):
                nonlocal after_primary
                after_primary = callback

            yield app, client, session["id"], calls, failures, on_primary


async def test_fallback_follows_primary_retries_and_records_the_selected_model(fallback_service):
    _, client, session_id, calls, _, _ = fallback_service
    accepted = (await create_turn(client, session_id, "fallback")).json()
    final = await wait_status(client, accepted["run_id"], {"succeeded", "failed", "paused"})
    assert final["status"] == "succeeded"
    assert calls == ["test-model"] * 4 + ["fallback"]
    attempts = (await client.get(f"/api/v1/runs/{final['id']}/attempts")).json()["items"]
    model_attempts = [item for item in attempts if item["kind"] == "model"]
    assert [item["model_ref"] for item in model_attempts] == ["test/test-model"] * 4 + [
        "backup/fallback"
    ]
    assert [item["status"] for item in model_attempts] == ["failed"] * 4 + ["succeeded"]
    assert final["usage"]["total_tokens"] is None


async def test_nonretryable_provider_error_does_not_dispatch_a_fallback(fallback_service):
    _, client, session_id, calls, failures, _ = fallback_service
    failures["test-model"] = 401
    accepted = (await create_turn(client, session_id, "denied")).json()
    final = await wait_status(client, accepted["run_id"], {"succeeded", "failed", "paused"})
    assert final["status"] == "failed"
    assert calls == ["test-model"]


async def test_live_provider_revocation_blocks_retries_and_fallbacks(fallback_service):
    app, client, session_id, calls, _, on_primary = fallback_service

    async def revoke():
        path = app.state.settings.data_dir / "config.yaml"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["providers"]["test"]["enabled"] = False
        path.write_text(json.dumps(document), encoding="utf-8")

    on_primary(revoke)
    accepted = (await create_turn(client, session_id, "revoke")).json()
    final = await wait_status(client, accepted["run_id"], {"failed", "paused"})
    assert final["status"] == "failed"
    assert calls == ["test-model"]


async def test_all_transient_model_failures_pause_for_user_recovery(fallback_service):
    _, client, session_id, calls, failures, _ = fallback_service
    failures["fallback"] = 500
    accepted = (await create_turn(client, session_id, "all-failed")).json()
    final = await wait_status(client, accepted["run_id"], {"failed", "paused"})
    assert final["status"] == "paused"
    assert calls == ["test-model"] * 4 + ["fallback"] * 4


async def test_fallback_profile_and_order_are_frozen_before_model_dispatch(fallback_service):
    app, client, session_id, calls, _, on_primary = fallback_service

    async def edit_next_turn_configuration():
        path = app.state.settings.data_dir / "config.yaml"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["providers"]["test"]["definition"]["fallback_model_refs"] = []
        document["providers"]["backup"]["definition"]["model_profiles"] = []
        path.write_text(json.dumps(document), encoding="utf-8")

    on_primary(edit_next_turn_configuration)
    accepted = (await create_turn(client, session_id, "frozen-fallback")).json()
    final = await wait_status(client, accepted["run_id"], {"succeeded", "failed", "paused"})
    assert final["status"] == "succeeded"
    assert calls == ["test-model"] * 4 + ["fallback"]


class Answer(BaseModel):
    answer: str


@pytest.mark.parametrize(
    "requirement", ["image", "image_mime", "tools", "provider_output", "tool_output", "auto_output"]
)
async def test_incompatible_fallbacks_are_skipped_before_dispatch(requirement):
    primary = FakeListChatModel(responses=["unused"])
    incompatible = FakeListChatModel(
        responses=["unused"],
        profile={
            "image_inputs": requirement == "image_mime",
            "tool_calling": False,
            "structured_output": False,
        },
    )
    compatible = FakeListChatModel(
        responses=["unused"],
        profile={"image_inputs": True, "tool_calling": True, "structured_output": True},
    )
    options = {}
    messages = [HumanMessage(content="Hello")]
    if requirement in {"image", "image_mime"}:
        messages = [
            HumanMessage(
                content=[{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]
            )
        ]
    elif requirement == "tools":
        options["tools"] = [{"name": "read", "parameters": {"type": "object"}}]
    else:
        options["response_format"] = {
            "provider_output": ProviderStrategy,
            "tool_output": ToolStrategy,
            "auto_output": AutoStrategy,
        }[requirement](Answer)
    request = ModelRequest(model=primary, messages=messages, **options)
    called = []

    async def handler(current):
        called.append(current.model)
        if current.model is primary:
            raise ModelAPIError("Unavailable")
        return ModelResponse(result=[AIMessage(content="Okay")])

    result = await SafeModelFallback(
        incompatible,
        compatible,
        image_types={id(incompatible): ["image/jpeg"], id(compatible): ["image/png"]},
    ).awrap_model_call(request, handler)
    assert called == [primary, compatible]
    assert result.result[0].content == "Okay"


async def test_cancellation_does_not_invoke_any_fallback():
    primary = FakeListChatModel(responses=["unused"])
    backup = FakeListChatModel(responses=["unused"])
    called = []

    async def handler(request):
        called.append(request.model)
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await SafeModelFallback(backup).awrap_model_call(
            ModelRequest(model=primary, messages=[HumanMessage(content="Hello")]), handler
        )
    assert called == [primary]


async def test_retryable_storage_error_cannot_trigger_another_model():
    primary = FakeListChatModel(responses=["unused"])
    backup = FakeListChatModel(responses=["unused"])
    called = []

    async def handler(request):
        called.append(request.model)
        if request.model is primary:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Storage could not publish the result.",
                503,
                retryable=True,
            )
        return ModelResponse(result=[AIMessage(content="Unexpected fallback")])

    with pytest.raises(ServiceError):
        await SafeModelFallback(backup).awrap_model_call(
            ModelRequest(model=primary, messages=[HumanMessage(content="Hello")]), handler
        )
    assert called == [primary]
