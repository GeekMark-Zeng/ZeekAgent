"""Service shutdown retains frozen extraction work without replaying the completed main run."""

import asyncio

import httpx

from tests.api.test_memory_extraction import extraction_app, extraction_job
from tests.api.test_run_execution import create_turn
from tests.session_seeds import seed_session


async def test_service_restart_resumes_frozen_extraction_without_replaying_the_main_run(tmp_path):
    app, first_calls, controls = extraction_app(tmp_path)
    controls["release"].clear()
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
            await create_turn(client, session["id"], "first", text="I prefer Python")
            await asyncio.wait_for(controls["entered"].wait(), 5)
            original = (await client.get("/api/v1/memory-extraction-jobs")).json()["items"][0]
            assert original["status"] == "running"
    restarted, calls, _ = extraction_app(tmp_path)
    async with restarted.router.lifespan_context(restarted):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(restarted), base_url="http://127.0.0.1:8765"
        ) as client:
            job = await extraction_job(client, {"succeeded", "failed"})
            assert job["id"] == original["id"] and job["status"] == "succeeded"
            assert job["attempts"] == 2
            assert len(first_calls) == 2 and len(calls) == 1
            assert job["result"]["usage"]["total_tokens"] is None
            history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()[
                "items"
            ]
            assert len(history) == 2
