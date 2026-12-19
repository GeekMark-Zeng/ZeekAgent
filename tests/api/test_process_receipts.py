"""Reconciled process results retain verified output and never rerun a command."""

import copy
import io
import json
import zipfile

import pytest
from sqlalchemy import select

from tests.api.test_artifacts import upload
from tests.api.test_exports import accept as accept_export
from tests.api.test_exports import execute as execute_export
from tests.api.test_operation_receipts import resolve_receipt
from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from tests.api.test_operations import evidence
from tests.api.test_operations import running as running
from tests.api.test_processes import launch
from zeekagent.adapters.storage.internal.application.process_records import (
    output_artifact,
    save_process,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.processes import Process


@pytest.fixture
async def uncertain_process(app, client, running, tmp_path, monkeypatch):
    operations = app.state.processes.operations
    record = operations.record_result
    receipts = []

    async def lose_receipt(lease, status, result):
        if status == "succeeded":
            receipts.append(copy.deepcopy(result))
            raise OSError("The process ended but the receipt was not committed.")
        return await record(lease, status, result)

    monkeypatch.setattr(operations, "record_result", lose_receipt)
    process, operation = await launch(
        app,
        running,
        tmp_path,
        "from pathlib import Path; import sys; p=Path('effects.txt'); "
        "p.write_text(p.read_text()+'x' if p.exists() else 'x'); "
        "print('stdout once'); print('stderr once', file=sys.stderr)",
    )
    with pytest.raises(OSError, match="receipt"):
        await app.state.processes.wait(process.id)
    monkeypatch.setattr(operations, "record_result", record)
    operation = (await client.get(f"/api/v1/operations/{operation.id}")).json()
    assert operation["status"] == "unknown"
    assert (await client.get(f"/api/v1/processes/{process.id}")).json()[
        "status"
    ] == "recovery_required"
    return process, operation, receipts[0], await evidence(client), tmp_path / "effects.txt"


@pytest.mark.parametrize(
    "invalid", ["identity", "bool-exit", "string-exit", "reason", "missing-field", "swapped-stream"]
)
async def test_invalid_process_receipt_stays_unknown_until_corrected(
    app, client, uncertain_process, invalid
):
    process, operation, good, artifact, effects = uncertain_process
    bad = {**good}
    if invalid == "identity":
        bad["process_id"] = "another-process"
    elif invalid == "bool-exit":
        bad["exit_code"] = False
    elif invalid == "string-exit":
        bad["exit_code"] = "0"
    elif invalid == "reason":
        bad["termination_reason"] = "invented"
    elif invalid == "missing-field":
        del bad["exit_code"]
    else:
        bad["stdout_artifact_id"] = bad["stderr_artifact_id"]
    rejected = await resolve_receipt(client, operation, artifact, bad)
    assert rejected.status_code == 422, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation
    accepted = await resolve_receipt(client, operation, artifact, good)
    assert accepted.status_code == 200, accepted.text
    assert (await resolve_receipt(client, operation, artifact, good)).json() == accepted.json()
    recovered = (await client.get(f"/api/v1/processes/{process.id}")).json()
    assert recovered["status"] == "exited" and recovered["exit_code"] == 0
    for stream in ("stdout", "stderr"):
        assert recovered[f"{stream}_artifact_id"] == good[f"{stream}_artifact_id"]
        content = await client.get(
            f"/api/v1/artifacts/{recovered[f'{stream}_artifact_id']}/content"
        )
        assert content.text.strip() == f"{stream} once"
    assert effects.read_text() == "x"
    assert process.id not in app.state.processes.active


async def test_absent_process_receipt_becomes_explicit_unknown_observation(
    client, uncertain_process
):
    process, operation, _, artifact, effects = uncertain_process
    accepted = await resolve_receipt(client, operation, artifact, None)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["result"] == {
        "process_id": process.id,
        "exit_code": None,
        "termination_reason": "unknown",
        "stdout_artifact_id": None,
        "stderr_artifact_id": None,
    }
    recovered = (await client.get(f"/api/v1/processes/{process.id}")).json()
    assert recovered["status"] == "exited"
    assert recovered["exit_code"] is None and recovered["termination_reason"] == "unknown"
    assert effects.read_text() == "x"


@pytest.mark.parametrize("failure,expected", [("missing", 404), ("corrupt", 503)])
async def test_process_receipt_rejects_unavailable_output_bytes(
    app, client, uncertain_process, failure, expected
):
    _, operation, good, artifact, _ = uncertain_process
    if failure == "missing":
        good["stdout_artifact_id"] = "missing-output"
    else:
        output = await app.state.artifacts.get(good["stdout_artifact_id"])
        (app.state.artifacts.blobs.root / output.digest[7:]).write_bytes(b"damaged")
    rejected = await resolve_receipt(client, operation, artifact, good)
    assert rejected.status_code == expected, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation


async def test_uploaded_process_output_is_retained_and_read_back(app, client, uncertain_process):
    process, operation, good, evidence_artifact, _ = uncertain_process
    output = (
        await upload(client, data=b"Recovered log", purpose="evidence", key="manual-output")
    ).json()
    good["stdout_artifact_id"] = output["id"]
    accepted = await resolve_receipt(client, operation, evidence_artifact, good)
    assert accepted.status_code == 200, accepted.text
    recovered = (await client.get(f"/api/v1/processes/{process.id}")).json()
    published_id = accepted.json()["result"]["stdout_artifact_id"]
    assert published_id != output["id"]
    assert recovered["stdout_artifact_id"] == published_id
    assert recovered["stderr_artifact_id"] == good["stderr_artifact_id"]
    assert (await client.get(f"/api/v1/artifacts/{published_id}/content")).text == "Recovered log"
    published = await app.state.artifacts.get(published_id)
    assert published.origin["reconciled_from"] == output["id"]
    assert published.origin["process_id"] == process.id
    listed = (await client.get(f"/api/v1/runs/{process.run_id}/artifacts")).json()["items"]
    assert published_id in {item["id"] for item in listed}
    async with app.state.connections.business.engine.connect() as connection:
        pinned = set(
            (
                await connection.scalars(
                    select(retention_pins.c.target_id).where(
                        retention_pins.c.owner_kind == "operation_resolution"
                    )
                )
            ).all()
        )
    assert {
        output["id"],
        published_id,
        good["stderr_artifact_id"],
        evidence_artifact["id"],
    } <= pinned
    run = await app.state.runs.get(process.run_id)
    exported = await accept_export(client, run.session_id, include_artifacts=True)
    assert exported.status_code == 202, exported.text
    _, job = await execute_export(app)
    _, data = await app.state.artifacts.content(job.result.artifact_id)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert published_id in {item["id"] for item in manifest["artifacts"]}
        attached = [
            archive.read(name) for name in archive.namelist() if name.startswith("attachments/")
        ]
        assert b"Recovered log" in attached
    assert (
        await resolve_receipt(client, operation, evidence_artifact, good)
    ).json() == accepted.json()


@pytest.mark.parametrize("invalid", ["partial", "foreign"])
async def test_process_receipt_rejects_partial_or_foreign_output(
    app, client, uncertain_process, invalid
):
    process, operation, good, artifact, _ = uncertain_process
    owner = process if invalid == "partial" else process.model_copy(update={"id": "other-process"})
    async with app.state.connections.business.transaction() as transaction:
        identifier = await output_artifact(
            app.state.artifacts, b"log", owner, "stdout", transaction, complete=invalid != "partial"
        )
    good["stdout_artifact_id"] = identifier
    rejected = await resolve_receipt(client, operation, artifact, good)
    assert rejected.status_code == 422, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation


@pytest.mark.parametrize("changed", ["running", "version"])
async def test_process_receipt_requires_a_settled_unchanged_process(
    app, client, uncertain_process, monkeypatch, changed
):
    process, operation, good, artifact, _ = uncertain_process

    async def change_process():
        async with app.state.connections.business.transaction() as transaction:
            value = await transaction.connection.scalar(
                select(processes.c.snapshot_json).where(processes.c.id == process.id)
            )
            current = Process.model_validate(value)
            await save_process(
                transaction, current, status="running" if changed == "running" else current.status
            )

    if changed == "running":
        await change_process()
    else:
        content = app.state.artifacts.content

        async def changed_after_read(identifier):
            result = await content(identifier)
            if identifier == good["stdout_artifact_id"]:
                await change_process()
            return result

        monkeypatch.setattr(app.state.artifacts, "content", changed_after_read)
    rejected = await resolve_receipt(client, operation, artifact, good)
    assert rejected.status_code == 409, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation
