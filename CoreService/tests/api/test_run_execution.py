"""HTTP admission owns persistent work independently of any one client connection."""

import asyncio
import json
from weakref import WeakKeyDictionary

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.integrations.test_models import binding, chat_stream
from tests.session_seeds import seed_session
from zeekagent.api.app import create_app
from zeekagent.config import AppSettings


class ResponseStream(httpx2.AsyncByteStream):
    def __init__(self, release):
        self.release = release
        self.closed = False

    async def __aiter__(self):
        first, remainder = chat_stream().split("\n\n", 1)
        yield (first + "\n\n").encode()
        await self.release.wait()
        yield remainder.encode()

    async def aclose(self):
        self.closed = True


class ProviderProbe:
    def __init__(self):
        self.requests = []
        self.releases = []
        self.streams = []
        self.started = asyncio.Queue()
        self.hold = False
        self.outputs = []

    async def handle(self, request):
        self.requests.append(json.loads(request.content))
        if self.outputs:
            await self.started.put(len(self.requests))
            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=self.outputs.pop(0).encode(),
            )
        release = asyncio.Event()
        if not self.hold:
            release.set()
        self.releases.append(release)
        stream = ResponseStream(release)
        self.streams.append(stream)
        await self.started.put(len(self.requests))
        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, stream=stream)


@pytest.fixture
async def running_service(tmp_path, request):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    document = {
        "settings": {"default_model_ref": "test/test-model"},
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    if hasattr(request, "param"):
        document["settings"]["limits"] = request.param
    (tmp_path / "config.yaml").write_text(json.dumps(document), encoding="utf-8")
    probe = ProviderProbe()
    app = create_app(
        AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(probe.handle)
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            response = await seed_session(
                client,
                json={"workspace_id": None, "execution_mode": "trusted_local", "mode": "deepbuild"},
                headers={"Idempotency-Key": "session"},
            )
            assert response.status_code == 201
            yield app, client, probe, response.json()["id"]


_turn_relations = WeakKeyDictionary()


async def create_turn(client, session_id, key, text="Hello", **options):
    # Generic execution fixtures continue one task; routing has dedicated tests.
    # Freeze that choice per key so admission retries retain the exact payload.
    if "development_action" not in options and "development_id" not in options:
        choices = _turn_relations.setdefault(client, {})
        identity = (session_id, key)
        if identity not in choices:
            response = await client.get(f"/api/v1/sessions/{session_id}/developments")
            items = response.json().get("items", [])
            choices[identity] = (
                {"development_action": "continue", "development_id": items[0]["id"]}
                if items
                else {}
            )
        options = {**choices[identity], **options}
    return await client.post(
        f"/api/v1/sessions/{session_id}/turns",
        headers={"Idempotency-Key": key},
        json={"input": {"content_blocks": [{"type": "text", "text": text}]}, **options},
    )


async def wait_status(client, run_id, statuses, *, timeout_seconds=8):
    async with asyncio.timeout(timeout_seconds):
        while True:
            response = await client.get(f"/api/v1/runs/{run_id}")
            assert response.status_code == 200
            if response.json()["status"] in statuses:
                return response.json()
            await asyncio.sleep(0.01)


async def wait_settled_snapshot(client, run_id):
    async with asyncio.timeout(5):
        while True:
            snapshot = (await client.get(f"/api/v1/runs/{run_id}/snapshot")).json()
            if all(item["status"] != "streaming" for item in snapshot["messages"]) and all(
                item["status"] in {"succeeded", "failed", "cancelled"}
                for item in snapshot["invocations"]
            ):
                return snapshot
            await asyncio.sleep(0.01)


async def test_http_turn_admission_executes_once_and_replays_the_same_acceptance(running_service):
    _, client, probe, session_id = running_service
    response = await create_turn(client, session_id, "once")
    assert response.status_code == 202
    accepted = response.json()
    assert_design_schema("RunAccepted", accepted)
    run = await wait_status(client, accepted["run_id"], {"succeeded", "failed"})
    assert run["status"] == "succeeded"
    assert run["usage"]["total_tokens"] == 5
    repeated = await create_turn(client, session_id, "once")
    assert repeated.json() == accepted
    assert len(probe.requests) == 1


async def test_turn_continues_after_its_client_closes(running_service):
    app, client, probe, session_id = running_service
    probe.hold = True
    response = await create_turn(client, session_id, "disconnect")
    async with asyncio.timeout(5):
        await probe.started.get()
    await client.aclose()
    probe.releases[0].set()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
    ) as another:
        run = await wait_status(another, response.json()["run_id"], {"succeeded", "failed"})
    assert run["status"] == "succeeded"
    assert len(probe.requests) == 1


async def test_running_cancellation_stops_model_io_and_preserves_partial_output(running_service):
    _, client, probe, session_id = running_service
    probe.hold = True
    accepted = (await create_turn(client, session_id, "cancel")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    current = (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()
    response = await client.post(
        f"/api/v1/runs/{current['id']}/cancel",
        headers={"Idempotency-Key": "cancel", "If-Match": f'"{current["version"]}"'},
        json={"expected_version": current["version"], "expected_generation": current["generation"]},
    )
    assert response.status_code == 202
    run = await wait_status(client, current["id"], {"cancelled", "failed", "recovery_required"})
    assert run["status"] == "cancelled"
    assert probe.streams[0].closed
    snapshot = (await client.get(f"/api/v1/runs/{current['id']}/snapshot")).json()
    assert all(message["status"] != "streaming" for message in snapshot["messages"])


async def test_queued_turn_waits_and_is_not_injected_into_the_active_turn(running_service):
    _, client, probe, session_id = running_service
    probe.hold = True
    first = (await create_turn(client, session_id, "first", "First question")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    second = (await create_turn(client, session_id, "second", "Second question")).json()
    assert (await client.get(f"/api/v1/runs/{second['run_id']}")).json()["status"] == "queued"
    assert len(probe.requests) == 1
    assert "Second question" not in json.dumps(probe.requests[0])
    probe.hold = False
    probe.releases[0].set()
    assert (await wait_status(client, first["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    assert (await wait_status(client, second["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    assert len(probe.requests) == 2


async def test_steering_is_applied_at_the_next_boundary_and_creates_a_new_generation(
    running_service,
):
    _, client, probe, session_id = running_service
    probe.hold = True
    accepted = (await create_turn(client, session_id, "steering")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    run = (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()
    # Admission's version is stale after dispatch. Exercise the normal CAS retry;
    # background runtime accounting can also change a freshly read version.
    version = accepted["version"]
    for _ in range(5):
        response = await client.post(
            f"/api/v1/runs/{run['id']}/inputs",
            headers={"Idempotency-Key": "guide", "If-Match": f'"{version}"'},
            json={
                "kind": "steer",
                "expected_generation": 1,
                "input": {"content_blocks": [{"type": "text", "text": "Use the new objective"}]},
            },
        )
        if response.status_code == 202:
            break
        assert response.status_code == 412, response.text
        assert response.json()["error"]["code"] == "version_conflict"
        run = (await client.get(f"/api/v1/runs/{run['id']}")).json()
        version = run["version"]
    assert response.status_code == 202
    assert response.json()["status"] == "pending"
    assert len(probe.requests) == 1
    probe.hold = False
    probe.releases[0].set()
    final = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded"
    assert final["generation"] == 2
    assert final["usage"]["total_tokens"] == 10
    assert "Use the new objective" in json.dumps(probe.requests[-1])
    inputs = (await client.get(f"/api/v1/runs/{run['id']}/inputs")).json()["items"]
    assert inputs[0]["status"] == "applied"
    assert inputs[0]["applied_generation"] == 2


def test_control_operations_document_both_required_mutation_headers():
    spec = create_app(start_executor=False).openapi()
    for suffix in ["cancel", "inputs"]:
        operation = spec["paths"]["/api/v1/runs/{run_id}/" + suffix]["post"]
        headers = {
            item["name"]
            for item in operation["parameters"]
            if item["in"] == "header" and item["required"]
        }
        assert headers == {"If-Match", "Idempotency-Key"}


async def test_cancelled_queued_run_never_calls_the_model_or_releases_another_runs_slot(
    running_service,
):
    _, client, probe, session_id = running_service
    probe.hold = True
    first = (await create_turn(client, session_id, "first")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    second = (await create_turn(client, session_id, "second")).json()
    response = await client.post(
        f"/api/v1/runs/{second['run_id']}/cancel",
        headers={"Idempotency-Key": "cancel-queued", "If-Match": f'"{second["version"]}"'},
        json={"expected_version": second["version"], "expected_generation": second["generation"]},
    )
    assert response.status_code == 202
    assert (await wait_status(client, second["run_id"], {"cancelled"}))["status"] == "cancelled"
    session = (await client.get(f"/api/v1/sessions/{session_id}")).json()
    assert session["active_run_id"] == first["run_id"]
    assert len(probe.requests) == 1
    probe.releases[0].set()
    assert (await wait_status(client, first["run_id"], {"succeeded"}))["status"] == "succeeded"


async def test_runtime_limit_pauses_and_closes_the_active_model_stream(running_service):
    app, client, probe, session_id = running_service
    path = app.state.settings.data_dir / "config.yaml"
    document = json.loads(path.read_text(encoding="utf-8"))
    # Admission and graph preparation also consume runtime; allow the stream to open first.
    document["settings"]["limits"] = {"run_active_seconds": 5}
    path.write_text(json.dumps(document), encoding="utf-8")
    probe.hold = True
    accepted = (await create_turn(client, session_id, "limited")).json()
    assert await asyncio.wait_for(probe.started.get(), timeout=6) == 1
    run = await wait_status(client, accepted["run_id"], {"paused", "failed"})
    assert run["status"] == "paused"
    assert run["elapsed_ms"] >= 5000
    await wait_settled_snapshot(client, accepted["run_id"])
    assert probe.streams[0].closed
    snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
    assert snapshot["run"]["checkpoint_ref"] is not None
    assert all(item["status"] != "streaming" for item in snapshot["messages"])


async def test_service_shutdown_finishes_model_cleanup_and_preserves_recovery_state(
    running_service,
):
    app, client, probe, session_id = running_service
    probe.hold = True
    accepted = (await create_turn(client, session_id, "shutdown")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    async with asyncio.timeout(3):
        await app.state.dispatcher.stop()
    run = (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()
    assert run["status"] == "recovery_required"
    assert probe.streams[0].closed
    assert app.state.dispatcher.workers == {}
    assert app.state.dispatcher.driver.controls == {}
    assert (await create_turn(client, session_id, "after-stop")).status_code == 503


async def test_cancel_after_a_runtime_pause_releases_the_held_session_slot(running_service):
    app, client, probe, session_id = running_service
    path = app.state.settings.data_dir / "config.yaml"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["settings"]["limits"] = {"run_active_seconds": 1}
    path.write_text(json.dumps(document), encoding="utf-8")
    probe.hold = True
    accepted = (await create_turn(client, session_id, "pause-then-cancel")).json()
    await wait_status(client, accepted["run_id"], {"paused"})
    await wait_settled_snapshot(client, accepted["run_id"])
    run = (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()
    response = await client.post(
        f"/api/v1/runs/{run['id']}/cancel",
        headers={"Idempotency-Key": "cancel-paused", "If-Match": f'"{run["version"]}"'},
        json={"expected_version": run["version"], "expected_generation": run["generation"]},
    )
    assert response.status_code == 202
    final = await wait_status(client, run["id"], {"cancelled", "failed"})
    assert final["status"] == "cancelled"
    session = (await client.get(f"/api/v1/sessions/{session_id}")).json()
    assert session["active_run_id"] is None


async def test_explicit_mode_switch_affects_the_next_turn_only(running_service):
    _, client, probe, session_id = running_service
    probe.hold = True
    first = (await create_turn(client, session_id, "deepbuild")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    session = await client.get(f"/api/v1/sessions/{session_id}")
    patched = await client.patch(
        f"/api/v1/sessions/{session_id}",
        json={"mode": "ultrabuild"},
        headers={"If-Match": session.headers["ETag"]},
    )
    assert patched.status_code == 200
    second = (await create_turn(client, session_id, "ultrabuild")).json()
    assert "Use DeepBuild" in json.dumps(probe.requests[0]["messages"][0]["content"])
    probe.hold = False
    probe.releases[0].set()
    assert (await wait_status(client, first["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    final = await wait_status(client, second["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded"
    assert "Use UltraBuild" in json.dumps(probe.requests[1]["messages"][0]["content"])
    assert (
        next(phase for phase in final["phases"] if phase["phase"] == "execute")["status"]
        == "completed"
    )


@pytest.mark.parametrize("running_service", [{"concurrent_model_requests": 1}], indirect=True)
async def test_configured_service_capacity_applies_across_sessions(running_service):
    _, client, probe, session_id = running_service
    capabilities = (await client.get("/api/v1/capabilities")).json()
    assert capabilities["limits"]["concurrent_model_requests"] == 1
    probe.hold = True
    first = (await create_turn(client, session_id, "first")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    other = (
        await seed_session(
            client,
            headers={"Idempotency-Key": "other"},
            json={"workspace_id": None, "execution_mode": "trusted_local"},
        )
    ).json()
    second = (await create_turn(client, other["id"], "second")).json()
    assert (await client.get(f"/api/v1/runs/{second['run_id']}")).json()["status"] == "queued"
    assert len(probe.requests) == 1
    probe.hold = False
    probe.releases[0].set()
    assert (await wait_status(client, first["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    assert (await wait_status(client, second["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"


async def test_different_sessions_can_have_model_requests_in_flight_together(running_service):
    _, client, probe, session_id = running_service
    probe.hold = True
    first = (await create_turn(client, session_id, "first")).json()
    other = (
        await seed_session(
            client,
            headers={"Idempotency-Key": "other"},
            json={"workspace_id": None, "execution_mode": "trusted_local"},
        )
    ).json()
    second = (await create_turn(client, other["id"], "second")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
        await probe.started.get()
    assert len(probe.requests) == 2
    for release in probe.releases:
        release.set()
    for run in [first, second]:
        assert (await wait_status(client, run["run_id"], {"succeeded", "failed"}))[
            "status"
        ] == "succeeded"
