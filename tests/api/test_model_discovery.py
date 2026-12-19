"""Discovery preserves unknown capabilities and never rewrites execution profiles."""

import asyncio
import importlib
import json
from types import SimpleNamespace

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_provider_tests import wait_job
from tests.api.test_run_execution import create_turn
from tests.integration.test_common_sdk_models import selected_sdk
from tests.integration.test_models import binding
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.model_discovery import (
    observed_model,
)
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app


@pytest.mark.parametrize("created", [None, True, "not-a-date", "2026-01-01T12:00:00"])
def test_optional_invalid_catalog_dates_do_not_invalidate_the_model(created):
    model = observed_model(SimpleNamespace(id="candidate", created=created), "openai_chat")
    assert model.name == "candidate"
    assert model.created_at is None
    assert model.max_input_tokens is None and model.tool_calling is None


def test_openrouter_metadata_preserves_shared_capacity_and_explicit_parameter_support():
    model = observed_model(
        SimpleNamespace(
            id="vendor/exact",
            context_length=64000,
            top_provider={"max_completion_tokens": 8000},
            architecture={"input_modalities": ["text", "image"], "output_modalities": ["text"]},
            supported_parameters=["tools", "structured_outputs", "reasoning"],
        ),
        "openai_chat",
        "chatopenrouter",
    )
    assert model.context_window_tokens == 64000 and model.context_window_kind == "shared"
    assert model.max_output_tokens == 8000 and model.vision is True
    assert (
        model.tool_calling is True and model.structured_output is True and model.reasoning is True
    )
    assert model.reasoning_effort_levels is None


@pytest.mark.parametrize(
    "integration, field",
    [
        ("chatgroq", "context_window"),
        ("chatmistralai", "max_context_length"),
    ],
)
def test_native_shared_window_is_not_mislabeled_as_independent_input(integration, field):
    model = observed_model(
        SimpleNamespace(
            id="native", **{field: 32000}, capabilities={"vision": False, "function_calling": True}
        ),
        "openai_chat",
        integration,
    )
    assert model.context_window_tokens == 32000 and model.context_window_kind == "shared"
    assert model.max_input_tokens is None and model.max_output_tokens is None
    if integration == "chatmistralai":
        assert model.vision is False and model.tool_calling is True


@pytest.fixture
async def discovery_service(tmp_path, request):
    protocol = getattr(request, "param", "openai_chat")
    responses = []
    requests = []

    async def respond(request):
        requests.append(request)
        if responses:
            return responses.pop(0)
        return httpx2.Response(500, json={"error": "No test response configured"})

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            definition = (
                selected_sdk("chatcloudflareworkersai", "sdk_" + "a" * 64).provider
                if protocol == "cloudflare"
                else binding(protocol).provider
            ).model_dump(mode="json")
            definition["model_profiles"] = []
            provider = (
                await client.post(
                    "/api/v1/providers",
                    json={
                        "definition": definition,
                        "enabled": True,
                        "write_scope": {"scope": "user"},
                    },
                    headers={"Idempotency-Key": "provider"},
                )
            ).json()
            yield app, client, provider, responses, requests


async def discover(client, provider, key="discover"):
    response = await client.post(
        f"/api/v1/providers/{provider['id']}/models/discover",
        json={},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 202, response.text
    return response.json()


def model_list(*names):
    return httpx2.Response(
        200,
        json={
            "object": "list",
            "data": [
                {"id": name, "object": "model", "created": 1, "owned_by": "test"} for name in names
            ],
        },
    )


@pytest.mark.parametrize("discovery_service", ["openai_chat", "openai_responses"], indirect=True)
async def test_name_only_discovery_preserves_unknowns_and_requires_execution_configuration(
    discovery_service,
):
    app, client, provider, responses, requests = discovery_service
    path = app.state.settings.data_dir / "config.yaml"
    original = path.read_bytes()
    responses.append(model_list("new-model"))
    accepted = await discover(client, provider)
    job = await wait_job(client, accepted["job_id"])
    assert job["status"] == "succeeded", job
    assert_design_schema("Job", job)
    model = job["result"]["models"][0]
    assert model["kind"] == "discovered"
    assert model["name"] == "new-model"
    assert model["source"] == "provider"
    assert model["created_at"] == "1970-01-01T00:00:01Z"
    assert all(
        model[field] is None
        for field in [
            "vision",
            "tool_calling",
            "structured_output",
            "max_input_tokens",
            "max_output_tokens",
        ]
    )
    listed = (await client.get(f"/api/v1/providers/{provider['id']}/models")).json()
    assert_design_schema("ModelPage", listed)
    assert listed["items"] == [model]
    assert (await discover(client, provider)) == accepted
    assert len(requests) == 1
    assert requests[0].headers["Accept-Encoding"] == "identity"
    assert requests[0].method == "GET"
    assert path.read_bytes() == original
    session = (
        await seed_session(
            client,
            json={
                "workspace_id": None,
                "execution_mode": "trusted_local",
                "model_ref": provider["id"] + "/new-model",
            },
            headers={"Idempotency-Key": "session"},
        )
    ).json()
    assert (await create_turn(client, session["id"], "unconfigured")).status_code == 404
    assert len(requests) == 1


@pytest.mark.parametrize("discovery_service", ["anthropic_messages"], indirect=True)
async def test_listing_anthropic_models_does_not_require_loading_the_inference_client(
    discovery_service, monkeypatch
):
    _, client, provider, responses, requests = discovery_service
    load = importlib.import_module

    def without_inference(name, *args, **kwargs):
        if name == "anthropic":
            raise ImportError("The inference client is unavailable.")
        return load(name, *args, **kwargs)

    monkeypatch.setattr(importlib, "import_module", without_inference)
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "X-External: unexpected")
    responses.append(httpx2.Response(200, json={"data": [{"id": "a"}], "has_more": False}))
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "succeeded", job
    assert [value["name"] for value in job["result"]["models"]] == ["a"]
    (request,) = requests
    assert (request.method, request.url.path) == ("GET", "/v1/models")
    assert request.headers["anthropic-version"] and "x-external" not in request.headers


@pytest.mark.parametrize("discovery_service", ["anthropic_messages"], indirect=True)
async def test_catalog_http_errors_keep_safe_authentication_diagnostics(discovery_service):
    _, client, provider, responses, _ = discovery_service
    responses.append(httpx2.Response(401, json={"error": "private test response"}))
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed"
    assert job["diagnostics"][0]["code"] == "model_authentication_failed"
    assert "private test response" not in json.dumps(job)


@pytest.mark.parametrize("discovery_service", ["anthropic_messages"], indirect=True)
async def test_a_partial_catalog_cannot_be_published_without_a_continuation_cursor(
    discovery_service,
):
    _, client, provider, responses, requests = discovery_service
    responses.append(httpx2.Response(200, json={"data": [{"id": "a"}], "has_more": True}))
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed"
    assert job["diagnostics"][0]["code"] == "dependency_unavailable"
    assert len(requests) == 1


@pytest.mark.parametrize("discovery_service", ["anthropic_messages"], indirect=True)
async def test_anthropic_pages_preserve_known_false_and_missing_capabilities(discovery_service):
    _, client, provider, responses, requests = discovery_service
    responses.extend(
        [
            httpx2.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "one",
                            "type": "model",
                            "display_name": "One",
                            "created_at": "2026-01-01T00:00:00Z",
                            "max_input_tokens": 8192,
                            "max_tokens": 1024,
                            "capabilities": {
                                "image_input": {"supported": False},
                                "structured_outputs": {"supported": True},
                                "thinking": {"supported": True},
                                "effort": {
                                    "supported": True,
                                    "low": {"supported": True},
                                    "medium": {"supported": True},
                                    "high": {"supported": True},
                                    "max": {"supported": False},
                                },
                            },
                        }
                    ],
                    "has_more": True,
                    "first_id": "one",
                    "last_id": "one",
                },
            ),
            httpx2.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "two",
                            "type": "model",
                            "display_name": "Two",
                            "created_at": "2026-01-01T00:00:00Z",
                        }
                    ],
                    "has_more": False,
                    "first_id": "two",
                    "last_id": "two",
                },
            ),
        ]
    )
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "succeeded", job
    one, two = job["result"]["models"]
    assert one["vision"] is False
    assert one["structured_output"] is True
    assert one["tool_calling"] is None
    assert one["max_input_tokens"] == 8192
    assert one["max_output_tokens"] == 1024
    assert one["created_at"] == "2026-01-01T00:00:00Z"
    assert one["reasoning_effort_levels"] == ["low", "medium", "high"]
    assert one["reasoning_effort_default"] is None
    assert two["vision"] is None
    assert two["max_input_tokens"] is None
    assert requests[1].url.params["after_id"] == "one"


async def test_failed_refresh_keeps_previous_cache_and_declared_profiles(discovery_service):
    _, client, provider, responses, _ = discovery_service
    responses.append(model_list("cached"))
    assert (await wait_job(client, (await discover(client, provider))["job_id"]))[
        "status"
    ] == "succeeded"
    definition = provider["definition"]
    definition["model_profiles"] = binding("openai_chat").provider.model_dump(mode="json")[
        "model_profiles"
    ]
    assert (
        await client.patch(
            f"/api/v1/providers/{provider['id']}",
            json={"definition": definition},
            headers={"If-Match": f'"{provider["version"]}"'},
        )
    ).status_code == 200
    responses.append(httpx2.Response(503, json={"error": {"message": "Unavailable"}}))
    assert (await wait_job(client, (await discover(client, provider, "failed"))["job_id"]))[
        "status"
    ] == "failed"
    listed = (await client.get(f"/api/v1/providers/{provider['id']}/models")).json()["items"]
    assert [item["name"] for item in listed] == ["test-model", "cached"]


async def test_discovery_response_size_is_bounded_before_publication(discovery_service):
    app, client, provider, responses, _ = discovery_service
    app.state.model_discovery.settings.max_request_bytes = 128
    responses.append(model_list("x" * 512))
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed"
    assert job["result"] is None
    assert (await client.get(f"/api/v1/providers/{provider['id']}/models")).json()["items"] == []


async def test_target_change_invalidates_discovery_cache(discovery_service):
    _, client, provider, responses, _ = discovery_service
    responses.append(model_list("old-target-model"))
    assert (await wait_job(client, (await discover(client, provider))["job_id"]))[
        "status"
    ] == "succeeded"
    definition = provider["definition"]
    definition["base_url"] = "https://new.example/v1"
    await client.patch(
        f"/api/v1/providers/{provider['id']}",
        json={"definition": definition},
        headers={"If-Match": f'"{provider["version"]}"'},
    )
    assert (await client.get(f"/api/v1/providers/{provider['id']}/models")).json()["items"] == []


class HeldDiscoveryStream(httpx2.AsyncByteStream):
    def __init__(self, started, release):
        self.started = started
        self.release = release

    async def __aiter__(self):
        self.started.set()
        await self.release.wait()
        yield json.dumps(
            {
                "object": "list",
                "data": [{"id": "older", "object": "model", "created": 1, "owned_by": "test"}],
            }
        ).encode()


async def test_older_discovery_completion_cannot_replace_a_newer_cache(discovery_service):
    _, client, provider, responses, _ = discovery_service
    started, release = asyncio.Event(), asyncio.Event()
    responses.extend(
        [httpx2.Response(200, stream=HeldDiscoveryStream(started, release)), model_list("newer")]
    )
    first = await discover(client, provider, "first")
    try:
        async with asyncio.timeout(5):
            await started.wait()
        second = await discover(client, provider, "second")
        assert (await wait_job(client, second["job_id"]))["status"] == "succeeded"
    finally:
        release.set()
    assert (await wait_job(client, first["job_id"]))["result"]["models"][0]["name"] == "older"
    assert (await client.get(f"/api/v1/providers/{provider['id']}/models")).json()["items"][0][
        "name"
    ] == "newer"


@pytest.mark.parametrize("discovery_service", ["anthropic_messages"], indirect=True)
async def test_repeated_remote_page_stops_instead_of_looping(discovery_service):
    _, client, provider, responses, requests = discovery_service
    value = {
        "data": [
            {
                "id": "one",
                "type": "model",
                "display_name": "One",
                "created_at": "2026-01-01T00:00:00Z",
            }
        ],
        "has_more": True,
        "first_id": "one",
        "last_id": "one",
    }
    responses.extend([httpx2.Response(200, json=value), httpx2.Response(200, json=value)])
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed"
    assert len(requests) == 2
    assert job["diagnostics"][0]["code"] == "dependency_conflict"


async def test_compressed_discovery_is_rejected_before_unbounded_decoding(discovery_service):
    _, client, provider, responses, _ = discovery_service
    responses.append(
        httpx2.Response(
            200,
            headers={"Content-Encoding": "gzip"},
            stream=HeldDiscoveryStream(asyncio.Event(), asyncio.Event()),
        )
    )
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed"
    assert job["result"] is None


async def test_declared_profile_wins_over_same_name_discovery(discovery_service):
    _, client, provider, responses, _ = discovery_service
    definition = provider["definition"]
    definition["model_profiles"] = binding("openai_chat").provider.model_dump(mode="json")[
        "model_profiles"
    ]
    await client.patch(
        f"/api/v1/providers/{provider['id']}",
        json={"definition": definition},
        headers={"If-Match": f'"{provider["version"]}"'},
    )
    responses.append(model_list("test-model"))
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["result"]["models"][0]["vision"] is None
    listed = (await client.get(f"/api/v1/providers/{provider['id']}/models")).json()["items"]
    assert len(listed) == 1
    assert listed[0]["vision"] is True
    assert listed[0]["capability_source"] == "declared"


async def test_failed_publication_rolls_back_the_discovery_cache(discovery_service, monkeypatch):
    from zeekagent.service.internal.runtime.job_dispatcher import JobHandler

    app, client, provider, responses, _ = discovery_service
    responses.append(model_list("original"))
    assert (await wait_job(client, (await discover(client, provider))["job_id"]))[
        "status"
    ] == "succeeded"
    original = app.state.model_discovery.publish

    async def interrupted_publish(transaction, lease, result):
        await original(transaction, lease, result)
        raise RuntimeError("Injected publication failure")

    monkeypatch.setitem(
        app.state.job_dispatcher.handlers,
        "model_discovery",
        JobHandler(app.state.model_discovery.execute, publish=interrupted_publish),
    )
    responses.append(model_list("uncommitted"))
    assert (
        await wait_job(client, (await discover(client, provider, "failed-publication"))["job_id"])
    )["status"] == "failed"
    assert (await client.get(f"/api/v1/providers/{provider['id']}/models")).json()["items"][0][
        "name"
    ] == "original"
