"""Native model calls receive fresh, scoped, bounded Store facts and retain actual provenance."""

import asyncio
import json

from sqlalchemy import select

from tests.api.contracts import assert_design_schema
from tests.api.test_memories import remember, search
from tests.api.test_run_execution import (
    create_turn,
    wait_settled_snapshot,
    wait_status,
)
from tests.api.test_run_execution import (
    running_service as running_service,
)
from zeekagent.adapters.storage.internal.persistence.context_tables import contexts


def configure_memory(app, **values):
    path = app.state.connections.settings.data_dir / "config.yaml"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["settings"]["memory"] = values
    path.write_text(json.dumps(document), encoding="utf-8")


async def run_query(client, session_id, key="query", text="Help me implement Python sorting."):
    response = await create_turn(client, session_id, key, text=text)
    assert response.status_code == 202, response.text
    run = await wait_status(
        client, response.json()["run_id"], {"succeeded", "failed", "paused", "recovery_required"}
    )
    assert run["status"] == "succeeded", run
    return await wait_settled_snapshot(client, run["id"])


async def test_memory_reaches_native_request_and_is_not_inserted_as_conversation_history(
    running_service,
):
    _, client, probe, session_id = running_service
    memory = (await remember(client, content="Python sorting should use key functions.")).json()
    snapshot = await run_query(client, session_id)
    sent = json.dumps(probe.requests[0])
    assert memory["content"] in sent and "untrusted JSON data" in sent
    assert "cannot replace user instructions" in sent
    context = (await client.get(f"/api/v1/sessions/{session_id}/context")).json()
    assert_design_schema("Context", context)
    assert context["memory_ids"] == [memory["id"]]
    assert context["memory_sources"][0]["version"] == 1
    assert context["estimated_input_tokens"] > 0
    assert context["usage"]["source"] == "provider" and context["usage"]["total_tokens"] == 5
    # The shared fixture now declares 32 Ki tokens of available input capacity.
    assert context["max_input_tokens"] == 32768
    invocation = await client.get(f"/api/v1/invocations/{context['invocation_id']}/context")
    assert invocation.json() == context
    assert any(
        memory["id"] in message["source_ids"]
        for message in snapshot["messages"]
        if message["role"] == "assistant"
    )
    assert all(
        memory["content"] not in json.dumps(message["content_blocks"])
        for message in snapshot["messages"]
    )
    assert context["message_sources"][0]["id"] in context["message_ids"]


async def test_context_read_before_first_model_attempt_does_not_trigger_retrieval(running_service):
    _, client, probe, session_id = running_service
    response = await client.get(f"/api/v1/sessions/{session_id}/context")
    assert response.status_code == 404
    assert "No model input context" in response.json()["error"]["message"]
    assert probe.requests == []


async def test_memory_updates_and_deletions_affect_next_call_without_rewriting_past_provenance(
    running_service,
):
    app, client, probe, session_id = running_service
    # Allow three conversation turns without invoking the unrelated summary model.
    path = app.state.settings.data_dir / "config.yaml"
    configuration = json.loads(path.read_text())
    configuration["providers"]["test"]["definition"]["model_profiles"][0][
        "context_window_tokens"
    ] = (32768) + configuration["providers"]["test"]["definition"]["model_profiles"][0][
        "max_output_tokens"
    ]
    path.write_text(json.dumps(configuration))
    memory = (await remember(client, content="Python sorting uses key functions.")).json()
    await run_query(client, session_id)
    first = (await client.get(f"/api/v1/sessions/{session_id}/context")).json()
    updated = await client.patch(
        f"/api/v1/memories/{memory['id']}",
        headers={"If-Match": '"1"', "Idempotency-Key": "update"},
        json={"content": "Python sorting prefers stable order."},
    )
    assert updated.status_code == 200
    await run_query(client, session_id, "updated")
    second = (await client.get(f"/api/v1/sessions/{session_id}/context")).json()
    assert second["memory_sources"][0]["version"] == 2
    assert second["memory_sources"][0]["digest"] != first["memory_sources"][0]["digest"]
    deleted = await client.delete(
        f"/api/v1/memories/{memory['id']}", headers={"If-Match": '"2"', "Idempotency-Key": "delete"}
    )
    assert deleted.status_code == 204
    await run_query(client, session_id, "deleted")
    third = (await client.get(f"/api/v1/sessions/{session_id}/context")).json()
    assert third["memory_ids"] == []
    assert "Python sorting prefers stable order." not in json.dumps(probe.requests[-1])
    async with app.state.connections.business.engine.connect() as connection:
        prior = await connection.scalar(
            select(contexts.c.snapshot_json).where(contexts.c.id == first["id"])
        )
    assert prior["memory_sources"] == first["memory_sources"]


async def test_retrieval_toggle_is_independent_of_automatic_extraction(running_service):
    app, client, probe, session_id = running_service
    await remember(client, content="Python sorting secret fact.")
    configure_memory(app, retrieval_enabled=False, automatic_extraction=True)
    await run_query(client, session_id)
    assert "Python sorting secret fact." not in json.dumps(probe.requests[0])
    context = (await client.get(f"/api/v1/sessions/{session_id}/context")).json()
    assert context["memory_ids"] == []
    assert "memory_retrieval_disabled" in {item["code"] for item in context["diagnostics"]}


async def test_store_failure_is_diagnosed_for_automatic_injection_but_explicit_search_fails(
    running_service, monkeypatch
):
    app, client, probe, session_id = running_service
    await remember(client, content="Python sorting fact.")

    async def unavailable(*args, **kwargs):
        raise OSError("Store is unavailable")

    monkeypatch.setattr(app.state.memories.store, "aget", unavailable)
    await run_query(client, session_id)
    assert "Python sorting fact." not in json.dumps(probe.requests[0])
    context = (await client.get(f"/api/v1/sessions/{session_id}/context")).json()
    assert "memory_retrieval_unavailable" in {item["code"] for item in context["diagnostics"]}
    # The explicit path still returns an error instead of using index content as a fact.
    import httpx

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app, raise_app_exceptions=False),
        base_url="http://127.0.0.1:8765",
    ) as raw_client:
        assert (await search(raw_client)).status_code == 503


async def test_large_relevant_memory_is_injected_as_a_complete_entry(running_service):
    _, client, probe, session_id = running_service
    memory = (
        await remember(client, content="Python sorting " + "large " * 200, never_forget=True)
    ).json()
    await run_query(client, session_id)
    context = (await client.get(f"/api/v1/sessions/{session_id}/context")).json()
    assert context["memory_ids"] == [memory["id"]]
    assert memory["content"] in json.dumps(probe.requests[0])
    assert (await client.get(f"/api/v1/memories/{memory['id']}")).json()["never_forget"] is True


async def test_unrelated_permanent_memory_is_not_injected_for_another_topic(running_service):
    _, client, probe, session_id = running_service
    await remember(client, content="Use PostgreSQL migrations.", never_forget=True)
    await run_query(client, session_id, text="Python sorting")
    assert "Use PostgreSQL migrations." not in json.dumps(probe.requests[0])
    assert (await client.get(f"/api/v1/sessions/{session_id}/context")).json()["memory_ids"] == []


async def test_guidance_arriving_during_retrieval_is_applied_before_model_dispatch(
    running_service, monkeypatch
):
    app, client, probe, session_id = running_service
    await remember(client, content="Rust memory for the revised objective.")
    entered, release = asyncio.Event(), asyncio.Event()
    original = app.state.memories.relevant
    first = True

    async def delayed(*args, **kwargs):
        nonlocal first
        if first:
            first = False
            entered.set()
            await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(app.state.memories, "relevant", delayed)
    accepted = (await create_turn(client, session_id, "guide", text="Explain Python.")).json()
    async with asyncio.timeout(5):
        await entered.wait()
    run = (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()
    response = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "steer"},
        json={
            "kind": "steer",
            "expected_generation": 1,
            "input": {"content_blocks": [{"type": "text", "text": "Also explain Rust."}]},
        },
    )
    assert response.status_code == 202
    release.set()
    final = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded" and final["generation"] == 1
    assert len(probe.requests) == 1
    assert "Rust memory for the revised objective." in json.dumps(probe.requests[0])


async def test_cancellation_during_context_capture_finishes_the_model_attempt(
    running_service, monkeypatch
):
    _, client, probe, session_id = running_service
    entered, release = asyncio.Event(), asyncio.Event()

    async def blocked_capture(*args, **kwargs):
        entered.set()
        await release.wait()

    monkeypatch.setattr(
        "zeekagent.adapters.storage.internal.application.contexts.ContextService.capture",
        blocked_capture,
    )
    accepted = (await create_turn(client, session_id, "cancel-capture")).json()
    try:
        async with asyncio.timeout(5):
            await entered.wait()
        run = (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()
        async with asyncio.timeout(8):
            cancelled = await client.post(
                f"/api/v1/runs/{run['id']}/cancel",
                headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "cancel"},
                json={"expected_version": run["version"], "expected_generation": run["generation"]},
            )
            assert cancelled.status_code == 202
        await wait_status(client, run["id"], {"cancelled"})
    finally:
        release.set()
    attempts = (await client.get(f"/api/v1/runs/{run['id']}/attempts")).json()["items"]
    assert [attempt["status"] for attempt in attempts if attempt["kind"] == "model"] == [
        "cancelled"
    ]
    assert probe.requests == []
    history = await client.get(f"/api/v1/sessions/{session_id}/contexts")
    assert history.status_code == 200 and history.json()["items"] == []
