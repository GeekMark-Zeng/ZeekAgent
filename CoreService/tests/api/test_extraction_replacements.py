"""Automatic extraction freezes candidates before model dispatch and rechecks publication."""

import asyncio
import json

import pytest

from tests.api.test_memory_extraction import extraction_job
from tests.api.test_memory_extraction import extractor as extractor
from tests.api.test_run_execution import create_turn


async def test_a_complete_relevant_preference_fits_in_the_extraction_request(extractor):
    _, client, session, calls, _ = extractor
    content = "Prefer Python. " + "Use the project tooling. " * 90
    response = await client.post(
        "/api/v1/memories",
        json={"content": content, "category": "preference", "scope": "user"},
        headers={"Idempotency-Key": "detailed"},
    )
    assert response.status_code == 201
    await create_turn(client, session["id"], "update", text="Prefer Rust over Python.")
    job = await extraction_job(client, {"succeeded", "failed"})
    assert job["status"] == "succeeded", job
    quoted = json.loads(calls[-1]["messages"][-1]["content"].partition("Conversation data:\n")[2])
    assert [entry["content"] for entry in quoted["replacement_candidates"]] == [
        response.json()["content"]
    ]


@pytest.mark.parametrize("scenario", ["replace", "changed", "unknown"])
async def test_model_replacement_must_name_a_frozen_unchanged_candidate(extractor, scenario):
    _, client, session, calls, controls = extractor
    response = await client.post(
        "/api/v1/memories",
        json={"content": "Prefer Python", "category": "preference", "scope": "user"},
        headers={"Idempotency-Key": "old"},
    )
    assert response.status_code == 201
    old = response.json()
    controls["replacement"] = {
        "content": "Prefer Rust",
        "supersedes": "unrelated-memory" if scenario == "unknown" else old["id"],
    }
    controls["release"].clear()
    await create_turn(
        client, session["id"], "new", text="I no longer prefer Python. Prefer Rust instead."
    )
    await asyncio.wait_for(controls["entered"].wait(), 10)
    try:
        if scenario == "changed":
            response = await client.patch(
                f"/api/v1/memories/{old['id']}",
                json={"content": "Prefer Go"},
                headers={"If-Match": '"1"'},
            )
            assert response.status_code == 200
    finally:
        controls["release"].set()
    job = await extraction_job(client, {"succeeded", "failed"})
    quoted = json.loads(calls[-1]["messages"][-1]["content"].partition("Conversation data:\n")[2])
    assert [item["id"] for item in quoted["replacement_candidates"]] == [old["id"]]
    current = (await client.get(f"/api/v1/memories/{old['id']}")).json()
    if scenario == "replace":
        assert job["status"] == "succeeded", job
        assert current["status"] == "superseded" and current["version"] == 2
        new = (await client.get(f"/api/v1/memories/{job['result']['memory_ids'][0]}")).json()
        assert new["supersedes"] == old["id"] and new["content"] == "Prefer Rust"
    elif scenario == "changed":
        assert job["status"] == "succeeded", job
        assert current["content"] == "Prefer Go" and current["status"] == "active"
        assert job["result"]["memory_ids"] == []
        assert any(
            item["code"] == "memory_replacement_stale" for item in job["result"]["diagnostics"]
        )
    else:
        assert job["status"] == "failed", job
        assert current == old
