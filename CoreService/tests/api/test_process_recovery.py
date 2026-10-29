"""Recover process projections from durable effect facts without duplicating commands."""

import asyncio
import sys

import pytest

from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from tests.api.test_operations import evidence, register
from tests.api.test_operations import running as running
from tests.api.test_processes import launch
from zeekagent.modules.execution.internal.application.processes import ProcessService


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
