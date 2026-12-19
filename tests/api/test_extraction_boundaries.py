"""Incremental extraction, prepared-result recovery, and explicit deletion boundaries."""

import asyncio
import json

import pytest
from langchain_core.messages import convert_to_messages

from tests.api.test_memory_extraction import extraction_job
from tests.api.test_memory_extraction import extractor as extractor
from tests.api.test_run_execution import create_turn, wait_status
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import estimate_input
from zeekagent.domain.memory_extraction import ExtractedFact


async def test_later_jobs_use_only_new_source_versions_and_deduplicate_facts(extractor):
    _, client, session, calls, _ = extractor
    await create_turn(client, session["id"], "first", text="I prefer Python")
    first = await extraction_job(client, {"succeeded"})
    accepted = (
        await create_turn(
            client, session["id"], "second", text="Keep using Python", development_action="new"
        )
    ).json()
    await wait_status(client, accepted["run_id"], {"succeeded"})
    async with asyncio.timeout(15):
        while True:
            second = await extraction_job(client, {"succeeded"})
            if second["id"] != first["id"]:
                break
            await asyncio.sleep(0.02)
    assert second["result"]["memory_ids"] == first["result"]["memory_ids"]
    assert second["result"]["source_digest"] != first["result"]["source_digest"]
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    quoted = json.loads(calls[-1]["messages"][-1]["content"].partition("Conversation data:\n")[2])
    assert set(quoted["allowed_source_ids"]) == {item["id"] for item in history[2:]}
    assert len((await client.get("/api/v1/memories")).json()["items"]) == 1


async def test_saved_extraction_result_is_reused_when_fact_publication_retries(
    extractor, monkeypatch
):
    app, client, session, calls, _ = extractor
    original = app.state.memories.create_extracted
    attempts = 0

    async def fail_once(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("Temporary publication failure")
        return await original(*args, **kwargs)

    monkeypatch.setattr(app.state.memories, "create_extracted", fail_once)
    await create_turn(client, session["id"], "first", text="I prefer Python")
    job = await extraction_job(client, {"succeeded", "failed"})
    assert job["status"] == "succeeded" and job["attempts"] == 2
    assert attempts == 2 and len(calls) == 2
    assert len(job["result"]["memory_ids"]) == 1


async def test_deleted_extraction_source_cannot_reappear_as_a_paraphrased_fact(extractor):
    app, client, session, _, _ = extractor
    await create_turn(client, session["id"], "first", text="I prefer Python")
    job = await extraction_job(client, {"succeeded"})
    memory = await app.state.memories.get(job["result"]["memory_ids"][0])
    assert (
        await client.delete(f"/api/v1/memories/{memory.id}", headers={"If-Match": '"1"'})
    ).status_code == 204
    fact = ExtractedFact(
        content="Likes developing in Python",
        category="preference",
        scope="user",
        confidence=0.9,
        source_ids=memory.source_ids,
    )
    result = await app.state.memories.create_extracted(
        fact,
        workspace_id=None,
        source_digest="different-extraction-input",
        source_ids=memory.source_ids,
        job_id="another-extraction",
    )
    assert result is None
    assert (await client.get("/api/v1/memories")).json()["items"] == []


async def test_automatic_extraction_disabled_before_acceptance_creates_no_job(extractor):
    app, client, session, calls, _ = extractor
    path = app.state.connections.settings.data_dir / "config.yaml"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["settings"]["memory"]["automatic_extraction"] = False
    path.write_text(json.dumps(document), encoding="utf-8")
    accepted = (await create_turn(client, session["id"], "first", text="I prefer Python")).json()
    await wait_status(client, accepted["run_id"], {"succeeded"})
    assert (await client.get("/api/v1/memory-extraction-jobs")).json()["items"] == []
    assert len(calls) == 1


@pytest.mark.parametrize("window,fallback", [(2048, None), (4096, None), (4096, 1536)])
async def test_large_new_history_is_extracted_in_bounded_model_segments(
    extractor, window, fallback
):
    app, client, session, calls, _ = extractor
    path = app.state.connections.settings.data_dir / "config.yaml"
    document = json.loads(path.read_text(encoding="utf-8"))
    profiles = document["providers"]["test"]["definition"]["model_profiles"]
    # Exercise extraction segmentation independently of the main Agent's tool prompt size.
    profiles[0]["context_window_tokens"] = 32768 + profiles[0]["max_output_tokens"]
    profiles.append(
        {
            **profiles[0],
            "name": "extraction",
            "context_window_tokens": window + profiles[0]["max_output_tokens"],
        }
    )
    document["settings"]["memory"]["extraction_model_ref"] = "test/extraction"
    if fallback:
        profiles.append(
            {
                **profiles[0],
                "name": "compact",
                "context_window_tokens": fallback + profiles[0]["max_output_tokens"],
            }
        )
        document["providers"]["test"]["definition"]["fallback_model_refs"] = ["test/compact"]
    path.write_text(json.dumps(document), encoding="utf-8")
    text = "I prefer Python. " * 900
    accepted = (await create_turn(client, session["id"], "large", text=text)).json()
    await wait_status(client, accepted["run_id"], {"succeeded"})
    job = await extraction_job(client, {"succeeded", "failed"})
    assert job["status"] == "succeeded", job
    if not fallback:
        assert len(calls[1:]) == {2048: 3, 4096: 2}[window]
    assert all(item["model"] == "extraction" for item in calls[1:])
    assert len(job["result"]["memory_ids"]) == 1
    quoted = []
    for item in calls[1:]:
        assert item["max_completion_tokens"] == profiles[0]["max_output_tokens"]
        assert estimate_input([convert_to_messages(item["messages"])], item).total <= (
            fallback or window
        )
        quoted.append(
            json.loads(item["messages"][-1]["content"].partition("Conversation data:\n")[2])
        )
    rebuilt = "".join(part["segment"] for part in quoted)
    assert text in rebuilt
    assert rebuilt.count("I prefer Python. ") == 900
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    assert {key for part in quoted for key in part["allowed_source_ids"]} == {
        message["id"] for message in history
    }
    if fallback:
        assert len(calls) > 3
        assert all(len(item["messages"][-1]["content"]) < 6000 for item in calls[1:])


async def test_pending_extraction_keeps_its_provider_dependency_after_configuration_changes(
    extractor,
):
    app, client, session, _, controls = extractor
    controls["release"].clear()
    await create_turn(client, session["id"], "first", text="I prefer Python")
    try:
        await asyncio.wait_for(controls["entered"].wait(), 5)
        path = app.state.connections.settings.data_dir / "config.yaml"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["settings"]["default_model_ref"] = None
        document["settings"]["memory"]["automatic_extraction"] = False
        path.write_text(json.dumps(document), encoding="utf-8")
        provider = (await client.get("/api/v1/providers")).json()["items"][0]
        response = await client.delete(
            f"/api/v1/providers/{provider['id']}", headers={"If-Match": f'"{provider["version"]}"'}
        )
        assert response.status_code == 409
        assert "job:" in response.text
    finally:
        controls["release"].set()
