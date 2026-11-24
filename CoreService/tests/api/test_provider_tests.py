"""Explicit provider probes are durable, scoped, and independent of HTTP clients."""

import asyncio
import json
from dataclasses import replace

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import (
    anthropic_stream,
    binding,
    chat_stream,
    event,
    responses_stream,
)
from tests.runtime.tool_call_protocols import tool_frames
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.domain.jobs import ProviderTestJobResult
from zeekagent.modules.service.bootstrap import create_app


class Probe:
    def __init__(self, protocol):
        self.protocol = protocol
        self.calls = []
        self.read_timeouts = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.status = 200
        self.cleaned = False

    async def respond(self, request):
        body = json.loads(request.content)
        self.calls.append(body)
        self.read_timeouts.append(request.extensions["timeout"]["read"])
        self.started.set()
        try:
            await self.release.wait()
            if self.status != 200:
                return httpx2.Response(
                    self.status,
                    json={"error": {"message": "Invalid key", "type": "authentication_error"}},
                )
            stream = {
                "openai_chat": chat_stream,
                "openai_responses": responses_stream,
                "anthropic_messages": anthropic_stream,
            }[self.protocol]
            tools = body.get("tools") or []
            probe_tool = any(
                item.get("name", item.get("function", {}).get("name"))
                == "provider_capability_probe"
                for item in tools
            )
            if probe_tool:
                text = "".join(tool_frames(self.protocol)).replace(
                    "read_file", "provider_capability_probe"
                )
                text = text.replace('{\\"path\\":', "{").replace('\\"file.txt\\"}', "}")
                if self.protocol == "openai_chat":
                    usage = event(
                        {
                            "id": "chat_tools",
                            "object": "chat.completion.chunk",
                            "created": 1,
                            "model": "test-model",
                            "choices": [],
                            "usage": {
                                "prompt_tokens": 4,
                                "completion_tokens": 5,
                                "total_tokens": 9,
                            },
                        }
                    )
                    text = text.replace("data: [DONE]", usage + "data: [DONE]")
            else:
                text = stream()
                if (
                    body.get("response_format")
                    or body.get("text", {}).get("format")
                    or body.get("output_config", {}).get("format")
                ):
                    text = text.replace('"Hello"', json.dumps('{"status":"ok"}'))
            return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, content=text)
        finally:
            self.cleaned = True


@pytest.fixture
async def service(tmp_path, request):
    protocol = getattr(request, "param", "openai_chat")
    probe = Probe(protocol)
    app = create_app(
        AppSettings(data_dir=tmp_path, limits={"concurrent_model_requests": 1}),
        model_transport=httpx2.MockTransport(probe.respond),
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            response = await client.post(
                "/api/v1/providers",
                headers={"Idempotency-Key": "provider"},
                json={
                    "write_scope": {"scope": "user"},
                    "enabled": True,
                    "definition": binding(protocol).provider.model_dump(mode="json"),
                },
            )
            assert response.status_code == 201
            yield app, client, probe, response.json()


async def submit(client, provider, key="probe", body=None):
    return await client.post(
        f"/api/v1/providers/{provider['id']}/tests",
        headers={"Idempotency-Key": key},
        json=body or {},
    )


@pytest.mark.parametrize("job_kind", ["tests", "models/discover"])
async def test_missing_provider_credential_is_explained_in_probe_and_discovery(service, job_kind):
    _, client, probe, provider = service
    definition = {**provider["definition"], "credential_ref": "credential_missing"}
    updated = await client.patch(
        f"/api/v1/providers/{provider['id']}",
        headers={"If-Match": '"1"'},
        json={"definition": definition},
    )
    assert updated.status_code == 200
    assert updated.json()["diagnostics"][0]["code"] == "credential_unavailable"
    accepted = await client.post(
        f"/api/v1/providers/{provider['id']}/{job_kind}",
        headers={"Idempotency-Key": "missing-credential"},
        json={},
    )
    assert accepted.status_code == 202
    job = await wait_job(client, accepted.json()["job_id"])
    diagnostics = job["result"]["diagnostics"] if job_kind == "tests" else job["diagnostics"]
    assert diagnostics[0]["code"] == "credential_unavailable"
    assert diagnostics[0]["details"] == {
        "reason": "credential_missing",
        "configuration_required": "credential_ref",
    }
    assert probe.calls == []


async def wait_job(client, job_id, states=None):
    states = states or {"succeeded", "failed", "recovery_required"}
    async with asyncio.timeout(5):
        while True:
            response = await client.get("/api/v1/jobs/" + job_id)
            assert response.status_code == 200
            value = response.json()
            if value["status"] in states:
                return value
            await asyncio.sleep(0.01)


async def test_missing_pinned_sdk_points_to_local_setup_without_contacting_the_provider(service):
    _, client, probe, provider = service
    reference = "sdk_" + "1" * 64
    updated = await client.patch(
        f"/api/v1/providers/{provider['id']}",
        headers={"If-Match": '"1"'},
        json={
            "definition": {
                **provider["definition"],
                "integration_id": "chatopenai",
                "sdk_runtime_ref": reference,
            }
        },
    )
    assert updated.status_code == 200, updated.text
    accepted = await submit(client, provider, "missing-sdk")
    assert accepted.status_code == 202, accepted.text
    result = (await wait_job(client, accepted.json()["job_id"]))["result"]
    assert result["valid"] is False
    assert result["diagnostics"][0]["code"] == "dependency_unavailable"
    assert result["diagnostics"][0]["details"] == {
        "reason": "sdk_runtime_not_installed",
        "integration_id": "chatopenai",
        "sdk_runtime_ref": reference,
    }
    assert not probe.calls


@pytest.mark.parametrize(
    "service", ["openai_chat", "openai_responses", "anthropic_messages"], indirect=True
)
async def test_native_protocol_probe_returns_durable_usage_and_replays_once(service):
    _, client, probe, provider = service
    accepted = await submit(client, provider)
    assert accepted.status_code == 202
    assert_design_schema("JobAccepted", accepted.json())
    job = await wait_job(client, accepted.json()["job_id"])
    assert_design_schema("Job", job)
    assert job["status"] == "succeeded"
    assert job["result"]["valid"] is True
    assert job["result"]["usage"]["total_tokens"] == 24
    assert (await submit(client, provider)).json() == accepted.json()
    assert len(probe.calls) == 4
    assert max(probe.read_timeouts) <= 20
    assert any(
        probe.calls[0].get(key) == provider["definition"]["model_profiles"][0]["max_output_tokens"]
        for key in ["max_tokens", "max_output_tokens", "max_completion_tokens"]
    )


async def test_probe_deadline_closes_inflight_io_and_returns_an_unavailable_result(service):
    app, client, probe, provider = service
    dispatcher = app.state.job_dispatcher
    dispatcher.handlers["provider_test"] = replace(
        dispatcher.handlers["provider_test"], timeout_seconds=1
    )
    probe.release.clear()
    accepted = await submit(client, provider)
    job = await wait_job(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded"
    assert job["result"]["valid"] is False
    assert job["result"]["diagnostics"][0]["code"] == "provider_test_timeout"
    assert job["result"]["diagnostics"][0]["details"]["timeout_seconds"] == 1
    assert probe.cleaned and len(probe.calls) == 1
    probe.release.set()
    retry = await submit(client, provider, "new-probe")
    assert (await wait_job(client, retry.json()["job_id"]))["result"]["valid"] is True


async def test_queued_probe_expires_without_sending_a_request_when_workers_are_busy(service):
    app, client, probe, provider = service
    dispatcher = app.state.job_dispatcher
    dispatcher.max_workers = 1
    probe.release.clear()
    try:
        await submit(client, provider, "occupy-worker")
        async with asyncio.timeout(5):
            await probe.started.wait()
        dispatcher.handlers["provider_test"] = replace(
            dispatcher.handlers["provider_test"], timeout_seconds=1
        )
        second = await submit(client, provider, "queued")
        job = await wait_job(client, second.json()["job_id"])
        assert job["result"]["valid"] is False
        assert job["result"]["diagnostics"][0]["code"] == "provider_test_timeout"
        assert len(probe.calls) == 1
    finally:
        probe.release.set()


async def test_late_reply_cannot_turn_an_expired_model_test_into_a_pass(service):
    app, client, _, provider = service
    dispatcher = app.state.job_dispatcher

    async def late_reply(lease):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            return ProviderTestJobResult(provider_id=provider["id"], test_kind="chat", valid=True)

    dispatcher.handlers["provider_test"] = replace(
        dispatcher.handlers["provider_test"], timeout_seconds=1, execute=late_reply
    )
    accepted = await submit(client, provider)
    job = await wait_job(client, accepted.json()["job_id"])
    assert job["result"]["valid"] is False
    assert job["result"]["diagnostics"][0]["code"] == "provider_test_timeout"


async def test_failed_probe_reports_invalid_without_retries_or_raw_provider_errors(service):
    _, client, probe, provider = service
    probe.status = 401
    accepted = await submit(client, provider)
    job = await wait_job(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded"
    assert job["result"]["valid"] is False
    assert job["result"]["diagnostics"][0]["code"] == "model_authentication_failed"
    assert job["result"]["diagnostics"][0]["details"] == {"http_status": 401}
    assert "Invalid key" not in json.dumps(job)
    assert len(probe.calls) == 1


async def test_probe_continues_when_its_client_disconnects(service):
    app, client, probe, provider = service
    probe.release.clear()
    accepted = await submit(client, provider)
    await client.aclose()
    probe.release.set()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
    ) as other:
        job = await wait_job(other, accepted.json()["job_id"])
    assert job["result"]["valid"] is True


async def test_shutdown_cancels_probe_io_and_preserves_unknown_completion(service):
    app, client, probe, provider = service
    probe.release.clear()
    accepted = await submit(client, provider)
    async with asyncio.timeout(5):
        await probe.started.wait()
        await app.state.job_dispatcher.stop()
    job = await wait_job(client, accepted.json()["job_id"])
    assert job["status"] == "recovery_required"
    assert probe.cleaned
    assert (await submit(client, provider, "after-stop")).status_code == 503


async def test_conversation_and_probe_share_one_model_request_limit(service):
    _, client, probe, provider = service
    probe.release.clear()
    session = (
        await seed_session(
            client,
            headers={"Idempotency-Key": "session"},
            json={
                "workspace_id": None,
                "execution_mode": "trusted_local",
                "model_ref": "test/test-model",
            },
        )
    ).json()
    run = (await create_turn(client, session["id"], "turn")).json()
    async with asyncio.timeout(5):
        await probe.started.wait()
    accepted = await submit(client, provider)
    await wait_job(client, accepted.json()["job_id"], {"running"})
    assert len(probe.calls) == 1
    probe.release.set()
    assert (await wait_status(client, run["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    assert (await wait_job(client, accepted.json()["job_id"]))["result"]["valid"] is True
    assert len(probe.calls) == 5


async def test_pending_probe_prevents_provider_deletion(service):
    _, client, probe, provider = service
    probe.release.clear()
    accepted = await submit(client, provider)
    try:
        response = await client.delete(
            "/api/v1/providers/" + provider["id"], headers={"If-Match": f'"{provider["version"]}"'}
        )
        assert response.status_code == 409
        assert (
            "job:" + accepted.json()["job_id"]
            in response.json()["error"]["details"]["dependencies"]
        )
    finally:
        probe.release.set()


async def test_probe_does_not_guess_between_multiple_models(service):
    _, client, probe, provider = service
    definition = provider["definition"]
    definition["model_profiles"].append({**definition["model_profiles"][0], "name": "second"})
    await client.patch(
        "/api/v1/providers/" + provider["id"],
        headers={"If-Match": f'"{provider["version"]}"'},
        json={"definition": definition},
    )
    assert (await submit(client, provider)).status_code == 422
    assert probe.calls == []


async def test_embedding_probe_is_not_silently_executed_as_chat(service):
    _, client, probe, provider = service
    assert (await submit(client, provider, body={"test_kind": "embedding"})).status_code == 503
    assert probe.calls == []


async def test_explicit_null_probe_model_is_rejected(service):
    _, client, probe, provider = service
    assert (await submit(client, provider, body={"model_ref": None})).status_code == 422
    assert probe.calls == []
