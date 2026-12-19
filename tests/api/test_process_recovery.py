"""Recover process projections from durable effect facts without duplicating commands."""

import asyncio
import sys

import pytest
from sqlalchemy import insert

from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from tests.api.test_operations import evidence, register
from tests.api.test_operations import running as running
from tests.api.test_processes import launch
from zeekagent.adapters.engines.langgraph.execution.internal.application.processes import (
    ProcessService,
)
from zeekagent.adapters.storage.api.event_log import EventScope
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import content_digest, utc_now


async def test_saved_receipt_repairs_failed_process_projection_without_reexecution(
    app, client, running, tmp_path, monkeypatch
):
    original = app.state.processes._finish

    async def fail_projection(*args, **kwargs):
        raise OSError("Interrupted projection write")

    monkeypatch.setattr(app.state.processes, "_finish", fail_projection)
    target = tmp_path / "effects.txt"
    resource, operation = await launch(
        app,
        running,
        tmp_path,
        "from pathlib import Path; p=Path('effects.txt'); "
        "p.write_text(p.read_text()+'x' if p.exists() else 'x'); print('saved output')",
    )
    with pytest.raises(OSError):
        await app.state.processes.wait(resource.id)
    assert (await app.state.operations.get(operation.id)).status == "succeeded"
    monkeypatch.setattr(app.state.processes, "_finish", original)
    await app.state.processes.recover()
    recovered = await app.state.processes.get(resource.id)
    assert recovered.status == "exited"
    assert recovered.exit_code == 0
    assert (
        await client.get(f"/api/v1/artifacts/{recovered.stdout_artifact_id}/content")
    ).text.strip() == "saved output"
    assert target.read_text() == "x"
    await app.state.processes.recover()
    assert (await app.state.processes.get(resource.id)).version == recovered.version


async def test_interrupted_before_effect_start_can_resume_same_process_identity(
    app, running, tmp_path
):
    operation = await register(app, running, key="not-started")
    entered = asyncio.Event()

    async def interrupted():
        entered.set()
        await asyncio.Event().wait()

    process = await app.state.processes.launch(
        operation,
        running,
        "attempt-before",
        [sys.executable, "-c", "from pathlib import Path; Path('launched.txt').write_text('once')"],
        tmp_path,
        5,
        interrupted,
    )
    task = app.state.processes.active[process.id].task
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (await app.state.operations.get(operation.id)).status == "not_started"
    assert not (tmp_path / "launched.txt").exists()
    restarted = ProcessService(
        app.state.connections.business, app.state.artifacts, app.state.settings.processes
    )
    await restarted.recover()

    async def authorize():
        assert (await app.state.runs.get(running.id)).status == "running"

    resumed = await restarted.launch(
        operation,
        running,
        "attempt-after",
        [sys.executable, "-c", "from pathlib import Path; Path('launched.txt').write_text('once')"],
        tmp_path,
        5,
        authorize,
    )
    assert resumed.id == process.id
    final = await restarted.wait(resumed.id)
    assert final.status == "exited" and final.exit_code == 0
    assert (tmp_path / "launched.txt").read_text() == "once"


async def test_explicit_unknown_resolution_updates_process_without_dispatching(
    app, client, running, tmp_path
):
    async def failed_capture():
        raise OSError("The final snapshot was interrupted")

    async def authorize():
        return None

    operation = await register(app, running, key="uncertain")
    process = await app.state.processes.launch(
        operation,
        running,
        "attempt",
        [sys.executable, "-c", "print('done')"],
        tmp_path,
        5,
        authorize,
        failed_capture,
    )
    with pytest.raises(OSError):
        await app.state.processes.wait(process.id)
    assert (await app.state.processes.get(process.id)).status == "recovery_required"
    unknown = await app.state.operations.get(operation.id)
    artifact = await evidence(client)
    result = await client.post(
        f"/api/v1/operations/{operation.id}/resolutions",
        headers={"If-Match": f'"{unknown.version}"', "Idempotency-Key": "resolve-process"},
        json={
            "expected_version": unknown.version,
            "action_digest": unknown.action_digest,
            "outcome": "confirmed_succeeded",
            "evidence_artifact_ids": [artifact["id"]],
            "note": "Verified the completed effect.",
        },
    )
    assert result.status_code == 200, result.text
    updated = (await client.get(f"/api/v1/processes/{process.id}")).json()
    assert updated["status"] == "exited"
    assert updated["exit_code"] is None
    assert updated["termination_reason"] == "unknown"
    assert process.id not in app.state.processes.active


@pytest.mark.parametrize("review_first", [False, True])
async def test_reviewed_process_releases_the_working_copy_without_opening_process_history(
    app, client, running, tmp_path, monkeypatch, review_first
):
    copy_id = "packing-copy"
    marker = tmp_path / "receipt.txt"
    operation = await app.state.operations.register(
        "inspect-receipt",
        {"tool": "test_command"},
        {"path": "receipt.txt"},
        ExecutionContext(mode="trusted_local", working_copy_id=copy_id),
        run_id=running.id,
        generation=running.generation,
    )
    interrupted, release = asyncio.Event(), asyncio.Event()
    original = app.state.processes.operations.quarantine

    async def wait_after_quarantine(identifier):
        await original(identifier)
        interrupted.set()
        if review_first:
            await release.wait()

    monkeypatch.setattr(app.state.processes.operations, "quarantine", wait_after_quarantine)

    async def authorize():
        return None

    async def failed_capture():
        raise OSError("The receipt capture was interrupted")

    process = await app.state.processes.launch(
        operation,
        running,
        "inspection",
        [
            sys.executable,
            "-c",
            "from pathlib import Path; Path('receipt.txt').open('a').write('checked')",
        ],
        tmp_path,
        5,
        authorize,
        failed_capture,
    )
    try:
        await asyncio.wait_for(interrupted.wait(), 5)
        if not review_first:
            with pytest.raises(OSError, match="capture was interrupted"):
                await app.state.processes.wait(process.id)
        assert await app.state.processes.source_writer_ids(copy_id) == [process.id]
        unknown = await app.state.operations.get(operation.id)
        artifact = await evidence(client)
        scope = EventScope(run_id=running.id)
        tail = await app.state.events.start(scope, cursor=None, initial="tail")
        result = await client.post(
            f"/api/v1/operations/{operation.id}/resolutions",
            headers={
                "If-Match": f'"{unknown.version}"',
                "Idempotency-Key": "abort-interrupted-receipt",
            },
            json={
                "expected_version": unknown.version,
                "action_digest": unknown.action_digest,
                "outcome": "abort",
                "evidence_artifact_ids": [artifact["id"]],
                "note": "The verifier finished without its final receipt.",
            },
        )
        assert result.status_code == 200, result.text
        if review_first:
            assert await app.state.processes.source_writer_ids(copy_id) == [process.id]
            read_path = (
                f"/api/v1/sessions/{running.session_id}/runs/{running.id}/unknown-operations"
            )
            pending = (await client.get(read_path)).json()
            assert pending["items"] == [] and pending["has_running_operations"]
    finally:
        release.set()
    if review_first:
        with pytest.raises(OSError, match="capture was interrupted"):
            await app.state.processes.wait(process.id)
    assert await app.state.processes.source_writer_ids(copy_id) == []
    await app.state.processes.wait_writers(copy_id)
    recorded = (await app.state.events.read(scope, tail)).events
    settled = [
        e for e in recorded if e.type == "process.status" and e.payload.get("status") == "failed"
    ]
    assert len(settled) == 1 and settled[0].payload["process_id"] == process.id
    assert marker.read_text() == "checked"


@pytest.mark.parametrize("case", ["matching-receipt", "unknown-result", "foreign-digest"])
async def test_copy_capture_reconciles_only_a_matching_settled_legacy_process(app, running, case):
    context = ExecutionContext(mode="trusted_local", working_copy_id="legacy-packing")
    op = await app.state.operations.register(
        "old-receipt",
        {"tool": "test_command"},
        {"path": "receipt.txt"},
        context,
        run_id=running.id,
        generation=running.generation,
    )
    lease = await app.state.operations.record_start(op.id, op.version)
    await app.state.operations.record_result(
        lease, "unknown" if case == "unknown-result" else "failed", None
    )
    now = utc_now()
    legacy = Process(
        id="old-process",
        version=3,
        created_at=now,
        updated_at=now,
        finished_at=now,
        run_id=running.id,
        job_id=None,
        operation_id=op.id,
        generation=running.generation,
        execution_context=context,
        status="recovery_required",
        termination_reason="unknown",
        command_digest=content_digest("different-action")
        if case == "foreign-digest"
        else op.action_digest,
    )
    async with app.state.connections.business.transaction() as tx:
        await tx.connection.execute(
            insert(processes).values(
                id=legacy.id,
                version=legacy.version,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                run_id=running.id,
                operation_id=op.id,
                status=legacy.status,
                snapshot_json=legacy.model_dump(mode="json"),
            )
        )
    if case == "matching-receipt":
        await app.state.processes.wait_writers("legacy-packing")
        assert not await app.state.processes.source_writer_ids("legacy-packing")
    else:
        with pytest.raises(ServiceError) as blocked:
            await app.state.processes.wait_writers("legacy-packing")
        assert blocked.value.code == ErrorCode.OPERATION_RESULT_UNKNOWN
        assert await app.state.processes.source_writer_ids("legacy-packing") == [legacy.id]


async def test_concurrent_launches_for_same_effect_execute_once(app, running, tmp_path):
    operation = await register(app, running, key="same-process")

    async def authorize():
        return None

    async def start():
        return await app.state.processes.launch(
            operation,
            running,
            "attempt",
            [
                sys.executable,
                "-c",
                "from pathlib import Path; p=Path('count.txt'); "
                "p.write_text(p.read_text()+'x' if p.exists() else 'x')",
            ],
            tmp_path,
            5,
            authorize,
        )

    first, second = await asyncio.gather(start(), start())
    assert first.id == second.id
    final = await app.state.processes.wait(first.id)
    assert final.status == "exited" and final.exit_code == 0
    assert (tmp_path / "count.txt").read_text() == "x"
