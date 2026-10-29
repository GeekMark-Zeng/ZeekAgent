"""Cloudflare model discovery preserves pagination, unknown capabilities, and cached results."""

import asyncio
import json

import httpx2
import pytest
import yaml

from tests.api.test_cloudflare_provider import cloudflare_definition
from tests.api.test_model_discovery import discover
from tests.api.test_model_discovery import discovery_service as discovery_service
from tests.api.test_provider_tests import wait_job
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.cloudflare_models import (
    discover_cloudflare_models,
)
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)

pytestmark = pytest.mark.parametrize("discovery_service", ["cloudflare"], indirect=True)


def listing(names, **extra):
    return httpx2.Response(
        200, json={"success": True, "result": [{"name": n} for n in names], **extra}
    )


async def test_official_names_are_paged_without_overwriting_profiles(discovery_service):
    app, client, provider, responses, requests = discovery_service
    config = app.state.settings.data_dir / "config.yaml"
    original = config.read_bytes()
    responses.extend(
        [
            httpx2.Response(
                200,
                json={
                    "success": True,
                    "result": [
                        {
                            "id": "uuid-not-a-model",
                            "name": "@cf/one",
                            "task": {"name": "Text Generation"},
                            "properties": [{"property_id": "context_window", "value": 99999}],
                        }
                    ],
                    "result_info": {"page": 1, "count": 1, "total_pages": 2},
                },
            ),
            listing(["@cf/two"], result_info={"page": 2, "total_pages": 2}),
        ]
    )
    accepted = await discover(client, provider)
    job = await wait_job(client, accepted["job_id"])
    assert job["status"] == "succeeded", job
    assert [x["name"] for x in job["result"]["models"]] == ["@cf/one", "@cf/two"]
    assert all(
        x["vision"] is None and x["max_input_tokens"] is None for x in job["result"]["models"]
    )
    assert [r.url.params["page"] for r in requests] == ["1", "2"]
    assert all(r.url.path.endswith("/accounts/" + "a" * 32 + "/ai/models/search") for r in requests)
    assert config.read_bytes() == original
    assert await discover(client, provider) == accepted
    assert len(requests) == 2


async def test_missing_metadata_continues_past_short_server_pages(discovery_service):
    _, client, provider, responses, requests = discovery_service
    responses.extend([listing(["one"]), listing(["two"]), listing([])])
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "succeeded", job
    assert len(job["result"]["models"]) == 2
    assert len(requests) == 3


async def test_response_budget_applies_across_all_pages(discovery_service):
    app, client, provider, responses, requests = discovery_service
    app.state.model_discovery.settings.max_request_bytes = 250
    responses.extend(
        [
            listing(["one" + "x" * 80], result_info={"page": 1, "total_pages": 2}),
            listing(["two" + "y" * 80], result_info={"page": 2, "total_pages": 2}),
        ]
    )
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed" and job["result"] is None
    assert job["diagnostics"][0]["code"] == "payload_too_large"
    assert len(requests) == 2


async def test_account_change_between_pages_stops_before_the_next_request(discovery_service):
    app, client, provider, responses, requests = discovery_service

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield listing(["one"], result_info={"total_pages": 2}).content
            path = app.state.settings.data_dir / "config.yaml"
            content = yaml.safe_load(path.read_text(encoding="utf-8"))
            content["providers"]["test"]["definition"]["cloudflare"]["account_id"] = "b" * 32
            path.write_text(json.dumps(content), encoding="utf-8")

    responses.append(httpx2.Response(200, stream=Stream()))
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed" and job["result"] is None
    assert job["diagnostics"][0]["code"] == "permission_denied"
    assert len(requests) == 1


@pytest.mark.parametrize(
    "invalid",
    [
        {"success": False, "result": []},
        {"success": True, "result": [], "errors": [{"message": "secret upstream detail"}]},
        {"success": True, "result": [{"id": "uuid-only"}]},
        {"success": True, "result": {}},
        {"success": True, "result": [{"name": "new"}], "result_info": {"page": True}},
        {"success": True, "result": [{"name": "new"}], "result_info": {"count": 0}},
        {"success": True, "result": [{"name": "new"}], "result_info": {"total_pages": True}},
        {"success": True, "result": [], "result_info": {"total_pages": 2}},
    ],
)
async def test_invalid_refresh_preserves_previous_cache(discovery_service, invalid):
    _, client, provider, responses, _ = discovery_service
    responses.append(listing(["previous"], result_info={"total_pages": 1}))
    first = await wait_job(client, (await discover(client, provider, "first"))["job_id"])
    assert first["status"] == "succeeded"
    responses.append(httpx2.Response(200, json=invalid))
    failed = await wait_job(client, (await discover(client, provider, "bad"))["job_id"])
    assert failed["status"] == "failed"
    assert "secret upstream detail" not in str(failed)
    cached = (await client.get(f"/api/v1/providers/{provider['id']}/models")).json()["items"]
    assert [model["name"] for model in cached] == ["previous"]


async def test_reordered_repeated_page_fails_without_publishing_partial_results(discovery_service):
    _, client, provider, responses, requests = discovery_service
    responses.extend([listing(["one", "two"]), listing(["two", "one"])])
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed"
    assert job["diagnostics"][0]["code"] == "dependency_conflict"
    assert len(requests) == 2


@pytest.mark.parametrize("status", [401, 429, 503])
async def test_http_failure_does_not_retry_or_publish_success(discovery_service, status):
    _, client, provider, responses, requests = discovery_service
    responses.append(httpx2.Response(status, text="private upstream response"))
    job = await wait_job(client, (await discover(client, provider))["job_id"])
    assert job["status"] == "failed"
    assert len(requests) == 1
    assert "private upstream response" not in str(job)


@pytest.mark.parametrize(
    "method,path,params",
    [
        ("POST", "ai/models/search", {"page": 1, "per_page": 100}),
        ("GET", "ai/v1/chat/completions", {"page": 1, "per_page": 100}),
        ("GET", "ai/models/search", {"page": 1, "per_page": 100, "format": "other"}),
        ("GET", "ai/models/search", [("page", "1"), ("page", "2"), ("per_page", "100")]),
    ],
)
async def test_discovery_permission_only_accepts_its_paged_read(
    discovery_service, method, path, params
):
    definition = ProviderDefinition.model_validate(cloudflare_definition())
    sent = []

    async def authorize():
        pass

    async with provider_clients(
        definition,
        None,
        discovery_service[0].state.credentials,
        authorize,
        discovery=True,
        transport=httpx2.MockTransport(lambda request: sent.append(request)),
    ) as clients:
        with pytest.raises(ServiceError) as failure:
            await clients.http.request(
                method, definition.base_url + "/accounts/" + "a" * 32 + "/" + path, params=params
            )
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
    assert sent == []


async def test_cancelled_discovery_closes_the_response_body(discovery_service):
    started, closed = asyncio.Event(), asyncio.Event()

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            started.set()
            await asyncio.Event().wait()
            yield b""

        async def aclose(self):
            closed.set()

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, stream=Stream()))
    ) as http:
        task = asyncio.create_task(
            discover_cloudflare_models(
                ProviderDefinition.model_validate(cloudflare_definition()), http
            )
        )
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(closed.wait(), 2)
