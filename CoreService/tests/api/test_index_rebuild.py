"""Scoped index jobs expose progress and recover interrupted publication."""

import asyncio
import json

import pytest
from langgraph.store.base import PutOp
from langgraph.store.sqlite import AsyncSqliteStore

from tests.api.contracts import assert_design_schema
from tests.api.test_memories import remember, search
from tests.api.test_semantic_memories import semantic as semantic
from zeekagent.domain.errors import ErrorCode, ServiceError


async def create(client, index_name="memory_semantic", key="index", **values):
    response = await client.post(
        "/api/v1/memory-index-jobs",
        json={"index_name": index_name, **values},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 202, response.text
    assert_design_schema("JobAccepted", response.json())
    return response.json()


async def finish(app):
    lease = await app.state.jobs.claim_next({"index_rebuild"})
    result = await app.state.index_rebuild.execute(lease)
    progress = await app.state.jobs.get(lease.job.id)
    job = await app.state.jobs.finish(lease, "succeeded", result=result)
    assert_design_schema("Job", job.model_dump(mode="json"))
    return job, progress


@pytest.mark.parametrize("index_name", ["memory_keyword", "memory_semantic"])
async def test_index_job_indexes_only_its_scope_and_records_reconnectable_progress(
    semantic, tmp_path, index_name
):
    app, client, calls, *_ = semantic
    await remember(client, content="Prefer cats")
    root = tmp_path / "project"
    root.mkdir()
    workspace = (
        await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(root)},
            headers={"Idempotency-Key": "workspace"},
        )
    ).json()
    project_memory = await remember(
        client,
        content="Prefer dogs",
        key="project",
        scope="workspace",
        workspace_id=workspace["id"],
    )
    assert project_memory.status_code == 201, project_memory.text
    accepted = await create(client, index_name)
    assert await create(client, index_name) == accepted
    job, progress = await finish(app)
    assert job.result.items_indexed == 1 and job.result.scope == "user"
    assert job.result.items_skipped == 0
    details = next(
        item.details for item in progress.diagnostics if item.code == "index_rebuild_progress"
    )
    assert details["processed"] == details["total"] == 1
    page = (
        await client.get(
            "/api/v1/memory-index-jobs", params={"status": "succeeded", "index_name": index_name}
        )
    ).json()
    assert [item["id"] for item in page["items"]] == [job.id]
    if index_name == "memory_keyword":
        assert calls == []
    else:
        assert [value for request in calls for value in request["input"]] == ["Prefer cats"]
        assert job.result.usage.total_tokens == 3
        count = len(calls)
        assert (await search(client, "feline", mode="semantic")).status_code == 200
        assert len(calls) == count + 1
    assert (await search(client, "cats", mode="keyword")).json()["items"]
    await create(
        client, index_name, key="project-index", scope="workspace", workspace_id=workspace["id"]
    )
    project_job, _ = await finish(app)
    assert (
        project_job.result.items_indexed == 1 and project_job.result.workspace_id == workspace["id"]
    )
    assert project_job.result.scope == "workspace"


async def test_rebuild_replaces_an_existing_vector_instead_of_only_warming_missing_entries(
    semantic,
):
    app, client, calls, *_ = semantic
    await remember(client, content="Prefer cats")
    assert (await search(client, "feline", mode="semantic")).status_code == 200
    before = len(calls)
    await create(client)
    job, _ = await finish(app)
    assert job.result.items_indexed == 1
    assert len(calls) == before + 1 and calls[-1]["input"] == ["Prefer cats"]


async def test_rebuild_resume_reuses_vectors_committed_before_progress_was_saved(
    semantic, monkeypatch
):
    app, client, calls, *_ = semantic
    await remember(client, content="Prefer cats")
    accepted = await create(client)
    original = app.state.index_rebuild.persist
    interrupted = False

    async def fail_once(lease, payload, total):
        nonlocal interrupted
        if payload.cursor and not interrupted:
            interrupted = True
            raise RuntimeError("Progress publication interrupted")
        await original(lease, payload, total)

    monkeypatch.setattr(app.state.index_rebuild, "persist", fail_once)
    lease = await app.state.jobs.claim_next({"index_rebuild"})
    with pytest.raises(RuntimeError):
        await app.state.index_rebuild.execute(lease)
    failed = await app.state.jobs.finish(lease, "failed")
    before = len(calls)
    response = await client.post(
        f"/api/v1/jobs/{failed.id}/resume",
        json={"expected_version": failed.version},
        headers={"If-Match": f'"{failed.version}"', "Idempotency-Key": "resume"},
    )
    assert response.status_code == 202, response.text
    job, _ = await finish(app)
    assert job.id == accepted["job_id"] and job.result.items_indexed == 1
    assert len(calls) == before
    assert job.result.usage.total_tokens is None
    assert job.result.diagnostics[0].code == "index_usage_incomplete"


async def test_provider_target_change_stops_a_queued_rebuild_before_embedding(semantic):
    app, client, calls, path, document, _ = semantic
    await remember(client, content="Prefer cats")
    await create(client)
    document["providers"]["test"]["definition"]["embedding_profile"]["model"] = "different"
    path.write_text(json.dumps(document), encoding="utf-8")
    lease = await app.state.jobs.claim_next({"index_rebuild"})
    with pytest.raises(ServiceError) as changed:
        await app.state.index_rebuild.execute(lease)
    assert changed.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert calls == []


async def test_fact_deleted_during_embedding_is_not_counted_as_current_or_returned(semantic):
    app, client, _, _, _, gate = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    await create(client)
    gate.update(paused=True, text="Prefer cats")
    lease = await app.state.jobs.claim_next({"index_rebuild"})
    task = asyncio.create_task(app.state.index_rebuild.execute(lease))
    try:
        await asyncio.wait_for(gate["entered"].wait(), 5)
        assert (
            await client.delete(f"/api/v1/memories/{memory['id']}", headers={"If-Match": '"1"'})
        ).status_code == 204
        gate["release"].set()
        result = await asyncio.wait_for(task, 5)
        assert result.items_indexed == 0 and result.items_skipped == 1
        assert (await search(client, "feline", mode="semantic")).json()["items"] == []
    finally:
        gate["release"].set()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("semantic", [{"executor": True}], indirect=True)
async def test_http_accepted_index_job_runs_without_a_client_poll_trigger(semantic):
    _, client, calls, *_ = semantic
    await remember(client, content="Prefer cats")
    accepted = await create(client)
    async with asyncio.timeout(15):
        while True:
            job = (await client.get(f"/api/v1/jobs/{accepted['job_id']}")).json()
            if job["status"] in {"succeeded", "failed"}:
                break
            await asyncio.sleep(0.02)
    assert job["status"] == "succeeded", job
    assert job["result"]["items_indexed"] == 1 and len(calls) == 1


@pytest.mark.parametrize("cleanup", [False, True])
async def test_partial_native_put_cannot_be_mistaken_for_a_completed_rebuild(
    semantic, monkeypatch, cleanup
):
    app, client, _, *_ = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    await create(client)
    original = AsyncSqliteStore.abatch
    interrupted = False

    async def partial(store, operations):
        nonlocal interrupted
        batch = list(operations)
        for op in batch:
            if isinstance(op, PutOp) and op.namespace[0] == "zeek_memory_index" and not interrupted:
                interrupted = True
                await original(store, [PutOp(op.namespace, op.key, op.value, index=False)])
                raise OSError("The vector write failed after committing item metadata")
        return await original(store, batch)

    monkeypatch.setattr(AsyncSqliteStore, "abatch", partial)
    lease = await app.state.jobs.claim_next({"index_rebuild"})
    with pytest.raises(OSError):
        await app.state.index_rebuild.execute(lease)
    assert interrupted
    job = await app.state.jobs.finish(lease, "failed")
    if cleanup:
        await app.state.memories.prune_semantic_projections()
    response = await client.post(
        f"/api/v1/jobs/{job.id}/resume",
        json={"expected_version": job.version},
        headers={"If-Match": f'"{job.version}"', "Idempotency-Key": "resume-partial"},
    )
    assert response.status_code == 202, response.text
    job, _ = await finish(app)
    assert job.result.items_indexed == 1
    result = (await search(client, "feline", mode="semantic")).json()
    assert [item["memory"]["id"] for item in result["items"]] == [memory["id"]]


async def cancel(client, job, key="cancel-index"):
    response = await client.post(
        f"/api/v1/memory-index-jobs/{job['id']}/cancel",
        json={"expected_version": job["version"]},
        headers={"If-Match": f'"{job["version"]}"', "Idempotency-Key": key},
    )
    assert response.status_code == 200, response.text
    assert_design_schema("Job", response.json())
    return response.json()


@pytest.mark.parametrize("claimed", [False, True])
async def test_cancelled_rebuild_cannot_dispatch_or_publish_from_a_stale_lease(semantic, claimed):
    app, client, calls, *_ = semantic
    await remember(client, content="Prefer cats")
    accepted = await create(client)
    lease = await app.state.jobs.claim_next({"index_rebuild"}) if claimed else None
    job = (await client.get(f"/api/v1/jobs/{accepted['job_id']}")).json()
    cancelled = await cancel(client, job)
    assert cancelled["status"] == "cancelled"
    assert await cancel(client, job) == cancelled
    assert await app.state.jobs.claim_next({"index_rebuild"}) is None
    if lease is not None:
        with pytest.raises(ServiceError) as stopped:
            await app.state.index_rebuild.execute(lease)
        assert stopped.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert calls == []


@pytest.mark.parametrize("semantic", [{"executor": True}], indirect=True)
async def test_running_rebuild_cancellation_releases_the_embedding_slot(semantic):
    _, client, calls, _, _, gate = semantic
    await remember(client, content="Prefer cats")
    gate.update(paused=True, text="Prefer cats")
    accepted = await create(client)
    try:
        await asyncio.wait_for(gate["entered"].wait(), 5)
        job = (await client.get(f"/api/v1/jobs/{accepted['job_id']}")).json()
        assert job["status"] == "running"
        cancelled = await cancel(client, job)
        assert cancelled["status"] == "cancelled"
    finally:
        gate["release"].set()
        gate["paused"] = False
    next_job = await create(client, key="after-cancel")
    async with asyncio.timeout(10):
        while True:
            result = (await client.get(f"/api/v1/jobs/{next_job['job_id']}")).json()
            if result["status"] in {"succeeded", "failed"}:
                break
            await asyncio.sleep(0.02)
    assert result["status"] == "succeeded", result
    assert len(calls) == 2
    assert (await client.get(f"/api/v1/jobs/{accepted['job_id']}")).json()["status"] == "cancelled"


async def test_queued_index_provider_remains_protected_after_default_selection_is_removed(semantic):
    _, client, _, path, document, _ = semantic
    await create(client)
    document["settings"]["memory"].pop("embedding_provider_ref")
    path.write_text(json.dumps(document), encoding="utf-8")
    providers = (await client.get("/api/v1/providers")).json()["items"]
    provider = providers[0]
    result = await client.delete(
        f"/api/v1/providers/{provider['id']}", headers={"If-Match": f'"{provider["version"]}"'}
    )
    assert result.status_code == 409, result.text


@pytest.mark.parametrize(
    "body",
    [
        {"index_name": "memory_keyword", "scope": "workspace"},
        {"index_name": "memory_keyword", "scope": "user", "workspace_id": "not-a-workspace"},
    ],
)
async def test_invalid_index_scope_does_not_create_a_job(semantic, body, tmp_path):
    _, client, calls, *_ = semantic
    if "workspace_id" in body:
        # A visible resource reaches scope validation instead of the lifecycle 404 guard.
        root = tmp_path / "scope-project"
        root.mkdir()
        workspace = await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(root)},
            headers={"Idempotency-Key": "scope-workspace"},
        )
        assert workspace.status_code == 201
        body = {**body, "workspace_id": workspace.json()["id"]}
    result = await client.post(
        "/api/v1/memory-index-jobs", json=body, headers={"Idempotency-Key": "invalid-scope"}
    )
    assert result.status_code == 422
    assert (await client.get("/api/v1/memory-index-jobs")).json()["items"] == []
    assert calls == []


async def test_index_cancellation_cannot_stop_a_different_job_kind(semantic):
    app, client, calls, *_ = semantic
    accepted = await app.state.jobs.enqueue(
        "provider_test", "/internal/test-provider", "other-job", {}, {}, recovery_policy="restart"
    )
    job = await app.state.jobs.get(accepted.body["job_id"])
    response = await client.post(
        f"/api/v1/memory-index-jobs/{job.id}/cancel",
        json={"expected_version": job.version},
        headers={"If-Match": f'"{job.version}"', "Idempotency-Key": "wrong-kind"},
    )
    assert response.status_code == 404
    assert (await app.state.jobs.get(job.id)).status == "queued"
    assert calls == []
