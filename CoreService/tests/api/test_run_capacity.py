"""Run admission is bounded separately from model requests and retains queued progress."""

import asyncio
import os

import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.session_seeds import seed_session


@pytest.mark.parametrize(
    "running_service", [{"concurrent_runs": 1, "concurrent_model_requests": 3}], indirect=True
)
async def test_run_slots_queue_other_sessions_without_consuming_or_replaying_them(running_service):
    _, client, probe, session_id = running_service
    probe.hold = True
    first = (await create_turn(client, session_id, "first")).json()
    async with asyncio.timeout(10):
        await probe.started.get()
    try:
        other = await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "other"},
        )
        second = (await create_turn(client, other.json()["id"], "second")).json()
        await asyncio.sleep(0.2)
        assert (await client.get(f"/api/v1/runs/{second['run_id']}")).json()["status"] == "queued"
        assert len(probe.requests) == 1
    finally:
        probe.hold = False
        for release in probe.releases:
            release.set()
    for accepted in (first, second):
        run = await wait_status(
            client, accepted["run_id"], {"succeeded", "failed"}, timeout_seconds=15
        )
        assert run["status"] == "succeeded"
        assert run["checkpoint_sync"] == "confirmed"
    assert len(probe.requests) == 2


@pytest.mark.parametrize(
    "running_service", [{"concurrent_runs": 12, "concurrent_model_requests": 10}], indirect=True
)
@pytest.mark.skipif(
    os.environ.get("ZEEK_LOAD_TEST") != "1",
    reason="Timing-sensitive load acceptance runs in isolation",
)
async def test_model_saturation_keeps_health_and_cancellation_available(running_service):
    _, client, probe, session_id = running_service
    probe.hold = True
    accepted = []
    try:
        for index in range(13):
            if index:
                response = await seed_session(
                    client,
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                    headers={"Idempotency-Key": f"session-{index}"},
                )
                session_id = response.json()["id"]
            accepted.append((await create_turn(client, session_id, f"turn-{index}")).json())
        async with asyncio.timeout(30):
            for _ in range(10):
                await probe.started.get()
        await asyncio.sleep(0.1)
        assert len(probe.requests) == 10
        async with asyncio.timeout(1):
            assert (await client.get("/api/v1/health")).json()["status"] == "ok"
            queued = (await client.get(f"/api/v1/runs/{accepted[-1]['run_id']}")).json()
            assert queued["status"] == "queued"
            cancellation = await client.post(
                f"/api/v1/runs/{queued['id']}/cancel",
                headers={"Idempotency-Key": "cancel-queued", "If-Match": f'"{queued["version"]}"'},
                json={
                    "expected_version": queued["version"],
                    "expected_generation": queued["generation"],
                },
            )
            assert cancellation.status_code == 202
    finally:
        probe.hold = False
        for release in probe.releases:
            release.set()
    for run in accepted[:-1]:
        final = await wait_status(
            client, run["run_id"], {"succeeded", "failed"}, timeout_seconds=30
        )
        assert final["status"] == "succeeded"
        assert final["checkpoint_sync"] == "confirmed"
    assert (await wait_status(client, accepted[-1]["run_id"], {"cancelled"}))[
        "status"
    ] == "cancelled"
    assert len(probe.requests) == 12
