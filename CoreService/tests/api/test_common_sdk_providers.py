"""Common native providers preserve public configuration and discovery job contracts."""

from uuid import uuid4

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_provider_tests import wait_job
from tests.api.test_providers import create
from tests.api.test_providers import provider_service as provider_service
from tests.api.test_run_execution import wait_status
from tests.integrations.cohere_responses import cohere_response
from tests.integrations.test_common_sdk_models import (
    CLIENT_SDKS,
    COMMON,
    EXPANDED_SDKS,
    native_response,
    selected_sdk,
)
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_models import chat_stream
from tests.integrations.test_sdk_models import isolate_sdk_storage
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app

PUBLIC_REASONING_SDKS = {
    "chatqwen",
    "chatqwq",
    "chatcerebras",
    "chatnebius",
    "chatsambanova",
    "chatupstage",
    "chatmistralai",
    "chatbaseten",
    "chatclovax",
    "chatnvidia",
    "chataimlapi",
    "chatcrusoe",
    "chatfeatherlessai",
    "chatdoubleword",
    *EXPANDED_SDKS,
    *CLIENT_SDKS,
    "modelscopechatendpoint",
    "chatinterfaze",
    "chatwriter",
    "chatyutorinavigator",
    "chathuggingface",
    "chatlitellm",
    "chatcohere",
    "chatai21",
    "chatpipeshift",
    "chatcloudflareworkersai",
    "chatgradient",
    "chatalephantai",
    "chatparallel",
    "chatkserve",
    "chatpredictionguard",
    "chatxinference",
    "chatdiffbot",
    "chatseekrflow",
    "azureaichatcompletionsmodel",
    "chatdatabricks",
    "chatabso",
}


@pytest.mark.parametrize("identifier", COMMON)
async def test_common_configuration_roundtrips_and_rejects_protocol_substitution(
    provider_service, identifier
):
    app, client = provider_service
    value = selected_sdk(identifier, "sdk_" + "a" * 64).provider.model_dump(mode="json")
    created = await create(client, definition=value)
    assert created.status_code == 201, created.text
    assert created.json()["definition"] == value
    assert_design_schema("Provider", created.json())
    assert any(d["code"] == "sdk_runtime_unavailable" for d in created.json()["diagnostics"])
    invalid = {**value, "protocol": "anthropic_messages"}
    updated = await client.patch(
        created.headers["Location"],
        json={"definition": invalid},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert updated.status_code == 422
    assert (await client.get(created.headers["Location"])).json()["definition"] == value


@pytest.mark.parametrize(
    "protocol",
    [
        "google_genai",
        "ollama_chat",
        "cohere_chat",
        "contextual_generate",
        "runpod_jobs",
        "kinetica_sql",
        "google_vertex",
        "anthropic_vertex",
        "bedrock_converse",
    ],
)
async def test_native_protocol_cannot_use_an_unregistered_custom_sdk(provider_service, protocol):
    app, client = provider_service
    value = selected_sdk("chatgroq", "sdk_" + "a" * 64).provider.model_dump(mode="json")
    value.update(protocol=protocol, integration_id=None, sdk_runtime_ref=None)
    response = await create(client, definition=value)
    assert response.status_code == 422
    assert (await client.get("/api/v1/providers")).json()["items"] == []


@pytest.mark.parametrize(
    "common_sdk", ["chatgooglegenerativeai", "chatollama", "chatgroq"], indirect=True
)
async def test_new_native_protocol_runs_and_discovers_through_http_jobs(
    common_sdk, tmp_path, monkeypatch
):
    root, identifier, reference = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        if request.method == "GET":
            if identifier == "chatgooglegenerativeai":
                assert request.url.path == "/v1beta/models"
                return httpx2.Response(200, json={"models": [{"name": "models/discovered"}]})
            if identifier == "chatollama":
                assert request.url.path == "/api/tags"
                return httpx2.Response(200, json={"models": [{"model": "discovered:latest"}]})
            assert request.url.path == "/v1/openai/v1/models"
            return httpx2.Response(200, json={"data": [{"id": "discovered", "object": "model"}]})
        return native_response(identifier)

    isolate_sdk_storage(monkeypatch, root)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    unique = uuid4().hex
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            definition = selected_sdk(identifier, reference).provider.model_dump(mode="json")
            definition["name"] = "sdk-" + unique
            definition["model_profiles"][0]["context_window_tokens"] = (
                16384 + definition["model_profiles"][0]["max_output_tokens"]
            )
            provider = await create(client, key=unique, definition=definition)
            assert provider.status_code == 201, provider.text
            assert provider.json()["diagnostics"] == []
            name = definition["model_profiles"][0]["name"]
            session = await seed_session(
                client,
                headers={"Idempotency-Key": unique},
                json={
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "model_ref": provider.json()["id"] + "/" + name,
                },
            )
            assert session.status_code == 201, session.text
            turn = await client.post(
                f"/api/v1/sessions/{session.json()['id']}/turns",
                headers={"Idempotency-Key": unique},
                json={"input": {"content_blocks": [{"type": "text", "text": "Hello"}]}},
            )
            assert turn.status_code == 202, turn.text
            finished = await wait_status(
                client,
                turn.json()["run_id"],
                {"succeeded", "failed", "paused", "recovery_required"},
            )
            assert finished["status"] == "succeeded", finished
            assert finished["usage"]["total_tokens"] == 5
            context = await client.get(f"/api/v1/sessions/{session.json()['id']}/context")
            assert context.status_code == 200 and context.json()["reasoning_effort"] == "high"
            assert_design_schema("Context", context.json())
            discovery = await client.post(
                f"/api/v1/providers/{provider.json()['id']}/models/discover",
                json={},
                headers={"Idempotency-Key": unique},
            )
            assert discovery.status_code == 202, discovery.text
            job = await wait_job(client, discovery.json()["job_id"])
            assert job["status"] == "succeeded", job
            models = await client.get(f"/api/v1/providers/{provider.json()['id']}/models")
            assert any(m.get("kind") == "discovered" for m in models.json()["items"])
            assert len(sent) == 2


@pytest.mark.parametrize(
    "common_sdk,protocol",
    [
        ("chatfireworks", "openai_chat"),
        ("chattogether", "openai_chat"),
        ("chatxai", "openai_chat"),
        ("chatperplexity", "openai_chat"),
        ("chatperplexity", "openai_responses"),
        ("chatcerebras", "openai_chat"),
        ("chatnebius", "openai_chat"),
        ("chatsambanova", "openai_chat"),
        ("chatupstage", "openai_chat"),
        ("chatmistralai", "openai_chat"),
        ("chatbaseten", "openai_chat"),
        ("chatclovax", "openai_chat"),
        ("chatnvidia", "openai_chat"),
        ("chataimlapi", "openai_chat"),
        ("chatcrusoe", "openai_chat"),
        ("chatfeatherlessai", "openai_chat"),
        ("chatdoubleword", "openai_chat"),
        ("modelscopechatendpoint", "openai_chat"),
        ("chatinterfaze", "openai_chat"),
        ("chatwriter", "openai_chat"),
        ("chatyutorinavigator", "openai_chat"),
        ("chathuggingface", "openai_chat"),
        ("chatlitellm", "openai_chat"),
        ("chatcohere", "cohere_chat"),
        ("chatai21", "openai_chat"),
        ("chatpipeshift", "openai_chat"),
        ("chatcloudflareworkersai", "openai_chat"),
        ("chatgradient", "openai_chat"),
        ("chatalephantai", "openai_chat"),
        ("chatparallel", "openai_chat"),
        ("chatkserve", "openai_chat"),
        ("chatpredictionguard", "openai_chat"),
        ("chatxinference", "openai_chat"),
        ("chatdiffbot", "openai_chat"),
        ("chatqwen", "openai_chat"),
        ("chatqwq", "openai_chat"),
        ("chatseekrflow", "openai_chat"),
        ("azureaichatcompletionsmodel", "openai_chat"),
        ("chatdatabricks", "openai_chat"),
        ("chatabso", "openai_chat"),
        *((identifier, "openai_chat") for identifier in EXPANDED_SDKS + CLIENT_SDKS),
    ],
    indirect=["common_sdk"],
)
async def test_partner_sdk_completes_http_run_and_captures_native_context(
    common_sdk, protocol, tmp_path, monkeypatch
):
    root, identifier, reference = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        if request.method == "GET":
            if identifier == "chatcloudflareworkersai":
                assert request.url.path == "/client/v4/accounts/" + "a" * 32 + "/ai/models/search"
                return httpx2.Response(
                    200,
                    json={
                        "success": True,
                        "result": [{"name": "discovered"}],
                        "result_info": {"page": 1, "total_pages": 1},
                    },
                )
            if identifier == "chatcohere":
                assert request.url.path == "/v1/models"
                return httpx2.Response(200, json={"models": [{"name": "discovered"}]})
            if identifier == "chatwriter":
                assert request.url.path == "/v1/models"
                return httpx2.Response(
                    200, json={"models": [{"id": "discovered", "name": "Discovered model"}]}
                )
            assert request.url.path == (
                "/v1/flow/pt-models"
                if identifier == "chatseekrflow"
                else "/v1/solar/models"
                if identifier == "chatupstage"
                else "/v1/openai/models"
                if identifier == "chatclovax"
                else "/v1/models"
            )
            return httpx2.Response(200, json={"data": [{"id": "discovered", "object": "model"}]})
        if identifier == "chatperplexity" and protocol == "openai_chat":
            return httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text=chat_stream()
            )
        if identifier == "chatcohere":
            return cohere_response(reasoning="Public API reasoning")
        response = native_response(identifier)
        if identifier == "chatabso":
            raw = response.json()
            raw["choices"][0]["message"]["reasoning_content"] = "Public API reasoning"
            return httpx2.Response(200, json=raw)
        if identifier == "chatmistralai":
            return httpx2.Response(
                200,
                headers=response.headers,
                text=response.text.replace(
                    '"content": "Hello"',
                    '"content": [{"type": "thinking", "thinking": '
                    '[{"type": "text", "text": "Public API reasoning"}]}, '
                    '{"type": "text", "text": "Hello"}]',
                ),
            )
        if identifier == "chatinterfaze":
            return httpx2.Response(
                200,
                headers=response.headers,
                text=response.text.replace(
                    '"choices": [', '"reasoning": "Public API reasoning", "choices": [', 1
                ),
            )
        if identifier in PUBLIC_REASONING_SDKS:
            field = (
                "reasoning"
                if identifier in {"chatcerebras", "chatsambanova"}
                else "reasoning_content"
            )
            return httpx2.Response(
                200,
                headers=response.headers,
                text=response.text.replace(
                    '"content": "Hello"', f'"content": "Hello", "{field}": "Public API reasoning"'
                ),
            )
        if identifier == "chatperplexity":
            return httpx2.Response(
                200,
                headers=response.headers,
                text=response.text.replace(
                    '"output": [',
                    '"reasoning_steps": [{"text": "Public API reasoning"}], "output": [',
                ),
            )
        return response

    isolate_sdk_storage(monkeypatch, root)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            definition = selected_sdk(identifier, reference).provider.model_dump(mode="json")
            definition["protocol"] = protocol
            if identifier == "chatperplexity" and protocol == "openai_chat":
                definition["model_profiles"][0].update(name="sonar-pro", tool_calling=False)
            created = await create(client, key="partner", definition=definition)
            assert created.status_code == 201 and created.json()["diagnostics"] == [], created.text
            assert_design_schema("Provider", created.json())
            session = (
                await seed_session(
                    client,
                    headers={"Idempotency-Key": "session"},
                    json={
                        "workspace_id": None,
                        "execution_mode": "trusted_local",
                        "model_ref": created.json()["id"]
                        + "/"
                        + definition["model_profiles"][0]["name"],
                    },
                )
            ).json()
            accepted = await client.post(
                f"/api/v1/sessions/{session['id']}/turns",
                headers={"Idempotency-Key": "turn"},
                json={"input": {"content_blocks": [{"type": "text", "text": "Hello"}]}},
            )
            assert accepted.status_code == 202, accepted.text
            run = await wait_status(
                client,
                accepted.json()["run_id"],
                {"succeeded", "failed", "paused", "recovery_required"},
                timeout_seconds=30,
            )
            assert run["status"] == "succeeded", run
            assert run["usage"]["total_tokens"] == 5 and len(sent) == 1
            context = (await client.get(f"/api/v1/sessions/{session['id']}/context")).json()
            assert_design_schema("Context", context)
            assert context["reasoning_effort"] == (
                "enabled" if identifier == "chatcohere" else "high"
            )
            assert context["max_output_tokens"] == 128
            assert context["model_ref"] == session["model_ref"]
            if (
                identifier == "chatperplexity" and protocol == "openai_responses"
            ) or identifier in PUBLIC_REASONING_SDKS:
                history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()[
                    "items"
                ]
                assert any(
                    block["type"] == "reasoning" and "Public API reasoning" in block["text"]
                    for message in history
                    for block in message["content_blocks"]
                )
            expected = (
                "/v1/responses"
                if protocol == "openai_responses"
                else (
                    "/v1/inference/chat/completions"
                    if identifier == "chatseekrflow"
                    else "/inference/v1/chat/completions"
                    if identifier == "chatfireworks"
                    else "/chat/completions"
                    if identifier == "chatperplexity"
                    else "/v2/chat"
                    if identifier == "chatcohere"
                    else "/v1/chat"
                    if identifier == "chatwriter"
                    else "/v1/solar/chat/completions"
                    if identifier == "chatupstage"
                    else "/v1/openai/chat/completions"
                    if identifier == "chatclovax"
                    else "/v1/chat/completions"
                )
            )
            if identifier == "chatcloudflareworkersai":
                expected = "/client/v4/accounts/" + "a" * 32 + "/ai/v1/chat/completions"
            assert sent[0].url.path == expected
            if identifier in PUBLIC_REASONING_SDKS:
                discovery = await client.post(
                    f"/api/v1/providers/{created.json()['id']}/models/discover",
                    json={},
                    headers={"Idempotency-Key": "discovery"},
                )
                assert discovery.status_code == 202, discovery.text
                job = await wait_job(client, discovery.json()["job_id"])
                assert job["status"] == "succeeded", job
                models = (
                    await client.get(f"/api/v1/providers/{created.json()['id']}/models")
                ).json()
                assert any(item.get("kind") == "discovered" for item in models["items"])
                if identifier == "chatwriter":
                    found = next(
                        item for item in models["items"] if item.get("kind") == "discovered"
                    )
                    assert found["name"] == "discovered"
                    assert found["display_name"] == "Discovered model"
                assert len(sent) == 2
