"""Wrapper HTTP probes freeze leaf dependencies and preserve provider deletion guards."""

import asyncio
import json

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_provider_tests import Probe
from tests.api.test_providers import create
from tests.api.test_providers import provider_service as provider_service
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response
from tests.integrations.test_kalibr_sdk import kalibr_binding
from tests.integrations.test_sdk_models import isolate_sdk_storage
from tests.runtime.test_verification_pipeline import schema_name
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def test_wrapper_reference_prevents_deleting_its_configured_leaf(provider_service):
    app, client = provider_service
    selected = kalibr_binding("sdk_" + "a" * 64)
    leaf = await create(
        client,
        key="leaf",
        definition=selected.dependencies["selected-model"].provider.model_dump(mode="json"),
    )
    wrapper = await create(
        client, key="wrapper", definition=selected.provider.model_dump(mode="json")
    )
    assert wrapper.status_code == 201, wrapper.text
    assert_design_schema("Provider", wrapper.json())
    blocked = await client.delete(
        leaf.headers["Location"], headers={"If-Match": leaf.headers["ETag"]}
    )
    assert blocked.status_code == 409, blocked.text
    assert "wrapper:router" in blocked.json()["error"]["details"]["dependencies"]


@pytest.mark.parametrize("common_sdk", ["chatkalibr"], indirect=True)
async def test_wrapper_probe_executes_the_configured_leaf_and_reports_its_usage(
    common_sdk, tmp_path, monkeypatch
):
    root, identifier, runtime = common_sdk
    requests = []
    native_probe = Probe("openai_chat")

    async def respond(request):
        requests.append(request)
        if request.url.host == "router.example.test":
            return httpx2.Response(200, json={"model_id": "selected-model"})
        if schema_name(json.loads(request.content)) == "ProbeReply":
            return native_response("chatopenai", text='{"status":"ok"}')
        return await native_probe.respond(request)

    isolate_sdk_storage(monkeypatch, root)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            selected = kalibr_binding(runtime)
            leaf = await create(
                client,
                key="leaf",
                definition=selected.dependencies["selected-model"].provider.model_dump(mode="json"),
            )
            assert leaf.status_code == 201, leaf.text
            wrapper = await create(
                client, key="wrapper", definition=selected.provider.model_dump(mode="json")
            )
            assert wrapper.status_code == 201, wrapper.text
            accepted = await client.post(
                wrapper.headers["Location"] + "/tests",
                headers={"Idempotency-Key": "probe"},
                json={},
            )
            assert accepted.status_code == 202, accepted.text
            async with asyncio.timeout(30):
                while True:
                    job = (await client.get("/api/v1/jobs/" + accepted.json()["job_id"])).json()
                    if job["status"] in {"succeeded", "failed", "recovery_required"}:
                        break
                    await asyncio.sleep(0.02)
            assert job["status"] == "succeeded", job
            assert_design_schema("Job", job)
            assert job["result"]["valid"] is True, job
            assert job["result"]["usage"]["total_tokens"] == 24 and len(requests) == 8
            discovery = await client.post(
                wrapper.headers["Location"] + "/models/discover",
                headers={"Idempotency-Key": "discover"},
                json={},
            )
            assert discovery.status_code == 422 and len(requests) == 8


@pytest.mark.parametrize("common_sdk", ["chatkalibr"], indirect=True)
async def test_pending_wrapper_job_protects_its_old_leaf_after_configuration_changes(
    common_sdk, tmp_path, monkeypatch
):
    root, identifier, runtime = common_sdk
    started, release = asyncio.Event(), asyncio.Event()

    async def respond(request):
        started.set()
        await release.wait()
        return httpx2.Response(200, json={"model_id": "selected-model"})

    isolate_sdk_storage(monkeypatch, root)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            selected = kalibr_binding(runtime)
            leaf_definition = selected.dependencies["selected-model"].provider.model_dump(
                mode="json"
            )
            leaf = await create(client, key="leaf", definition=leaf_definition)
            other = await create(
                client, key="other", definition={**leaf_definition, "name": "other"}
            )
            assert other.status_code == 201, other.text
            wrapper = await create(
                client, key="wrapper", definition=selected.provider.model_dump(mode="json")
            )
            accepted = await client.post(
                wrapper.headers["Location"] + "/tests",
                headers={"Idempotency-Key": "probe"},
                json={},
            )
            assert accepted.status_code == 202, accepted.text
            try:
                await asyncio.wait_for(started.wait(), 30)
                replacement = wrapper.json()["definition"]
                replacement["kalibr"]["paths"] = {"selected-model": "other/test-model"}
                changed = await client.patch(
                    wrapper.headers["Location"],
                    headers={"If-Match": wrapper.headers["ETag"]},
                    json={"definition": replacement},
                )
                assert changed.status_code == 200, changed.text
                blocked = await client.delete(
                    leaf.headers["Location"], headers={"If-Match": leaf.headers["ETag"]}
                )
                assert blocked.status_code == 409, blocked.text
                assert (
                    "job:" + accepted.json()["job_id"]
                    in blocked.json()["error"]["details"]["dependencies"]
                )
            finally:
                release.set()
