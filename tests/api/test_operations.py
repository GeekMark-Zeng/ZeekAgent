"""Stable operation state prevents blind retries and requires immutable reconciliation evidence."""

from dataclasses import replace

import httpx
import pytest
from sqlalchemy import select

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_events import seed_run
from zeekagent.adapters.engines.langgraph.agent.internal.application.async_run_waits import (
    require_known_effects,
)
from zeekagent.adapters.storage.api.agent_task_leases import TaskLeaseStore
from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.adapters.storage.api.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import ExecutionContext


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
    ) as client:
        yield client


@pytest.fixture
async def running(app):
    await seed_run(app)
    run = await app.state.runs.claim("test-worker")
    assert run is not None
    return run


async def register(app, run, key="effect", action=None):
    return await app.state.operations.register(
        key,
        action or {"tool": "write_file", "arguments": {"content": "new"}},
        {"path": "example.txt"},
        ExecutionContext(mode="trusted_local"),
        run_id=run.id,
        generation=run.generation,
    )


async def evidence(client):
    response = await client.post(
        "/api/v1/artifacts",
        headers={"Idempotency-Key": "evidence"},
        files={"file": ("evidence.txt", b"Verified resulting bytes", "text/plain")},
        data={"purpose": "evidence"},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def unknown(app, run):
    operation = await register(app, run)
    lease = await app.state.operations.record_start(operation.id, operation.version)
    return await app.state.operations.record_result(lease, "unknown", None)


async def test_stable_operation_reuses_verified_result_and_rejects_changed_action(
    app, client, running
):
    operation = await register(app, running)
    assert (await register(app, running)).id == operation.id
    lease = await app.state.operations.record_start(operation.id, 1)
    completed = await app.state.operations.record_result(lease, "succeeded", {"written": True})
    assert (
        await app.state.operations.record_result(lease, "succeeded", {"written": True})
    ).version == completed.version
    assert (await register(app, running)).result == {"written": True}
    with pytest.raises(ServiceError) as changed:
        await register(app, running, action={"tool": "delete_file"})
    assert changed.value.code == ErrorCode.DEPENDENCY_CONFLICT
    response = await client.get(f"/api/v1/operations/{operation.id}")
    assert response.json() == completed.model_dump(mode="json")
    assert_design_schema("Operation", response.json())
    page = await client.get(f"/api/v1/runs/{running.id}/operations")
    assert_design_schema("OperationPage", page.json())
    assert page.json()["items"][0]["id"] == operation.id


async def test_effect_attempt_identity_cannot_overwrite_another_attempt(app, running):
    operation = await register(app, running)
    lease = await app.state.operations.record_start(operation.id, 1)
    with pytest.raises(ServiceError) as stale:
        await app.state.operations.record_result(
            replace(lease, token="other-attempt"), "succeeded", None
        )
    assert stale.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert (await app.state.operations.get(operation.id)).status == "running"


@pytest.mark.parametrize("assigned", [False, True], ids=["unassigned", "lease-released"])
async def test_only_an_invocation_with_an_active_child_lease_can_keep_a_running_effect(
    app, running, assigned
):
    database = app.state.connections.business
    repository = AgentTaskRepository(database, running.development_id)
    task = await repository.create(
        "inspect",
        AgentTaskContract(
            title="Inspect",
            task="Read the ledger",
            purpose="analysis",
            acceptance_criteria=["Total"],
        ),
        running.id,
        running.generation,
    )
    leases = TaskLeaseStore(database, "worker")
    lease = await leases.acquire(task.id)
    assert lease is not None
    invocation_id = None
    if assigned:
        journal = ExecutionJournal(database)
        parent = await journal.begin_invocation(running.id, running.generation, "parent")
        child = await journal.begin_invocation(
            running.id, running.generation, "child", parent_id=parent.id, kind="subagent"
        )
        invocation_id = child.id
    task = await repository.change(
        task.id, task.revision, status="running", invocation_id=invocation_id
    )
    operation = await app.state.operations.register(
        "owned-write",
        {"tool": "write_file"},
        {"path": "ledger.txt"},
        ExecutionContext(mode="trusted_local"),
        run_id=running.id,
        generation=running.generation,
        invocation_id=invocation_id,
    )
    assert operation.invocation_id == task.invocation_id == invocation_id
    await app.state.operations.record_start(operation.id, operation.version)
    if assigned:
        async with database.transaction() as transaction:
            await require_known_effects(transaction, running.id)
        await leases.release(task.id, lease.token)
    async with database.transaction() as transaction:
        with pytest.raises(ServiceError) as unknown:
            await require_known_effects(transaction, running.id)
    assert unknown.value.code == ErrorCode.OPERATION_RESULT_UNKNOWN
    assert unknown.value.details["operation_id"] == operation.id


async def test_unknown_effect_cannot_be_dispatched_without_reconciliation(app, running):
    operation = await unknown(app, running)
    with pytest.raises(ServiceError) as error:
        await app.state.operations.record_start(operation.id, operation.version)
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT


@pytest.mark.parametrize(
    "outcome,status",
    [
        ("confirmed_succeeded", "succeeded"),
        ("confirmed_not_executed", "not_started"),
        ("abort", "failed"),
    ],
)
async def test_reconciliation_records_evidence_and_does_not_execute(
    app, client, running, outcome, status
):
    operation = await unknown(app, running)
    artifact = await evidence(client)
    path = f"/api/v1/operations/{operation.id}/resolutions"
    request = {
        "expected_version": operation.version,
        "action_digest": operation.action_digest,
        "outcome": outcome,
        "evidence_artifact_ids": [artifact["id"]],
        "note": "Inspected the target.",
    }
    headers = {"If-Match": f'"{operation.version}"', "Idempotency-Key": "resolution"}
    response = await client.post(path, json=request, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == status
    assert (await client.post(path, json=request, headers=headers)).json() == response.json()
    async with app.state.connections.business.engine.connect() as connection:
        pinned = (await connection.execute(select(retention_pins.c.target_id))).scalars().all()
    assert pinned == [artifact["id"]]
    assert (await app.state.runs.get(running.id)).generation == running.generation


async def test_reconciliation_requires_current_version_matching_digest_and_real_evidence(
    app, client, running
):
    operation = await unknown(app, running)
    artifact = await evidence(client)
    path = f"/api/v1/operations/{operation.id}/resolutions"
    request = {
        "expected_version": operation.version,
        "action_digest": operation.action_digest,
        "outcome": "abort",
        "evidence_artifact_ids": [artifact["id"]],
        "note": "Inspected target.",
    }
    assert (
        await client.post(path, json=request, headers={"Idempotency-Key": "missing-etag"})
    ).status_code == 428
    headers = {"If-Match": f'"{operation.version}"', "Idempotency-Key": "invalid"}
    invalid = await client.post(
        path, json={**request, "action_digest": "sha256:" + "0" * 64}, headers=headers
    )
    assert invalid.status_code == 409
    missing = await client.post(
        path, json={**request, "evidence_artifact_ids": ["missing"]}, headers=headers
    )
    assert missing.status_code == 404
    bad_version = await client.post(path, json={**request, "expected_version": 1}, headers=headers)
    assert bad_version.status_code == 422
    assert (await app.state.operations.get(operation.id)).status == "unknown"


async def test_recovery_marks_running_effect_unknown_and_holds_run_for_reconciliation(app, running):
    operation = await register(app, running)
    lease = await app.state.operations.record_start(operation.id, 1)
    assert await app.state.operations.recover() == 1
    assert (await app.state.operations.get(operation.id)).status == "unknown"
    run = await app.state.runs.get(running.id)
    assert run.status == "recovery_required"
    assert run.session_id == running.session_id
    assert await app.state.runs.claim("new-worker") is None
    with pytest.raises(ServiceError):
        await app.state.operations.record_result(lease, "succeeded", "late")


@pytest.mark.parametrize("record_unknown", [False, True])
async def test_unknown_operation_overrides_restartable_job_policy(app, record_unknown):
    accepted = await app.state.jobs.enqueue(
        "model_discovery", "/internal/test", "job", {}, {}, recovery_policy="restart"
    )
    lease = await app.state.jobs.claim_next({"model_discovery"})
    assert lease is not None
    operation = await app.state.operations.register(
        "effect",
        {"tool": "test"},
        {"target": "resolved"},
        ExecutionContext(mode="trusted_local"),
        job_id=lease.job.id,
    )
    effect = await app.state.operations.record_start(operation.id, 1)
    if record_unknown:
        await app.state.operations.record_result(effect, "unknown", None)
    await app.state.operations.recover()
    await app.state.jobs.recover_interrupted()
    assert (await app.state.jobs.get(accepted.body["job_id"])).status == "recovery_required"
    assert await app.state.jobs.claim_next({"model_discovery"}) is None


async def test_start_rechecks_run_is_active(app, running):
    operation = await register(app, running)
    await app.state.runs.finish(running.id, running.generation, "succeeded")
    with pytest.raises(ServiceError) as stopped:
        await app.state.operations.record_start(operation.id, 1)
    assert stopped.value.code == ErrorCode.DEPENDENCY_CONFLICT
